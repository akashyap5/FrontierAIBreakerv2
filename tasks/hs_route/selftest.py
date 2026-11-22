"""Grade the reference, starter, baselines and any extra boards in tasks/hs_route/cases/*.kicad_pcb inside
one worker pod, using the WORKING COPY of eelib (so helpers can be tested before the image is rebuilt).

  .venv/bin/python tasks/hs_route/selftest.py [--image-eelib]
"""
import glob, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from orchestrator.config import Cfg
from orchestrator.sandbox_client import SandboxPool

B = os.path.join(ROOT, "tasks", "hs_route", "bundle")
rd = lambda *p: open(os.path.join(B, *p)).read()
cases = {"reference": rd("reference_solution", "board.kicad_pcb"), "starter": rd("workspace", "board.kicad_pcb")}
for d in sorted(os.listdir(os.path.join(B, "trivial_baselines"))):
    cases["baseline_" + d] = rd("trivial_baselines", d, "board.kicad_pcb")
for p in sorted(glob.glob(os.path.join(ROOT, "tasks", "hs_route", "cases", "*.kicad_pcb"))):
    cases["case_" + os.path.basename(p)[:-10]] = open(p).read()
files = {}
for name, board in cases.items():
    files[f"{name}/oracle_grade.py"] = rd("oracle_grade.py")
    for f in sorted(os.listdir(os.path.join(B, "oracle"))):
        files[f"{name}/oracle/{f}"] = rd("oracle", f)
    files[f"{name}/submission/board.kicad_pcb"] = board
    if "--image-eelib" not in sys.argv:
        files[f"{name}/eelib.py"] = open(os.path.join(ROOT, "docker", "eelib.py")).read()
for f in os.listdir(os.path.join(B, "workspace")):
    files[f"chk/{f}"] = rd("workspace", f)
files["chk/hs_geom.py"] = rd("oracle", "hs_geom.py")
files["chk/board.kicad_pcb"] = cases["reference"]
if "--image-eelib" not in sys.argv:
    files["chk/eelib.py"] = open(os.path.join(ROOT, "docker", "eelib.py")).read()
with SandboxPool(Cfg.load(os.path.join(ROOT, "configs", "local.env")), "dev").claim() as sb:
    sb.push(files, "w")
    for name in cases:
        r = sb.exec("python3 oracle_grade.py submission", cwd=f"w/{name}", timeout=170)
        try:
            d = json.loads(r["stdout"].strip().splitlines()[-1])
            bad = [(c["name"], c.get("value"), (c.get("detail") or "")[:90]) for c in d["checks"] if not c["passed"]]
            print(f"{'PASS' if d['passed'] else 'fail'}  {name:42s} {bad or ''} {d['errors'] or ''} {d['margins'] if d['passed'] else ''}")
        except Exception as e:
            print("BROKEN", name, r["exit_code"], r["stdout"][-600:], r["stderr"][-900:])
    if "--check" in sys.argv:
        r = sb.exec("python3 check.py", cwd="w/chk", timeout=170)
        print("---- check.py on the reference ----\n" + r["stdout"] + r["stderr"][-800:])
