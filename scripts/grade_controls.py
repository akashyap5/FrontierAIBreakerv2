"""Dev helper: grade control boards with a bundle's own grader, each in a fresh pod.

  .venv/bin/python scripts/grade_controls.py tasks/<family>/<bundle> DIR_WITH_ONE_SUBDIR_PER_CONTROL [--json OUT]

Each subdirectory holds the deliverable file(s) of one control (e.g. controls/reference/board.kicad_pcb)."""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator.bundle import Bundle
from orchestrator.config import Cfg
from orchestrator.gates import grade
from orchestrator.sandbox_client import SandboxPool

ap = argparse.ArgumentParser()
ap.add_argument("bundle"); ap.add_argument("controls"); ap.add_argument("--json", default=""); ap.add_argument("--only", default="")
ap.add_argument("--timeout", type=int, default=500)
a = ap.parse_args()
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bundle = Bundle({os.path.relpath(os.path.join(d, f), a.bundle): open(os.path.join(d, f)).read()
                 for d, _, fs in os.walk(a.bundle) for f in fs if f != "task.json"})
pool, out = SandboxPool(Cfg.load(os.path.join(root, "configs", "local.env")), "dev"), {}
for name in sorted(os.listdir(a.controls)):
    d = os.path.join(a.controls, name)
    if not os.path.isdir(d) or (a.only and name not in a.only.split(",")):
        continue
    files = {f: open(os.path.join(d, f)).read() for f in bundle.meta["submission_files"] if os.path.isfile(os.path.join(d, f))}
    with pool.claim() as sb:
        res = grade(sb, bundle, bundle.submission(files), "controls", a.timeout)
    g = res["grade"]
    if g is None:
        print(f"{name:34} grader printed no result: {str(res)[:300]}"); continue
    out[name] = g
    bad = [c["name"] + (f"={c['value']}" if c.get("value") is not None else "") + (f" ({str(c.get('detail'))[:110]})" if c.get("detail") and not c["passed"] else "") for c in g["checks"] if not c["passed"]]
    print(f"{name:34} reward={g.get('reward')} {'PASS' if g['passed'] else 'FAIL: ' + '; '.join(bad)}")
    print(" " * 34, ", ".join(f"{c['name']}={c['value']}" for c in g["checks"] if c.get("value") is not None))
if a.json:
    json.dump(out, open(a.json, "w"), indent=1)
