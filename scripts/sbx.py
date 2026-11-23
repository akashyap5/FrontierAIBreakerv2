"""Dev helper: run a command on a local directory inside a fresh worker pod (same path the pipeline uses:
tar upload -> exec -> pod deleted). Optionally shadow the image's eelib with the working copy.

  .venv/bin/python scripts/sbx.py DIR "command" [--eelib] [--timeout 120] [--pull LOCALDIR]

--pull copies the text files the command left in ./out/ back to LOCALDIR before the pod is deleted.
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator.config import Cfg
from orchestrator.sandbox_client import SandboxPool

ap = argparse.ArgumentParser()
ap.add_argument("dir"); ap.add_argument("cmd"); ap.add_argument("--eelib", action="store_true")
ap.add_argument("--timeout", type=int, default=120); ap.add_argument("--cwd", default="")
ap.add_argument("--pull", default="")
a = ap.parse_args()
files = {}
for d, _, fs in os.walk(a.dir):
    for f in fs:
        p = os.path.join(d, f)
        files[os.path.relpath(p, a.dir)] = open(p, errors="replace").read()
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if a.eelib:
    src = open(os.path.join(root, "docker", "eelib.py")).read()
    for sub in {os.path.dirname(k) for k in files} | {""}:
        files[os.path.join(sub, "eelib.py")] = src
with SandboxPool(Cfg.load(os.path.join(root, "configs", "local.env")), "dev").claim() as sb:
    sb.push(files, "w")
    r = sb.exec(a.cmd, cwd=os.path.join("w", a.cwd), timeout=a.timeout)
    for rel, text in (sb.pull(os.path.join("w", a.cwd, "out")) if a.pull else {}).items():
        os.makedirs(os.path.dirname(os.path.join(a.pull, rel)) or ".", exist_ok=True)
        open(os.path.join(a.pull, rel), "w").write(text)
print(r["stdout"]); print(r["stderr"], file=sys.stderr); sys.exit(r["exit_code"])
