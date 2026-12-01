#!/usr/bin/env python3
"""Sandbox daemon: the only interface between the orchestrator and a worker pod.

Reached through the Kubernetes API pod-proxy (no host mounts, no `docker exec`).
  GET  /health                 -> {"ok": true, "tools": {...}}
  POST /upload?dir=<rel>       body = tar.gz, extracted under $SANDBOX_ROOT/<rel>
  GET  /download?dir=<rel>     -> tar.gz of $SANDBOX_ROOT/<rel>
  POST /exec                   {"cmd": str, "cwd": rel, "timeout": s}
                               -> {exit_code, stdout, stderr, timed_out, seconds}
Routes, JSON keys, the port and the limits below are the orchestrator's interface: do not change them.
"""
import io, json, os, shutil, signal, subprocess, tarfile, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SANDBOX_ROOT_DIR = os.path.realpath(os.environ.get("SANDBOX_ROOT", "/sandbox"))
LISTEN_HOST = "0.0.0.0"                       # reached via the pod proxy, so listen on every interface
DEFAULT_PORT = "8080"
MAX_OUTPUT_CHARS = 60_000                     # per stream; longer output keeps its head and tail
MAX_REQUEST_BODY_BYTES = 64 * 1024 * 1024
DEFAULT_EXEC_TIMEOUT_S = 60
MAX_EXEC_TIMEOUT_S = 900                      # hard cap whatever the caller asks for
TIMED_OUT_EXIT_CODE = -9                      # reported as if killed by SIGKILL, which is what happens
SECONDS_DECIMALS = 3
# health-report name -> executable that must be on PATH
TOOL_EXECUTABLES = {"ngspice": "ngspice", "verilator": "verilator", "iverilog": "iverilog", "gmsh": "gmsh",
                    "elmer": "ElmerSolver", "openems": "openEMS", "kicad": "kicad-cli"}

HTTP_OK = 200
HTTP_BAD_REQUEST = 400
HTTP_NOT_FOUND = 404
JSON_CONTENT_TYPE = "application/json"
TAR_GZ_CONTENT_TYPE = "application/gzip"
DIR_QUERY_KEY = "dir"


def resolve_sandbox_path(relative_path):
    """Absolute path of `relative_path` under the sandbox root; raises ValueError if it would escape it."""
    absolute_path = os.path.realpath(os.path.join(SANDBOX_ROOT_DIR, (relative_path or "").lstrip("/")))
    if absolute_path != SANDBOX_ROOT_DIR and not absolute_path.startswith(SANDBOX_ROOT_DIR + os.sep):
        raise ValueError("path escapes sandbox root")
    return absolute_path


def clip_output(output_bytes):
    """Decode process output, keeping its head and tail when it is longer than MAX_OUTPUT_CHARS."""
    text = output_bytes.decode("utf-8", "replace")
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half_chars = MAX_OUTPUT_CHARS // 2
    return text[:half_chars] + f"\n...[{len(text) - MAX_OUTPUT_CHARS} chars truncated]...\n" + text[-half_chars:]


def detect_tools():
    """{tool name: installed?} for the solver executables plus the scikit-rf Python package."""
    installed = {name: bool(shutil.which(executable)) for name, executable in TOOL_EXECUTABLES.items()}
    try:
        import skrf  # noqa: F401
        installed["skrf"] = True
    except Exception:
        installed["skrf"] = False
    return installed


def tar_gz_directory(directory):
    """The directory's contents as tar.gz bytes, with paths relative to it."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        archive.add(directory, arcname=".")
    return buffer.getvalue()


def extract_tar_gz(archive_bytes, directory):
    """Extract tar.gz bytes into directory (created if missing); the "data" filter rejects unsafe members."""
    os.makedirs(directory, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
        archive.extractall(directory, filter="data")


def run_exec_request(request):
    """Run request["cmd"] with bash in request["cwd"], killing its process group on timeout -> exec reply."""
    cwd = resolve_sandbox_path(request.get("cwd", ""))
    os.makedirs(cwd, exist_ok=True)
    timeout_s = min(float(request.get("timeout", DEFAULT_EXEC_TIMEOUT_S)), MAX_EXEC_TIMEOUT_S)
    started_at = time.time()
    # own session, so a timeout can kill the whole process group, not only bash
    process = subprocess.Popen(["bash", "-c", request["cmd"]], cwd=cwd, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, start_new_session=True)
    stdout, stderr, is_timed_out = wait_or_kill(process, timeout_s)
    return {"exit_code": TIMED_OUT_EXIT_CODE if is_timed_out else process.returncode,
            "stdout": clip_output(stdout), "stderr": clip_output(stderr), "timed_out": is_timed_out,
            "seconds": round(time.time() - started_at, SECONDS_DECIMALS)}


def wait_or_kill(process, timeout_s):
    """Wait for the process; on timeout SIGKILL its process group. Returns (stdout, stderr, is_timed_out)."""
    try:
        stdout, stderr = process.communicate(timeout=timeout_s)
        return stdout, stderr, False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate()
        return stdout, stderr, True


class SandboxRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler for the four sandbox routes; any failure becomes a 400 with an "error" message."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        """Silence per-request logging."""
        pass

    def _send(self, status, body, content_type=JSON_CONTENT_TYPE):
        """Send a response; a non-bytes body is sent as JSON."""
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        """The request body; raises ValueError above MAX_REQUEST_BODY_BYTES."""
        length_bytes = int(self.headers.get("Content-Length") or 0)
        if length_bytes > MAX_REQUEST_BODY_BYTES:
            raise ValueError("body too large")
        return self.rfile.read(length_bytes)

    def do_GET(self):
        """Serve /health and /download."""
        try:
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path == "/health":
                return self._send(HTTP_OK, {"ok": True, "tools": detect_tools()})
            if url.path == "/download":
                return self._download(query)
            self._send(HTTP_NOT_FOUND, {"error": "not found"})
        except Exception as e:
            self._send(HTTP_BAD_REQUEST, {"error": str(e)})

    def do_POST(self):
        """Serve /upload and /exec (the body is read before routing, so its size limit applies to every path)."""
        try:
            url = urlparse(self.path)
            query = parse_qs(url.query)
            body = self._read_body()
            if url.path == "/upload":
                extract_tar_gz(body, resolve_sandbox_path(query.get(DIR_QUERY_KEY, [""])[0]))
                return self._send(HTTP_OK, {"ok": True})
            if url.path == "/exec":
                return self._send(HTTP_OK, run_exec_request(json.loads(body or b"{}")))
            self._send(HTTP_NOT_FOUND, {"error": "not found"})
        except Exception as e:
            self._send(HTTP_BAD_REQUEST, {"error": f"{type(e).__name__}: {e}"})

    def _download(self, query):
        """Send the requested sandbox directory as tar.gz, or 404 if it is not a directory."""
        directory = resolve_sandbox_path(query.get(DIR_QUERY_KEY, [""])[0])
        if not os.path.isdir(directory):
            return self._send(HTTP_NOT_FOUND, {"error": "no such dir"})
        return self._send(HTTP_OK, tar_gz_directory(directory), TAR_GZ_CONTENT_TYPE)


if __name__ == "__main__":
    port = int(os.environ.get("SANDBOX_PORT", DEFAULT_PORT))
    ThreadingHTTPServer((LISTEN_HOST, port), SandboxRequestHandler).serve_forever()
