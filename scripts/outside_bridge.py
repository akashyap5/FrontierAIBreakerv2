"""Bridge for an outside agent: claims one worker pod, loads the task workspace, and serves
POST /exec (body = shell command, ?timeout=) and POST /put?path= on 127.0.0.1. Every call is logged.
POST /finish pulls the deliverable and releases the pod."""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
ROOT, BUNDLE, OUT, PORT = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
sys.path.insert(0, ROOT)
from orchestrator.config import Cfg
from orchestrator.sandbox_client import SandboxPool
ws = {}
for f in os.listdir(os.path.join(BUNDLE, "workspace")):
    ws[f] = open(os.path.join(BUNDLE, "workspace", f), errors="replace").read()
sb = SandboxPool(Cfg.load(os.path.join(ROOT, "configs", "local.env")), "codex").claim()
sb.push(ws, "workspace")
log = open(os.path.join(OUT, "commands.jsonl"), "a")
lock, n = threading.Lock(), [0]
def snapshot():
    r = sb.exec("rm -rf ../_o; mkdir ../_o; cp board.kicad_pcb ../_o/", cwd="workspace", timeout=30)
    for rel, text in sb.pull("_o").items():
        open(os.path.join(OUT, rel), "w").write(text)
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
                    snapshot(); out = "finished"
                else:
                    out = "unknown path"
                if n[0] % 15 == 0: snapshot()
            except Exception as e:
                out = f"bridge error: {type(e).__name__}: {e}"[:500]
            log.write(json.dumps({"n": n[0], "t": t0, "s": round(time.time() - t0, 1), "path": u.path, "q": u.query, "body": body, "out": out}) + "\n"); log.flush()
        b = (out + "\n").encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        if u.path == "/finish":
            sb.release(); threading.Thread(target=srv.shutdown).start()
srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
print("ready", sb.pod, flush=True)
srv.serve_forever()
