#!/usr/bin/env python3
"""Sandbox daemon: the only interface between the orchestrator and a worker pod.

Reached through the Kubernetes API pod-proxy (no host mounts, no `docker exec`).
  GET  /health                 -> {"ok": true, "tools": {...}}
  POST /upload?dir=<rel>       body = tar.gz, extracted under $SANDBOX_ROOT/<rel>
  GET  /download?dir=<rel>     -> tar.gz of $SANDBOX_ROOT/<rel>
  POST /exec                   {"cmd": str, "cwd": rel, "timeout": s} -> {exit_code, stdout, stderr, timed_out}
"""
import io, json, os, shutil, signal, subprocess, tarfile, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.realpath(os.environ.get("SANDBOX_ROOT", "/sandbox"))
MAX_OUT = 60_000
MAX_UPLOAD = 64 * 1024 * 1024
TOOLS = {"ngspice": "ngspice", "verilator": "verilator", "iverilog": "iverilog", "gmsh": "gmsh",
         "elmer": "ElmerSolver", "openems": "openEMS", "kicad": "kicad-cli"}


def safe(rel):
    p = os.path.realpath(os.path.join(ROOT, (rel or "").lstrip("/")))
    if p != ROOT and not p.startswith(ROOT + os.sep):
        raise ValueError("path escapes sandbox root")
    return p


def clip(b):
    s = b.decode("utf-8", "replace")
    if len(s) <= MAX_OUT:
        return s
    h = MAX_OUT // 2
    return s[:h] + f"\n...[{len(s) - MAX_OUT} chars truncated]...\n" + s[-h:]


def tools():
    out = {k: bool(shutil.which(v)) for k, v in TOOLS.items()}
    try:
        import skrf  # noqa: F401
        out["skrf"] = True
    except Exception:
        out["skrf"] = False
    return out


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("body too large")
        return self.rfile.read(n)

    def do_GET(self):
        try:
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/health":
                return self._send(200, {"ok": True, "tools": tools()})
            if u.path == "/download":
                d = safe(q.get("dir", [""])[0])
                if not os.path.isdir(d):
                    return self._send(404, {"error": "no such dir"})
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf, mode="w:gz") as t:
                    t.add(d, arcname=".")
                return self._send(200, buf.getvalue(), "application/gzip")
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(400, {"error": str(e)})

    def do_POST(self):
        try:
            u = urlparse(self.path)
            q = parse_qs(u.query)
            body = self._body()
            if u.path == "/upload":
                d = safe(q.get("dir", [""])[0])
                os.makedirs(d, exist_ok=True)
                with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as t:
                    t.extractall(d, filter="data")
                return self._send(200, {"ok": True})
            if u.path == "/exec":
                r = json.loads(body or b"{}")
                cwd = safe(r.get("cwd", ""))
                os.makedirs(cwd, exist_ok=True)
                timeout = min(float(r.get("timeout", 60)), 900)
                t0 = time.time()
                p = subprocess.Popen(["bash", "-c", r["cmd"]], cwd=cwd, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, start_new_session=True)
                timed_out = False
                try:
                    out, err = p.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    out, err = p.communicate()
                return self._send(200, {"exit_code": -9 if timed_out else p.returncode, "stdout": clip(out),
                                        "stderr": clip(err), "timed_out": timed_out,
                                        "seconds": round(time.time() - t0, 3)})
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(400, {"error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("SANDBOX_PORT", "8080"))), H).serve_forever()
