"""Bridge for an outside agent: claims one worker pod, loads the task workspace, and serves
POST /exec (body = shell command, ?timeout=) and POST /put?path= on 127.0.0.1. Every call is logged.
POST /finish pulls the deliverable and releases the pod.

  python3 outside_bridge.py REPO_ROOT BUNDLE_DIR OUT_DIR PORT [POD_NAME]

POD_NAME (optional) uses that existing pod (e.g. one with tighter limits) instead of claiming a pool pod; it is
deleted on /finish. Calls are appended to OUT_DIR/commands.jsonl; the deliverable is copied to OUT_DIR/deliverable."""
import json
import os
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BIND_HOST = "127.0.0.1"
POOL_RUN_ID = "codex"
CONFIG_RELATIVE_PATH = os.path.join("configs", "local.env")
POD_WORKSPACE_DIR = "workspace"
POD_SNAPSHOT_DIR = "_o"                          # sibling of the workspace, so the agent's files are untouched
SNAPSHOT_TIMEOUT_S = 60
MAX_COMMAND_TIMEOUT_S = 300                      # the agent's own ?timeout= is capped here
DEFAULT_COMMAND_TIMEOUT_S = "300"
SNAPSHOT_EVERY_N_CALLS = 15                      # keep a recent deliverable even if /finish never arrives
STDOUT_TAIL_CHARS = 20000
STDERR_TAIL_CHARS = 5000
SNAPSHOT_ERROR_PREVIEW_CHARS = 200
BRIDGE_ERROR_PREVIEW_CHARS = 500
COMMAND_LOG_FILE = "commands.jsonl"
BUNDLE_DIR_FILE = "bundle_dir.txt"     # read by scripts/render_board.py to find the starter board
DELIVERABLE_DIR, DELIVERABLE_STAGING_DIR, DELIVERABLE_PREVIOUS_DIR = "deliverable", "deliverable.new", "deliverable.old"
HTTP_OK = 200


def main():
    """Claim the pod, upload the workspace and serve agent calls until /finish."""
    repo_root, bundle_dir, out_dir, port = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    pod_name = sys.argv[5] if len(sys.argv) > 5 else ""
    record_bundle_dir(bundle_dir, out_dir)
    workspace_files = read_directory(os.path.join(bundle_dir, POD_WORKSPACE_DIR))
    with open(os.path.join(bundle_dir, "meta.json")) as meta_file:
        submission_files = json.load(meta_file)["submission_files"]
    pool, sandbox = connect_sandbox(repo_root, pod_name)
    sandbox.push(workspace_files, POD_WORKSPACE_DIR)
    bridge = Bridge(pool, sandbox, pod_name, submission_files, out_dir)
    server = ThreadingHTTPServer((BIND_HOST, port), BridgeRequestHandler)
    server.bridge = bridge
    print("ready", sandbox.pod, flush=True)
    server.serve_forever()


def record_bundle_dir(bundle_dir, out_dir):
    """Note which task bundle this attempt ran, next to its other run records."""
    with open(os.path.join(out_dir, BUNDLE_DIR_FILE), "w") as handle:
        handle.write(os.path.abspath(bundle_dir) + "\n")


def read_directory(directory):
    """Return {path relative to directory: text} for every file below directory."""
    files = {}
    for folder, _, file_names in os.walk(directory):
        for file_name in file_names:
            with open(os.path.join(folder, file_name), errors="replace") as source:
                files[os.path.relpath(os.path.join(folder, file_name), directory)] = source.read()
    return files


def connect_sandbox(repo_root, pod_name):
    """Return (pool, sandbox): the named pod when one is given, else a freshly claimed pool pod."""
    sys.path.insert(0, repo_root)
    from orchestrator.config import Cfg
    from orchestrator.sandbox_client import Sandbox, SandboxPool
    pool = SandboxPool(Cfg.load(os.path.join(repo_root, CONFIG_RELATIVE_PATH)), POOL_RUN_ID)
    sandbox = Sandbox(pool, pod_name) if pod_name else pool.claim()
    return pool, sandbox


class Bridge:
    """The pod one agent works in: runs its calls one at a time, logs them, and copies out the deliverable."""

    def __init__(self, pool, sandbox, pod_name, submission_files, out_dir):
        self.pool, self.sandbox, self.pod_name = pool, sandbox, pod_name
        self.submission_files, self.out_dir = submission_files, out_dir
        self.command_log = open(os.path.join(out_dir, COMMAND_LOG_FILE), "a")
        self.lock = threading.Lock()
        self.call_count = 0

    def handle(self, route, query_string, body):
        """Run one call under the lock, snapshot every Nth call, log it, and return the reply text."""
        query = parse_qs(query_string)
        with self.lock:
            self.call_count += 1
            started_at = time.time()
            try:
                reply = self.dispatch(route, query, body)
                if self.call_count % SNAPSHOT_EVERY_N_CALLS == 0 and route != "/finish":
                    self.snapshot_deliverable()
            except Exception as e:
                reply = f"bridge error: {type(e).__name__}: {e}"[:BRIDGE_ERROR_PREVIEW_CHARS]
            self.log_call(started_at, route, query_string, body, reply)
        return reply

    def dispatch(self, route, query, body):
        """Carry out one route and return its reply text."""
        if route == "/exec":
            return self.run_command(body, query)
        if route == "/put":
            return self.write_file(query["path"][0], body)
        if route == "/finish":
            is_copied, message = self.snapshot_deliverable()
            return "finished" if is_copied else f"snapshot_failed: {message}"
        return "unknown path"

    def run_command(self, command, query):
        """Run a shell command in the workspace; reply with its exit code and the tails of stdout and stderr."""
        timeout_s = min(int(query.get("timeout", [DEFAULT_COMMAND_TIMEOUT_S])[0]), MAX_COMMAND_TIMEOUT_S)
        result = self.sandbox.exec(command, cwd=POD_WORKSPACE_DIR, timeout=timeout_s)
        reply = f"exit_code={result['exit_code']}" + (" (timed out)" if result.get("timed_out") else "")
        if result["stdout"]:
            reply += "\n--- stdout ---\n" + result["stdout"][-STDOUT_TAIL_CHARS:]
        if result["stderr"]:
            reply += "\n--- stderr ---\n" + result["stderr"][-STDERR_TAIL_CHARS:]
        return reply

    def write_file(self, requested_path, text):
        """Write text to a workspace-relative path (no '..' parts allowed)."""
        relative_path = requested_path.lstrip("/")
        assert ".." not in relative_path.split("/")
        self.sandbox.push({relative_path: text}, POD_WORKSPACE_DIR)
        return f"wrote {relative_path} ({len(text)} bytes)"

    def snapshot_deliverable(self):
        """Copy the submission files out of the pod into OUT_DIR/deliverable; return (is_copied, message)."""
        quoted_names = " ".join("'" + name.replace("'", "") + "'" for name in self.submission_files)
        copy_command = (f"rm -rf ../{POD_SNAPSHOT_DIR} && mkdir ../{POD_SNAPSHOT_DIR} && for f in {quoted_names}; "
                        f"do [ -f \"$f\" ] && mkdir -p \"../{POD_SNAPSHOT_DIR}/$(dirname \"$f\")\" && cp \"$f\" \"../{POD_SNAPSHOT_DIR}/$f\"; done")
        result = self.sandbox.exec(copy_command, cwd=POD_WORKSPACE_DIR, timeout=SNAPSHOT_TIMEOUT_S)
        if result.get("exit_code", 1) != 0:
            stderr_preview = result.get("stderr", "")[:SNAPSHOT_ERROR_PREVIEW_CHARS]
            return False, f"snapshot copy failed rc={result.get('exit_code')}: {stderr_preview}"
        pulled_files = self.sandbox.pull(POD_SNAPSHOT_DIR)
        self.replace_local_deliverable(pulled_files)
        return True, f"pulled {len(pulled_files)} file(s)"

    def replace_local_deliverable(self, files):
        """Write files to a staging folder, then swap it in for OUT_DIR/deliverable with renames."""
        staging_dir = os.path.join(self.out_dir, DELIVERABLE_STAGING_DIR)
        deliverable_dir = os.path.join(self.out_dir, DELIVERABLE_DIR)
        previous_dir = os.path.join(self.out_dir, DELIVERABLE_PREVIOUS_DIR)
        shutil.rmtree(staging_dir, ignore_errors=True)
        os.makedirs(staging_dir, exist_ok=True)
        for relative_path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(staging_dir, relative_path)), exist_ok=True)
            with open(os.path.join(staging_dir, relative_path), "w") as staged_file:
                staged_file.write(text)
        shutil.rmtree(previous_dir, ignore_errors=True)
        if os.path.exists(deliverable_dir):
            os.rename(deliverable_dir, previous_dir)
        os.rename(staging_dir, deliverable_dir)
        shutil.rmtree(previous_dir, ignore_errors=True)

    def log_call(self, started_at, route, query_string, body, reply):
        """Append one line per call to commands.jsonl (keys n, t, s, path, q, body, out are read by the audits)."""
        record = {"n": self.call_count, "t": started_at, "s": round(time.time() - started_at, 1), "path": route,
                  "q": query_string, "body": body, "out": reply}
        self.command_log.write(json.dumps(record) + "\n")
        self.command_log.flush()

    def release_pod(self):
        """Delete the named pod, or hand a pool pod back to the pool."""
        if self.pod_name:
            self.pool.delete_pod(self.pod_name)
        else:
            self.sandbox.release()


class BridgeRequestHandler(BaseHTTPRequestHandler):
    """HTTP front of the bridge: every route is a POST that answers 200 with plain text."""

    def log_message(self, *args):
        """Silence the default per-request stderr line (calls are logged to commands.jsonl instead)."""

    def do_POST(self):
        """Handle one agent call; after /finish release the pod and shut the server down."""
        url = urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode(errors="replace")
        reply = self.server.bridge.handle(url.path, url.query, body)
        reply_bytes = (reply + "\n").encode()
        self.send_response(HTTP_OK)
        self.send_header("Content-Length", str(len(reply_bytes)))
        self.end_headers()
        self.wfile.write(reply_bytes)
        if url.path == "/finish":
            self.server.bridge.release_pod()
            threading.Thread(target=self.server.shutdown).start()


if __name__ == "__main__":
    main()
