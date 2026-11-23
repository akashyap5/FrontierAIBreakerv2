"""Dev helper: grade the saved submissions of a run again, with the grader of a bundle directory.

  .venv/bin/python scripts/regrade.py runs/<run>/tasks/<task>/rollouts tasks/<family>/<bundle> [--json OUT]

Every attempt file stores the deliverables it handed in (`final_files`), so an attempt can be re-graded after a
grader change, or looked at check by check when deciding whether a failure is a real engineering failure.
"""
import argparse, glob, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator.bundle import Bundle
from orchestrator.config import Cfg
from orchestrator.gates import grade
from orchestrator.sandbox_client import SandboxPool

ap = argparse.ArgumentParser()
ap.add_argument("rollouts"); ap.add_argument("bundle"); ap.add_argument("--json", default=""); ap.add_argument("--timeout", type=int, default=500)
a = ap.parse_args()
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bundle = Bundle({os.path.relpath(os.path.join(d, f), a.bundle): open(os.path.join(d, f)).read()
                 for d, _, fs in os.walk(a.bundle) for f in fs if f != "task.json"})
pool, out = SandboxPool(Cfg.load(os.path.join(root, "configs", "local.env")), "dev"), {}
for path in sorted(glob.glob(os.path.join(a.rollouts, "*.json"))):
    r = json.load(open(path))
    name = os.path.basename(path)[:-5]
    head = f"{name:10} stop={r.get('stop_reason')} turns={r.get('turns')} cost=${r.get('cost_usd', 0):.2f} label={r.get('label')}"
    if not r.get("final_files"):
        print(head, "| no submitted files stored"); continue
    with pool.claim() as sb:
        g = grade(sb, bundle, bundle.submission(r["final_files"]), "regrade", a.timeout)["grade"]
    if g is None:
        print(head, "| grader printed no result"); continue
    out[name] = g
    show = lambda c: f"{c['name']}={c.get('value')}" if c.get("value") is not None else c["name"] + (f" ({str(c.get('detail'))[:120]})" if c.get("detail") else "")
    print(head, "| passed" if g["passed"] else "| FAILED:", "; ".join(show(c) for c in g.get("checks", []) if not c["passed"]))
    print("           values:", ", ".join(f"{c['name']}={c['value']}" for c in g.get("checks", []) if c.get("value") is not None))
if a.json:
    json.dump(out, open(a.json, "w"), indent=1)
