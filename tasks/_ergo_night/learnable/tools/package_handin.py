"""Turn one of tonight's Ergo authoring hand-ins into a solver bundle and check it on a fresh pod:

  1. extract the hand-in (pcb_task/...) from the authoring rollout;
  2. on a pod: run Ergo's build.py against the board, pull the built starter and gold boards;
  3. assemble tasks/_ergo_night/<folder>/task_bundle (workspace starter at root + starter/, gold, oracle with
     out/starter, wrapper that stages grader work on /sandbox) and a clean copy in scratchpad/bundles/night_<folder>;
  4. on a pod: grade gold (reference_solution) and the starter (workspace) through the wrapper, one at a time.

    python3 package_handin.py FOLDER RUN_ID
"""
import glob
import re
import json
import os
import shutil
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, REPO)
from orchestrator.config import Cfg  # noqa: E402
from orchestrator.sandbox_client import SandboxPool  # noqa: E402

SCRATCHPAD = "/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad"
WORK = "workspace"           # sandboxd resolves cwd and push destinations under /sandbox
BUILD_TIMEOUT_S, POLL_S, GRADE_WAIT_S = 290, 15, 1500
BOARD_SUFFIXES = (".kicad_pcb", ".kicad_pro", ".kicad_dru")
LICENCE_NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt")   # the board's licence file, whichever the source has

WRAPPER = '''"""Runs Ergo's authored {code} grader (oracle/pcb_task/oracle_src/oracle_grade.py, unchanged) on a submission
folder: python3 oracle_grade.py <submission dir containing {board}>. Its last stdout line is the eelib grading JSON;
the starter it compares against is oracle/pcb_task/out/starter (built by Ergo's build.py)."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ERGO_GRADER = os.path.join(HERE, "oracle", "pcb_task", "oracle_src", "oracle_grade.py")
BOARD_NAME = "{board}"
# Stage the grader's board copies on /sandbox (2 GiB), not /tmp (1 GiB, shared with the solver's own files).
WORK_DIR = os.path.join(HERE, "grade_work")

board = os.path.join(os.path.abspath(sys.argv[1]), BOARD_NAME)
os.makedirs(os.path.join(WORK_DIR, "tmp"), exist_ok=True)
environment = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p), TMPDIR=os.path.join(WORK_DIR, "tmp"))
result = subprocess.run([sys.executable, ERGO_GRADER, "--board", board, "--work", WORK_DIR], env=environment,
                        capture_output=True, text=True)
sys.stderr.write(result.stderr[-4000:])
sys.stdout.write(result.stdout)
sys.exit(result.returncode)
'''


def read_tree(root, prefix):
    files = {}
    for directory, _, names in os.walk(root):
        for name in names:
            if name.endswith(".pyc") or name == ".DS_Store":
                continue
            path = os.path.join(directory, name)
            files[os.path.join(prefix, os.path.relpath(path, root))] = open(path).read()
    return files


def extract_handin(run_id, handin_dir):
    """Write the rollout's final files to handin_dir; returns the rollout record."""
    rollout = json.load(open(glob.glob(f"{REPO}/runs/{run_id}/tasks/*/rollouts/ergo_0.json")[0]))
    shutil.rmtree(handin_dir, ignore_errors=True)
    for name, content in (rollout.get("final_files") or {}).items():
        path = os.path.join(handin_dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(content)
    return rollout


def require_built_boards(boards):
    """Stop when the pull brought back no starter or original .kicad_pcb (e.g. a board over the pull size limit):
    grading would only report a missing board file."""
    for side in ("starter", "original"):
        if not any(f"/{side}/" in "/" + path and path.endswith(BOARD_SUFFIXES[0]) for path in boards):
            raise RuntimeError(f"build pulled no {side} {BOARD_SUFFIXES[0]} from the pod "
                               f"(pulled: {sorted(boards)}); check the pull size limit")


def build_boards(cfg, board_dir, handin_dir, eelib_path, built_dir):
    """Run Ergo's build.py on a pod and pull pcb_task/out back; returns {relative path: text}."""
    with SandboxPool(cfg, "night-build").claim() as sandbox:
        files = read_tree(board_dir, "board")
        files.update(read_tree(os.path.join(handin_dir, "pcb_task"), "pcb_task"))
        files["eelib.py"] = open(eelib_path).read()
        sandbox.push(files, WORK)
        built = sandbox.exec("mkdir -p /sandbox/scratch && export TMPDIR=/sandbox/scratch PCB_TASK_OUT=$PWD/pcb_task/out "
                             "&& cd pcb_task && python3 build.py 2>&1 | grep -v Debug | tail -6", cwd=WORK,
                             timeout=BUILD_TIMEOUT_S)
        print("build:", built["stdout"].strip()[-800:], flush=True)
        # Some builds ignore PCB_TASK_OUT and write where they report ("wrote /sandbox/scratch/x/starter").
        reported = re.search(r"wrote /sandbox/(\S+)/starter", built["stdout"])
        out_dir = reported.group(1) if reported else WORK + "/pcb_task/out"
        boards = sandbox.pull(out_dir)
        require_built_boards(boards)
        # build.py regenerates task_prompt.md on the pod; keep the local hand-in in step with it.
        exported = sandbox.exec("cat pcb_task/task_prompt.md", cwd=WORK, timeout=60)["stdout"]
        if exported.strip():
            open(os.path.join(handin_dir, "pcb_task", "task_prompt.md"), "w").write(exported)
    shutil.rmtree(built_dir, ignore_errors=True)
    for path, text in boards.items():
        target = os.path.join(built_dir, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        open(target, "w").write(text)
    return boards


def assemble(code, folder, handin_dir, built_dir, board_dir, stem):
    """The solver bundle in tasks/_ergo_night/<folder>/task_bundle plus a clean scratchpad copy."""
    bundle = f"{REPO}/tasks/_ergo_night/{folder}/task_bundle"
    shutil.rmtree(bundle, ignore_errors=True)
    names = [stem + suffix for suffix in BOARD_SUFFIXES if os.path.exists(os.path.join(built_dir, "starter", stem + suffix))]
    for subdir in ("workspace", "workspace/starter", "oracle/pcb_task/out/starter"):
        os.makedirs(os.path.join(bundle, subdir))
        for name in names:
            shutil.copy(os.path.join(built_dir, "starter", name), os.path.join(bundle, subdir, name))
    os.makedirs(os.path.join(bundle, "reference_solution"))
    for name in names:     # the original routing: build.py calls its folder gold (older hand-ins) or original
        candidates = [os.path.join(built_dir, folder_name, name) for folder_name in ("gold", "original")]
        original = next((path for path in candidates if os.path.exists(path)), os.path.join(built_dir, "starter", name))
        shutil.copy(original, os.path.join(bundle, "reference_solution", name))
    licence = next(os.path.join(board_dir, name) for name in LICENCE_NAMES if os.path.exists(os.path.join(board_dir, name)))
    shutil.copy(licence, os.path.join(bundle, "workspace", os.path.basename(licence)))
    shutil.copytree(os.path.join(handin_dir, "pcb_task", "oracle_src"), os.path.join(bundle, "oracle", "pcb_task", "oracle_src"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # The grader was written against the authoring workspace's eelib.py, which can be newer than the pod image's;
    # oracle graders put oracle/ first on sys.path, so this copy is the one they import.
    authoring_eelib = os.path.join(os.path.dirname(board_dir), "eelib.py")
    if os.path.exists(authoring_eelib):
        shutil.copy(authoring_eelib, os.path.join(bundle, "oracle", "eelib.py"))
    shutil.copy(os.path.join(handin_dir, "pcb_task", "task_prompt.md"), os.path.join(bundle, "task_prompt.md"))
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(WRAPPER.format(code=code, board=stem + ".kicad_pcb"))
    author = os.environ.get("TASK_AUTHOR", "Ergo")
    meta = {"title": os.environ.get("TASK_TITLE", f"[12-04] {code} (authored by {author}): group routing task, night ladder"), "domain": "pcb_si",
            "lever_ids": [], "fairness": "hidden_review", "submission_files": names,
            "sanity_cmd": f"test -f starter/{stem}.kicad_pcb",
            "summary": f"{author}'s {code} hand-in (prompt, blackout, grader unchanged), packaged by Claude 12-04."}
    json.dump(meta, open(os.path.join(bundle, "meta.json"), "w"), indent=1)
    clean_copy = f"{SCRATCHPAD}/bundles/night_{folder}"
    shutil.rmtree(clean_copy, ignore_errors=True)
    shutil.copytree(bundle, clean_copy)
    return bundle


def grade_through_wrapper(cfg, bundle, out_dir):
    """Grade gold and the starter exactly as the orchestrator does (bundle wrapper), one at a time on one pod."""
    os.makedirs(out_dir, exist_ok=True)
    results = {}
    with SandboxPool(cfg, "night-verify").claim() as sandbox:
        sandbox.push(read_tree(bundle, ""), "grade")
        for name, folder in (("gold", "reference_solution"), ("starter", "workspace")):
            started = time.time()
            sandbox.exec(f"nohup python3 oracle_grade.py {folder} > /sandbox/{name}.out 2> /sandbox/{name}.err &",
                         cwd="grade", timeout=60)
            while time.time() - started < GRADE_WAIT_S:
                time.sleep(POLL_S)
                if not sandbox.exec("pgrep -f '[o]racle_grade.py' || true", cwd="grade", timeout=60)["stdout"].strip():
                    break
            output = sandbox.exec(f"tail -n 1 /sandbox/{name}.out; echo; tail -c 1500 /sandbox/{name}.err",
                                  cwd="grade", timeout=60)["stdout"]
            seconds = time.time() - started
            try:
                results[name] = json.loads(output.strip().splitlines()[0])
            except (ValueError, IndexError):
                results[name] = {"passed": None, "raw": output[-1500:]}
            results[name]["wall_s"] = round(seconds)
            json.dump(results[name], open(os.path.join(out_dir, name + ".json"), "w"), indent=1)
            failed = [c["name"] for c in results[name].get("checks", []) if not c.get("passed")]
            print(f"{name}: passed={results[name].get('passed')} checks={len(results[name].get('checks', []))} "
                  f"failed={failed[:12]} wall_s={seconds:.0f}", flush=True)
            if results[name].get("passed") is None:
                print("   raw:", results[name]["raw"][-800:], flush=True)
    return results


def main():
    folder, run_id = sys.argv[1], sys.argv[2]
    authoring = f"{REPO}/tasks/_ergo_night/{folder}"
    board_dir = os.path.join(authoring, "bundle", "workspace", "board")
    stem = os.path.splitext(next(n for n in os.listdir(board_dir) if n.endswith(".kicad_pcb")))[0]
    title = json.load(open(os.path.join(authoring, "bundle", "meta.json")))["title"]
    code = re.search(r" (?:authors|continues) (\S+)", title).group(1)
    handin_dir = os.path.join(authoring, "handin")
    if run_id != "local":  # "local": the hand-in folder was written by hand (Claude-authored task)
        rollout = extract_handin(run_id, handin_dir)
        print(code, "hand-in:", rollout.get("turns"), "turns", rollout.get("cost_usd"), "usd", rollout.get("stop_reason"))
    cfg = Cfg.load(REPO + "/configs/local.env")
    built_dir = f"{SCRATCHPAD}/night/built/{folder}"
    boards = build_boards(cfg, board_dir, handin_dir, os.path.join(authoring, "bundle", "workspace", "eelib.py"), built_dir)
    print("built:", sorted(boards))
    bundle = assemble(code, folder, handin_dir, built_dir, board_dir, stem)
    print("bundle:", bundle)
    grade_through_wrapper(cfg, bundle, f"{SCRATCHPAD}/night/verify/{folder}")


if __name__ == "__main__":
    main()
