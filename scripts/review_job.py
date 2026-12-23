"""Run one expert-review job: a Claude analysis, or an Ergo re-author with a regrade (and optionally a rerun).

  .venv/bin/python scripts/review_job.py JOB_DIR

The dashboard creates JOB_DIR with context.json and starts this script (orchestrator/review_jobs.py). Progress goes to
JOB_DIR/job.json, which the Expert review tab shows. Needs, from the dashboard's shell: the R2_* keys (to fetch
bundles and hand-ins), AWS_BEARER_TOKEN_BEDROCK and Docker (Ergo in pi), and the cluster config (regrading in pods).
Claude parts run on the local subscription with no API key.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "breaker_loop", "helpers"))
from orchestrator import expert_review, review_claude, review_context, review_jobs, run_bundle  # noqa: E402  (needs the repo root)
from orchestrator.config import Cfg  # noqa: E402
import pi_cost_cap  # noqa: E402  (breaker_loop/helpers)

BREAKER_DIR = os.path.join(REPO_ROOT, "breaker_loop")
RUN_PI_SCRIPT = os.path.join(BREAKER_DIR, "rounds", "pi_trial", "run_pi.sh")
COST_CAP_SCRIPT = os.path.join(BREAKER_DIR, "helpers", "pi_cost_cap.py")
RUN_SINGLE_RUNG_SCRIPT = os.path.join("helpers", "run_single_rung.py")       # run from breaker_loop/
GRADE_CONTROLS_SCRIPT = os.path.join(REPO_ROOT, "scripts", "grade_controls.py")
AUTHORING_RULES = os.path.join("breaker_loop", "masterPrompt", "MASTER_AUTHORING_RULES.md")
TASK_BUNDLES_DIR = os.path.join("tasks", "_ergo_night")
DOCKER_BIN_DIRS = (os.path.expanduser("~/.docker/bin"),)                     # Docker Desktop on macOS, not on PATH
API_KEY_ENVS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")                 # Claude runs on the subscription
RERUN_LOCK_PATH = os.path.join(REPO_ROOT, "data", "review_rerun.lock")       # one rerun at a time: the rung has one port
RERUN_LOCK_POLL_S = 60
GRADE_TIMEOUT_S = 1700                                                       # per control, as the breaker loop grades
CONTROLS = {"gold": "reference_solution", "starter": os.path.join("workspace", "starter")}
HANDIN_SUBDIRS = ("deliverable", os.path.join("controls", "attempt"))        # where an output folder keeps the hand-in
CACHE_DIR_NAMES = ("__pycache__",)
FAILED_CHECKS_IN_SUMMARY = 6
TIME_FORMAT = "%Y-%m-%d %H:%M"
NEW_TITLE_FORMAT = "[BREAKER LOOP {loop}] {code} (Ergo re-author from expert review {date})"


def main():
    """Run the job named by JOB_DIR and record done or failed."""
    job_dir = sys.argv[1]
    context = read_json(os.path.join(REPO_ROOT, job_dir, review_jobs.CONTEXT_FILE))
    set_status(job_dir, state="running", step="starting", pid=os.getpid())
    try:
        summary = run_analysis(job_dir, context) if context["kind"] == "analysis" else run_reauthor(job_dir, context)
        set_status(job_dir, state="done", step="finished", message=summary, finished_at=time.strftime(TIME_FORMAT))
    except Exception as e:   # any failure ends the job; job.log keeps the traceback
        set_status(job_dir, state="failed", message=f"{type(e).__name__}: {e}", finished_at=time.strftime(TIME_FORMAT))
        raise


def set_status(job_dir, **changes):
    """Merge into job.json and echo to job.log."""
    review_jobs.update_status(job_dir, changes)
    print(time.strftime(TIME_FORMAT), json.dumps(changes), flush=True)


def read_json(path):
    with open(path) as handle:
        return json.load(handle)


# ---- analysis ----------------------------------------------------------------------------------------------
def run_analysis(job_dir, context):
    """Fetch the task's files, have Claude write the verdict and notes, store them on the review entry."""
    fetch_task_files(job_dir, context)
    set_status(job_dir, step="Claude is reading the task, grader and hand-ins")
    verdict, notes, cost_usd = review_claude.analyse(context)
    expert_review.set_analysis(context["key"], verdict, notes)
    return f"verdict: {verdict}" + (f" (${cost_usd:.2f} of subscription use)" if cost_usd else "")


def fetch_task_files(job_dir, context):
    """Bring every run's bundle and output folder onto this machine (skipping what is already here)."""
    set_status(job_dir, step="fetching bundles and hand-ins from R2")
    for attempt in context["runs"]:
        if attempt.get("output_dir"):
            try_fetch(attempt["output_dir"])
        if not attempt.get("bundle_dir") and attempt.get("output_dir"):     # bundle_dir.txt is in the output folder
            attempt["bundle_dir"] = run_bundle.known_bundle_dir(attempt["run_id"], attempt)
        if attempt.get("bundle_dir"):
            try_fetch(attempt["bundle_dir"])


def try_fetch(path):
    """Fetch a path's archive folder; a path that was never archived (or is gone) is skipped with a log line."""
    try:
        print(run_bundle.ensure_local(path), flush=True)
    except run_bundle.RunBundleError as e:
        print(f"skipped {path}: {e}", flush=True)


# ---- re-author ---------------------------------------------------------------------------------------------
def run_reauthor(job_dir, context):
    """Ergo re-authors the chosen run's bundle; regrade gold, starter and hand-ins; optionally rerun the rung."""
    fetch_task_files(job_dir, context)
    source_bundle = chosen_bundle(context)
    new_loop = os.path.basename(job_dir)
    ergo_cost_usd = run_ergo(job_dir, context, source_bundle)
    new_bundle = install_bundle(job_dir, new_loop, context)
    regrade = regrade_controls(job_dir, new_bundle, context)
    title = record_new_round(job_dir, new_loop, new_bundle, context)
    summary = f"Ergo ${ergo_cost_usd:.2f} -> {new_bundle}. Regrade: " + "; ".join(f"{name} {line}" for name, line in regrade.items())
    if context["kind"] != "reauthor_rerun":
        return summary
    if not regrade.get("gold", "").startswith("PASS"):
        return summary + ". Rerun skipped: gold does not pass the re-authored grader."
    return summary + ". Rerun: " + rerun(job_dir, new_loop, title)


def chosen_bundle(context):
    """The bundle of the run the expert re-authors from (the run open in the dashboard)."""
    attempt = next(attempt for attempt in context["runs"] if attempt["run_id"] == context["chosen_run_id"])
    bundle_dir = attempt.get("bundle_dir") or run_bundle.known_bundle_dir(attempt["run_id"], attempt)
    if not bundle_dir or not os.path.isdir(os.path.join(REPO_ROOT, bundle_dir)):
        raise run_bundle.RunBundleError(f"the task bundle of {attempt['run_id']} is not on this machine")
    return bundle_dir


def run_ergo(job_dir, context, source_bundle):
    """Build Ergo's workspace and brief, run it in pi under the dollar cap, and return what it spent."""
    cfg = Cfg.load()
    fix_bundle = prepare_fix_bundle(job_dir, context, source_bundle)
    pi_dir = os.path.join(REPO_ROOT, job_dir, "pi_" + os.path.basename(job_dir))
    set_status(job_dir, step=f"Ergo is re-authoring (cap ${cfg.REVIEW_REAUTHOR_CAP_USD:.2f})")
    environment = tool_environment()
    subprocess.run(["bash", RUN_PI_SCRIPT, fix_bundle, pi_dir], check=True, env=environment)
    subprocess.run([sys.executable, COST_CAP_SCRIPT, pi_dir, "pi_" + os.path.basename(pi_dir), str(cfg.REVIEW_REAUTHOR_CAP_USD),
                    str(cfg.REVIEW_REAUTHOR_MAX_MINUTES)], check=True, env=environment)
    cost_usd = pi_cost_cap.job_cost_usd(os.path.join(pi_dir, "out", "events.jsonl"))
    set_status(job_dir, ergo_cost_usd=round(cost_usd, 2))
    return cost_usd


def tool_environment():
    """This environment with Docker Desktop's folder on PATH and no Anthropic API key."""
    environment = {name: value for name, value in os.environ.items() if name not in API_KEY_ENVS}
    extra_dirs = [folder for folder in DOCKER_BIN_DIRS if os.path.isdir(folder)]
    environment["PATH"] = os.pathsep.join(extra_dirs + [environment.get("PATH", "")])
    if not environment.get("AWS_BEARER_TOKEN_BEDROCK"):
        raise RuntimeError("AWS_BEARER_TOKEN_BEDROCK is not set: start the dashboard from a shell that has it")
    return environment


def prepare_fix_bundle(job_dir, context, source_bundle):
    """fix_bundle/ with workspace/{task_bundle, rules, earlier grades} and the brief as task_prompt.md."""
    fix_bundle = os.path.join(REPO_ROOT, job_dir, "fix_bundle")
    workspace = os.path.join(fix_bundle, "workspace")
    shutil.copytree(os.path.join(REPO_ROOT, source_bundle), os.path.join(workspace, "task_bundle"),
                    ignore=shutil.ignore_patterns(*CACHE_DIR_NAMES, "*.pyc"))
    shutil.copy(os.path.join(REPO_ROOT, AUTHORING_RULES), workspace)
    copy_earlier_grades(context, os.path.join(workspace, "earlier_grades"))
    with open(os.path.join(fix_bundle, "task_prompt.md"), "w") as handle:
        handle.write(reauthor_brief(context))
    return fix_bundle


def copy_earlier_grades(context, folder):
    """Each run's grade.json, named after its run, so Ergo sees how solvers failed."""
    os.makedirs(folder, exist_ok=True)
    for attempt in context["runs"]:
        grade_path = os.path.join(REPO_ROOT, attempt.get("output_dir") or "", "grade.json")
        if attempt.get("output_dir") and os.path.isfile(grade_path):
            shutil.copy(grade_path, os.path.join(folder, attempt["run_id"] + ".json"))


def reauthor_brief(context):
    """Ergo's brief: the expert's notes are the job; Claude's critique is background."""
    return REAUTHOR_BRIEF.format(code=review_context_code(context), label=context.get("label") or context["key"],
                                 improvement_notes=context["improvement_notes"].strip(),
                                 fairness_notes=(context.get("fairness_notes") or "(none)").strip())


def review_context_code(context):
    """The task code (e.g. KRIA-NETS-5) of the review entry."""
    return review_context.split_key(context["key"])[1]


REAUTHOR_BRIEF = """# Re-author job: {code}, from the expert's review

You authored {label}. A human EE expert reviewed it and the solver attempts on it. The task is in
`/sandbox/workspace/task_bundle/`:

- `task_prompt.md`: the solver's prompt. `workspace/`: what the solver gets (the starter board is in `workspace/starter/`).
- `reference_solution/`: the gold board. `oracle/pcb_task/oracle_src/`: the grader. `oracle_grade.py`: its wrapper.

Earlier solver grades are in `/sandbox/workspace/earlier_grades/`; the project rules are in
`/sandbox/workspace/MASTER_AUTHORING_RULES.md`.

## What the expert asks for (this is the job)

{improvement_notes}

## Claude's earlier critique (background; the expert's notes win where they differ)

{fairness_notes}

## Rules

- Gold must pass every check: `cd /sandbox/workspace/task_bundle && PYTHONPATH=oracle python3 oracle_grade.py reference_solution`
- The starter must still fail.
- Change only what the expert's notes need. Keep the board, the net list and the other hidden limits as they are,
  unless the notes say otherwise. Keep hidden limits hidden.
- Do not add routing hints, widths or gaps to the prompt, and do not give the solver any grader or checker.
- The budget is small: reuse the existing code, do not re-explore the board, run the full grader only when you need it.

Leave the fixed task in place in `/sandbox/workspace/task_bundle/`. Write `/sandbox/workspace/FIX_REPORT.md` as you
go (so the work survives if the job is stopped): each change and why, gold's result before and after, the starter's
result.
"""


def install_bundle(job_dir, new_loop, context):
    """Copy Ergo's bundle to tasks/_ergo_night/<loop>/task_bundle with FIX_REPORT.md, its title updated, no caches."""
    pi_workspace = os.path.join(REPO_ROOT, job_dir, "pi_" + new_loop, "workspace")
    new_bundle = os.path.join(TASK_BUNDLES_DIR, new_loop, "task_bundle")
    shutil.copytree(os.path.join(pi_workspace, "task_bundle"), os.path.join(REPO_ROOT, new_bundle),
                    ignore=shutil.ignore_patterns(*CACHE_DIR_NAMES, "*.pyc"))
    report = os.path.join(pi_workspace, "FIX_REPORT.md")
    if os.path.isfile(report):
        shutil.copy(report, os.path.join(REPO_ROOT, TASK_BUNDLES_DIR, new_loop))
    set_bundle_title(new_bundle, new_title(new_loop, context))
    set_status(job_dir, new_bundle=new_bundle, has_fix_report=os.path.isfile(report))
    return new_bundle


def new_title(new_loop, context):
    return NEW_TITLE_FORMAT.format(loop=new_loop, code=review_context_code(context), date=time.strftime("%m-%d"))


def set_bundle_title(bundle_dir, title):
    """Write the new title into the bundle's meta.json (the dashboard and run titles come from it)."""
    meta_path = os.path.join(REPO_ROOT, bundle_dir, "meta.json")
    meta = read_json(meta_path) if os.path.isfile(meta_path) else {}
    meta["title"] = title
    with open(meta_path, "w") as handle:
        json.dump(meta, handle, indent=1)


# ---- regrade and rerun -------------------------------------------------------------------------------------
def regrade_controls(job_dir, new_bundle, context):
    """Grade gold, the starter and each earlier hand-in with the re-authored grader; {control: one-line result}."""
    controls_dir = os.path.join(REPO_ROOT, job_dir, "regrade", "controls")
    for control_name, subdir in CONTROLS.items():
        copy_board_files(os.path.join(REPO_ROOT, new_bundle, subdir), os.path.join(controls_dir, control_name))
    for attempt in context["runs"]:
        handin = find_handin(attempt)
        if handin:
            copy_board_files(handin, os.path.join(controls_dir, handin_control_name(attempt)))
    set_status(job_dir, step="regrading gold, the starter and earlier hand-ins in pods")
    grade_path = os.path.join(REPO_ROOT, job_dir, "regrade", "grade.json")
    subprocess.run([sys.executable, GRADE_CONTROLS_SCRIPT, new_bundle, controls_dir, "--timeout", str(GRADE_TIMEOUT_S),
                    "--json", grade_path], cwd=REPO_ROOT, check=True)
    results = {name: grade_line(grade) for name, grade in read_json(grade_path).items()}
    set_status(job_dir, regrade=results)
    return results


def copy_board_files(source_dir, destination_dir):
    """Copy the KiCad files of one board folder (no subfolders)."""
    os.makedirs(destination_dir, exist_ok=True)
    for path in glob.glob(os.path.join(source_dir, "*.kicad_*")):
        shutil.copy(path, destination_dir)


def find_handin(attempt):
    """The folder holding the run's handed-in board, or None."""
    for subdir in HANDIN_SUBDIRS:
        folder = os.path.join(REPO_ROOT, attempt.get("output_dir") or "-", subdir)
        if glob.glob(os.path.join(folder, "*.kicad_pcb")):
            return folder
    return None


def handin_control_name(attempt):
    """A control folder name per hand-in: model and run start time."""
    model = (attempt.get("model") or "model").replace("/", "_")
    return f"{model}_{attempt['run_id'][:len('20261222-153104')]}"


def grade_line(grade):
    """PASS n/n, or FAIL n/m with the first failed checks."""
    checks = grade.get("checks", [])
    passed = [check for check in checks if check.get("passed")]
    failed = [check["name"] for check in checks if not check.get("passed")]
    head = "PASS" if grade.get("passed") else "FAIL"
    detail = (": " + ", ".join(failed[:FAILED_CHECKS_IN_SUMMARY]) + (" …" if len(failed) > FAILED_CHECKS_IN_SUMMARY else "")) if failed else ""
    return f"{head} {len(passed)}/{len(checks)}{detail}"


def record_new_round(job_dir, new_loop, new_bundle, context):
    """round_1/state.json for the re-authored task (so solvers can run on it) and its key as a review alias."""
    title = new_title(new_loop, context)
    gold_line = (review_jobs.read_status(job_dir).get("regrade") or {}).get("gold", "")
    package = {"is_ok": gold_line.startswith("PASS"), "bundle": home_relative_path(os.path.join(REPO_ROOT, new_bundle)),
               "title": title, "original_failing": [] if gold_line.startswith("PASS") else [gold_line]}
    round_dir = os.path.join(REPO_ROOT, job_dir, "round_1")
    os.makedirs(round_dir, exist_ok=True)
    with open(os.path.join(round_dir, "state.json"), "w") as handle:
        json.dump({"package": package}, handle, indent=1)
    expert_review.add_alias(context["key"], f"{new_loop} {review_context_code(context)}")
    return title


def home_relative_path(path):
    """~/... when the path is under the home folder (how round states record bundles, with no user name), else as is."""
    home = os.path.expanduser("~")
    return os.path.join("~", os.path.relpath(path, home)) if path.startswith(home + os.sep) else path


def rerun(job_dir, new_loop, title):
    """Run the rerun rung on the re-authored round (one rerun at a time) and return its verdict line."""
    cfg = Cfg.load()
    rerun_loop = f"fill_{new_loop}1_{cfg.REVIEW_RERUN_RUNG.lower()}"
    with RerunLock(job_dir):
        set_status(job_dir, step=f"{cfg.REVIEW_RERUN_RUNG} is solving the re-authored task", rerun_loop=rerun_loop)
        with open(os.path.join(REPO_ROOT, job_dir, "rerun.console.out"), "w") as console:
            subprocess.run([sys.executable, RUN_SINGLE_RUNG_SCRIPT, cfg.REVIEW_RERUN_SOLVER_CONFIG, rerun_loop,
                            cfg.REVIEW_RERUN_RUNG, new_loop, "1"], cwd=BREAKER_DIR, env=solver_environment(),
                           stdout=console, stderr=subprocess.STDOUT, check=True)
    attempt = read_json(os.path.join(BREAKER_DIR, "rounds", rerun_loop, f"attempt_{cfg.REVIEW_RERUN_RUNG.lower()}.json"))
    set_status(job_dir, rerun={"verdict": attempt.get("verdict"), "failing_checks": attempt.get("failing_checks")})
    return f"{cfg.REVIEW_RERUN_RUNG} {attempt.get('verdict')} ({attempt.get('stop_reason')})"


def solver_environment():
    """The solver's environment: no Anthropic key (subscription), PYTHONDONTWRITEBYTECODE as the lane scripts set."""
    environment = {name: value for name, value in os.environ.items() if name not in API_KEY_ENVS}
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


class RerunLock:
    """Holds data/review_rerun.lock while a rerun runs; waits while another live job holds it."""

    def __init__(self, job_dir):
        self.job_dir = job_dir

    def __enter__(self):
        while True:
            try:
                descriptor = os.open(RERUN_LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(descriptor, str(os.getpid()).encode())
                os.close(descriptor)
                return self
            except FileExistsError:
                if not self.holder_is_alive():
                    os.remove(RERUN_LOCK_PATH)
                    continue
                set_status(self.job_dir, step="waiting for another rerun to finish")
                time.sleep(RERUN_LOCK_POLL_S)

    def holder_is_alive(self):
        try:
            with open(RERUN_LOCK_PATH) as handle:
                return review_jobs.is_process_alive(int(handle.read().strip() or 0))
        except (OSError, ValueError):
            return False

    def __exit__(self, *exception):
        os.remove(RERUN_LOCK_PATH)


if __name__ == "__main__":
    main()
