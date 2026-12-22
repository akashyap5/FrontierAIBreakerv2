"""Verify an open-boards bundle on a fresh sandbox pod (copied from the x4 v2 verify_v2.py): grade gold
(reference_solution/) and starter (workspace/) with the bundle wrapper (python3 oracle_grade.py <dir>), one at a
time; print pass flag, failed checks, tightest margins and grade seconds; save each grade JSON to
<bundle>/verify/<name>.json.

    python3 verify_task.py tasks/<task folder>
"""
import json
import os
import sys
import time

REPO = os.path.expanduser("~/ee-rlvr-project")
sys.path.insert(0, REPO)
from orchestrator.config import Cfg  # noqa: E402
from orchestrator.sandbox_client import SandboxPool  # noqa: E402

BUNDLE = os.path.abspath(sys.argv[1])
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify", os.path.basename(BUNDLE))
WORK = "/sandbox/workspace"
GRADE_TIMEOUT_S = 300
BOARDS = [("gold", "bundle/reference_solution"), ("starter", "bundle/workspace")]


def read_tree(root):
    files = {}
    for directory, _, names in os.walk(root):
        for name in names:
            if name.endswith(".pyc") or name == ".DS_Store":
                continue
            path = os.path.join(directory, name)
            files[os.path.join("bundle", os.path.relpath(path, root))] = open(path).read()
    return files


def main():
    os.makedirs(OUT, exist_ok=True)
    cfg = Cfg.load(REPO + "/configs/local.env")
    with SandboxPool(cfg, "verify-openboards").claim() as sandbox:
        print("pod", sandbox.pod, flush=True)
        sandbox.push(read_tree(BUNDLE), WORK)
        print(sandbox.exec("du -sh /sandbox; mkdir -p /sandbox/scratch; ls bundle", cwd=WORK, timeout=60)["stdout"], flush=True)
        for name, folder in BOARDS:
            started = time.time()
            result = sandbox.exec(f"export TMPDIR=/sandbox/scratch; W=$(pwd); cd bundle && python3 oracle_grade.py $W/{folder} "
                                  f"> /sandbox/scratch/{name}.out 2> /sandbox/scratch/{name}.err; tail -n 1 /sandbox/scratch/{name}.out; "
                                  f"rm -f /sandbox/scratch/{name}.out /sandbox/scratch/{name}.err",
                                  cwd=WORK, timeout=GRADE_TIMEOUT_S)
            seconds = time.time() - started
            usage = sandbox.exec("du -sh /sandbox; ls /sandbox/scratch", cwd=WORK, timeout=60)["stdout"].replace("\n", " ")
            try:
                grade = json.loads(result["stdout"].strip().splitlines()[-1])
            except (ValueError, IndexError):
                print(name, "NO RESULT", result, flush=True)
                continue
            grade["verify"] = {"exec_s": result.get("seconds"), "wall_s": round(seconds, 1),
                               "timed_out": result.get("timed_out"), "pod": sandbox.pod}
            json.dump(grade, open(os.path.join(OUT, name + ".json"), "w"), indent=1)
            checks = grade["checks"]
            failed = [(c["name"], c.get("value")) for c in checks if not c["passed"]]
            margins = sorted((m, n) for n, m in grade["margins"].items())[:4]
            print(f"{name}: passed={grade['passed']} checks={len(checks)} failed={len(failed)} "
                  f"exec_s={result.get('seconds')} wall_s={seconds:.1f} timed_out={result.get('timed_out')} "
                  f"errors={[e[-200:] for e in grade['errors']]} usage=[{usage}]", flush=True)
            print("   failed:", failed[:14], flush=True)
            print("   tightest margins:", margins, flush=True)


if __name__ == "__main__":
    main()
