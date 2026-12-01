"""Bridge for an outside agent: claims one worker pod, loads the task workspace, and serves
POST /exec (body = shell command, ?timeout=) and POST /put?path= on 127.0.0.1. Every call is logged.
POST /finish pulls the deliverable and releases the pod."""
import json, os, shutil, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
ROOT, BUNDLE, OUT, PORT = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
sys.path.insert(0, ROOT)
from orchestrator.config import Cfg
from orchestrator.sandbox_client import SandboxPool
ws = {}
wdir = os.path.join(BUNDLE, "workspace")
for d, _, fs in os.walk(wdir):
    for f in fs:
        ws[os.path.relpath(os.path.join(d, f), wdir)] = open(os.path.join(d, f), errors="replace").read()
SUBS = json.load(open(os.path.join(BUNDLE, "meta.json")))["submission_files"]
POD = sys.argv[5] if len(sys.argv) > 5 else ""        # optional: a named pod (e.g. one with tighter limits) instead of a pool pod
_pool = SandboxPool(Cfg.load(os.path.join(ROOT, "configs", "local.env")), "codex")
if POD:
    from orchestrator.sandbox_client import Sandbox
    sb = Sandbox(_pool, POD)
else:
    sb = _pool.claim()
sb.push(ws, "workspace")
log = open(os.path.join(OUT, "commands.jsonl"), "a")
lock, n = threading.Lock(), [0]
def snapshot():
    q = " ".join("'" + f.replace("'", "") + "'" for f in SUBS)
    r = sb.exec(f"rm -rf ../_o && mkdir ../_o && for f in {q}; do [ -f \"$f\" ] && mkdir -p \"../_o/$(dirname \"$f\")\" && cp \"$f\" \"../_o/$f\"; done", cwd="workspace", timeout=60)
    if r.get("exit_code", 1) != 0:
        return False, f"snapshot copy failed rc={r.get('exit_code')}: {r.get('stderr', '')[:200]}"
    pulled = sb.pull("_o")
    stage = os.path.join(OUT, "deliverable.new")
    dest = os.path.join(OUT, "deliverable")
    old = os.path.join(OUT, "deliverable.old")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)
    for rel, text in pulled.items():
        os.makedirs(os.path.dirname(os.path.join(stage, rel)), exist_ok=True)
        open(os.path.join(stage, rel), "w").write(text)
    shutil.rmtree(old, ignore_errors=True)
    if os.path.exists(dest):
        os.rename(dest, old)
    os.rename(stage, dest)
    shutil.rmtree(old, ignore_errors=True)
    return True, f"pulled {len(pulled)} file(s)"
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode(errors="replace")
        with lock:
            n[0] += 1; t0 = time.time()
            try:
                if u.path == "/exec":
                    to = min(int(q.get("timeout", ["300"])[0]), 300)
                    r = sb.exec(body, cwd="workspace", timeout=to)
                    out = f"exit_code={r['exit_code']}" + (" (timed out)" if r.get("timed_out") else "")
                    if r["stdout"]: out += "\n--- stdout ---\n" + r["stdout"][-20000:]
                    if r["stderr"]: out += "\n--- stderr ---\n" + r["stderr"][-5000:]
                elif u.path == "/put":
                    p = q["path"][0].lstrip("/")
                    assert ".." not in p.split("/")
                    sb.push({p: body}, "workspace"); out = f"wrote {p} ({len(body)} bytes)"
                elif u.path == "/finish":
                    ok, msg = snapshot()
                    out = "finished" if ok else f"snapshot_failed: {msg}"
                else:
                    out = "unknown path"
                if n[0] % 15 == 0 and u.path != "/finish": snapshot()
            except Exception as e:
                out = f"bridge error: {type(e).__name__}: {e}"[:500]
            log.write(json.dumps({"n": n[0], "t": t0, "s": round(time.time() - t0, 1), "path": u.path, "q": u.query, "body": body, "out": out}) + "\n"); log.flush()
        b = (out + "\n").encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        if u.path == "/finish":
            if POD:
                _pool.core.delete_namespaced_pod(POD, _pool.ns, grace_period_seconds=0)
            else:
                sb.release()
            threading.Thread(target=srv.shutdown).start()
srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
print("ready", sb.pod, flush=True)
srv.serve_forever()
