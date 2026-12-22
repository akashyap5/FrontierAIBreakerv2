"""Frontier-breaker loop: rounds in which Ergo authors a harder variant of a PCB routing task and a solver ladder
tries it.

Each round, in a fixed order:
  1. Summarize (round 1 only): Ergo summarizes the task's history attempts from the config.
  2. Author: Ergo gets the author prompt, the master rules, the documented breaks, every summary so far and the lever
     ledger, and hands in a new task variant (the levers it used in its strategy report).
  3. Package: the hand-in is built on a pod; the original routing must pass and the starter must fail, or the round
     stops (user 12-18: gold must pass; tiers set from the original make that possible).
  4. Ladder: Fable high, then Neon high, then Astra high; the ladder stops at the first pass.
  5. Review: Ergo summarizes this round's ladder attempts (the next round authors from them); when Fable and Neon
     both failed it also writes up each break (what failed and the trick that caught the model).
  6. Record: one row per round in the lever ledger with the author's levers and each model's verdict; when the
     frontier broke, Ergo's write-up rows go into the master DOCUMENTED_FRONTIER_BREAKS.md (unreviewed) and the raw
     failing checks into the loop's BREAKS_FOUND.md.

Steps 1 and 5, the history context (summaries, documented breaks, strategy reports) and the break write-ups run only
with --with-history. Without it the author sees the master files, the board and the lever ledger (levers and each
model's result) only, and a round records just its ledger row.

Every step writes its result to rounds/<loop>/round_<n>/state.json and is skipped when re-run, so an interrupted loop
resumes where it stopped. A void solver attempt (no grade) stops the loop for a person to look at.

    .venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/jetson.json --rounds 2
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --author-prompt PATH   # any author prompt
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --dry-run              # bundles only, no models
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --env configs/desktop.env   # another cluster config
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --with-history          # summaries, breaks, ledger
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --hand-authored         # hand-in written outside
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

LOOP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(LOOP_DIR)
HELPERS = os.path.join(LOOP_DIR, "helpers")
TOOLS = os.path.join(REPO, "tasks", "_ergo_night", "learnable", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, REPO)
import make_learn_bundle  # noqa: E402  (render_attempt, the authoring deliverables grader)
import make_summary_bundle  # noqa: E402  (the summary deliverables grader and gate placeholder)
import package_handin  # noqa: E402  (build on a pod, assemble the solver bundle, grade the original and starter)
import deliverable_graders  # noqa: E402  (the loop's own authoring and review deliverables checks)
from lane_score import lane_score  # noqa: E402  (0.25 per passing lane on four-lane tasks)
from orchestrator.config import Cfg  # noqa: E402

PYTHON = os.path.join(REPO, ".venv", "bin", "python")
DEFAULT_ENV = "configs/local.env"       # cluster and harness settings; --env picks another file
EELIB = os.path.join(REPO, "docker", "eelib.py")
AUTHORING_ROOT = os.path.join(REPO, "tasks", "_ergo_night")
ENV_TEMPLATE = os.path.join(HELPERS, "ENV_TEMPLATE.md")

ERGO_MODEL = "amazon/ergo-1.0"
ERGO_PROVIDER = "amazon-bedrock"
ERGO_MAX_TURNS = 400
ERGO_TOKEN_BUDGET = 4000000
ERGO_ATTEMPT_TIMEOUT_S = 14400         # 4 h: large boards (Marble, 44 MB) made 90 min end authoring at $1.95 of $7
ERGO_CMD_TIMEOUT_S = 900              # per tool call; the pod's sandboxd caps any command at 900 s
ERGO_GRADE_TIMEOUT_S = 300
AUTHORING_STDOUT_CHARS = 60000          # authoring runs see full output and keep their whole history
AUTHORING_STDERR_CHARS = 10000
RUN_ID_PATTERN = re.compile(r"run (\d+-\d+-train)")
VOID_FAILURE_MARK = "rollout_error"     # the attempt stopped on an infrastructure error (pod lost), not by its own end
MAX_ERGO_RESUMES = 2

TASK_FILES = ["LEARNABLE_STRATEGY.md", "DESIGN.md", "AUTHOR_REPORT.md", "PROGRESS.md", "build.py", "task_prompt.md",
              "control_grades.json", "oracle_src/oracle_grade.py", "oracle_src/si_checks.py", "oracle_src/zdiff2d.py",
              "oracle_src/drc_baseline.py", "oracle_src/board_integrity.py", "oracle_src/REVIEW_RULES.md"]
STRATEGY_STUB = "(to write)\n"
LEVERS_HEADING = "## Levers"
STARTER_FAIL_MARK = "starter: passed=False"
# package_handin prints the original routing's grade under the name "gold"; it must read passed=True
ORIGINAL_GRADE_PATTERN = re.compile(r"^gold: passed=(True|False) .*?failed=(\[.*?\])", re.MULTILINE)
BREAKS_MASTER_HEADING = ("## Found by the breaker loop (written by Ergo after the frontier failed; unreviewed: the "
                         "grader was not audited)")
NO_HISTORY_NOTE = """

## Levers only
`DOCUMENTED_FRONTIER_BREAKS.md` and earlier summaries are not in this workspace: ignore the instructions that mention
them. `notes/variants.md` is the lever history: each earlier variant's levers and each model's result on it. Pick
your levers from it, the master rules and the board itself.
"""
HAND_AUTHOR_NAME = "Claude"               # who writes a --hand-authored hand-in
HAND_AUTHORED_RUN_ID = "local"          # package_handin's name for a hand-in written outside an Ergo run
BREAKS_PROMPT = """

## Also write `summaries/BREAKS.md` (Fable and Neon both failed {code})
A table in the columns of `DOCUMENTED_FRONTIER_BREAKS.md`, header row included:
`| # | Version, model | What failed | Value | Limit | Note |`. One row per failing check that a careful engineer
would have met; put `-` in the `#` column (the loop numbers it). Copy value and limit from the grader verdict
unchanged. In Note, say in one or two sentences what caught the model (the trick: which property of the task it
missed and what it did instead). If a failure looks like a grader error rather than a model mistake, say so in Note.
"""
COPY_IGNORED = shutil.ignore_patterns("__pycache__", "*.pyc", "out", "grade_work")

HANDIN_COST_CAP_USD = "3"               # Claude hand-in session after a reply or token cap (as on 12-09)
HANDIN_TIMEOUT_S = "900"
HANDIN_MAX_TOKENS = "96000"
HANDIN_TURNS = "3"
AGY_PRICES = {"AGY_PIN": "3", "AGY_PCACHE": "0.15", "AGY_POUT": "15"}     # Neon list price per million tokens
AGY_DIR = os.path.expanduser("~/.gemini/antigravity-cli")
# agy's cross-conversation memory is set aside during a run so one attempt cannot read another's notes
AGY_MEMORY_ITEMS = ["conversation_summaries.db", "conversation_summaries.db-wal", "conversation_summaries.db-shm",
                    "jetbox_summaries_proto.pb", "implicit"]
SUBSCRIPTION_ONLY_UNSET = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")    # Claude runs use the plan, never the API
PRICE_TEXT = {
    "claude": "$8 per million input tokens, $0.20 per million cached input tokens, $10 / $16 per million 5-minute / "
              "1-hour cache writes, $40 per million output tokens",
    "agy": "$3 per million input tokens, $0.15 per million cached input tokens, $15 per million output tokens",
    "codex": "$8 per million input tokens, $0.40 per million cached input tokens, $40 per million output tokens",
}
INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"
VERDICT_PASS, VERDICT_FAIL, VERDICT_VOID = "PASS", "FAIL", "VOID"
FRONTIER_LABELS = ("FABLE", "NEON")     # a round "broke" the frontier when both of these fail
FAILING_CHECKS_SHOWN = 6
NOT_RUN = "not run"
MAX_PACKAGE_REPAIRS = 2                 # Ergo's tries at fixing a hand-in that failed packaging
DEFAULT_REPAIR_BUDGET_USD = 2.0         # per try, unless the task setting names repair_budget_usd
# Steps that open a round; with --finish-last-round only these are held to the Ergo cap.
ROUND_START_STEPS = ("summary", "author")
PACKAGE_OUTPUT_FILE = "packaging/PACKAGE_OUTPUT.txt"
REPAIR_PROMPT = """# Fix {code}: your hand-in failed the packaging check (try {attempt} of {tries}, budget ${budget})

After your authoring run ended, the loop rebuilt your hand-in on a fresh pod and graded the original routing and the
starter. That check failed: the starter must fail, and both grades must give a verdict. `{output}` is the loop's
full output for that check.

`pcb_task/` is your hand-in as you left it. Find the cause, fix it in `pcb_task/`, then rebuild and grade the original
and the starter on the pod with your final code before you hand in. Keep the task itself (nets, levers, limits)
unless the fault is in it. `control_grades.json` starts empty: write the new grades of the original and the starter
into it, and keep `PROGRESS.md` current. Add no new files.
`POD_NOTES.md` has the container limits.
"""
NO_LADDER_COLUMN = "solvers"            # ledger column when a loop only authors (no ladder)
ATTEMPT_SUMMARY_FILE = "attempt_summary.json"   # written by each runner; holds stop_main
SECONDS_PER_MINUTE = 60


# ---------- small utilities ----------

def log(state_dir, text):
    """Append one time-stamped line to the loop log and echo it."""
    line = f"{time.strftime('%m-%d %H:%M')} {text}"
    print(line, flush=True)
    with open(os.path.join(state_dir, "loop.log"), "a") as log_file:
        log_file.write(line + "\n")


def loop_path(path):
    """A config path: masterPrompt/... is relative to this folder, everything else to the repository."""
    return os.path.join(LOOP_DIR if path.startswith("masterPrompt/") else REPO, path)


def read_text(path, default=""):
    return open(path).read() if os.path.exists(path) else default


def run_command(command, env_extra=None, env_unset=(), log_path=None):
    """Run a command list from the repository root; returns its combined output (also written to log_path)."""
    environment = {key: value for key, value in os.environ.items() if key not in env_unset}
    environment.update(env_extra or {})
    result = subprocess.run(command, cwd=REPO, env=environment, capture_output=True, text=True)
    output = result.stdout + result.stderr
    if log_path:
        open(log_path, "w").write(output)
    return output


class RoundState:
    """The finished steps of one round, kept in round_<n>/state.json so a re-run skips them."""

    def __init__(self, round_dir):
        self.path = os.path.join(round_dir, "state.json")
        self.steps = json.load(open(self.path)) if os.path.exists(self.path) else {}

    def get(self, step):
        return self.steps.get(step)

    def save(self, step, value):
        self.steps[step] = value
        json.dump(self.steps, open(self.path, "w"), indent=1)


# ---------- step 1: summarize ----------

def summarize(loop, round_number, state):
    """Ergo summarizes the attempts this round builds on; returns the folder holding all summaries so far."""
    summaries_dir = os.path.join(loop.state_dir, "summaries")
    if not loop.has_history or (round_number > 1 and previous_round_was_reviewed(loop, round_number)):
        return summaries_dir
    if state.get("summary") is None:
        attempts, prompt_path = attempts_to_summarize(loop, round_number)
        folder = f"{loop.name}_r{round_number}_summary"
        code = round_code(loop, round_number - 1) if round_number > 1 else loop.config["history_name"]
        bundle = build_summary_bundle(loop, folder, code, attempts, prompt_path)
        state.save("summary", {"bundle": bundle, "folder": folder, "attempts": len(attempts)})
    outcome = state.get("summary")
    if not loop.is_dry_run and not outcome.get("is_filed"):
        final_files = ergo_until_finished(loop, round_number, state, "summary", loop.config["summary_budget_usd"])
        file_summaries(final_files, summaries_dir, f"round_{round_number}")
        outcome["is_filed"] = True
        state.save("summary", outcome)
    log(loop.state_dir, f"round {round_number}: summary {outcome.get('run_id', '(dry run)')}, "
                        f"{outcome['attempts']} attempts, ${outcome.get('cost_usd', 0):.2f}")
    return summaries_dir


def previous_round_was_reviewed(loop, round_number):
    """True when the previous round's review job already filed summaries of its ladder attempts."""
    previous = RoundState(os.path.join(loop.state_dir, f"round_{round_number - 1}"))
    return bool((previous.get("review") or {}).get("is_filed"))


def attempts_to_summarize(loop, round_number):
    """Round 1: the config's history attempts. Later rounds: the previous round's graded ladder attempts."""
    if round_number == 1:
        return loop.config["history_attempts"], loop_path(loop.config["history_prompt"])
    previous = RoundState(os.path.join(loop.state_dir, f"round_{round_number - 1}"))
    graded = [attempt for attempt in (previous.get("ladder") or []) if attempt["verdict"] != VERDICT_VOID]
    previous_bundle = (previous.get("package") or {}).get("bundle", "")
    return graded, os.path.join(previous_bundle, "task_prompt.md")


def build_summary_bundle(loop, folder, code, attempts, prompt_path, needs_breaks=False):
    """Bundle for a summary or review job: attempt files with their review notes, the prompt the models saw, the
    rules; with needs_breaks, the job also writes the break write-up (summaries/BREAKS.md)."""
    bundle = fresh_bundle_dir(folder)
    workspace = os.path.join(bundle, "workspace")
    for subfolder in ("kimi_runs", "summaries"):
        os.makedirs(os.path.join(workspace, subfolder))
    deliverables = make_summary_bundle.SUMMARY_FILES + ([deliverable_graders.BREAKS_FILE] if needs_breaks else [])
    for name in deliverables:                               # the gate needs a starter for every deliverable
        open(os.path.join(workspace, name), "w").write(STRATEGY_STUB)
    copy_master_files(loop, workspace)
    copy_breaks(loop, workspace)
    labels = [write_attempt_file(workspace, attempt, prompt_path) for attempt in attempts]
    make_summary_bundle.write_reference(bundle, labels)
    if needs_breaks:
        deliverable_graders.write_breaks_placeholder(bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(deliverable_graders.review_grader_text(
        labels, needs_breaks, make_summary_bundle.SUMMARY_MAX_CHARS, make_summary_bundle.ANALYSIS_MAX_CHARS))
    budget = loop.config["summary_budget_usd"]
    prompt = open(loop_path(loop.config["summary_prompt"])).read().format(
        code=code, board=loop.config["board_label"], labels=", ".join(labels), budget=budget)
    if needs_breaks:
        prompt += BREAKS_PROMPT.format(code=code)
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt)
    write_meta(bundle, f"[BREAKER LOOP {loop.name}] Ergo 1.0 summarizes {code} (${budget})", deliverables, "summaries")
    return bundle


def write_attempt_file(workspace, attempt, prompt_path):
    """kimi_runs/<LABEL>-A<n>.md (with the review note, if any) and versions/<LABEL>/task_prompt.md; returns the name."""
    version_dir = os.path.join(workspace, "versions", attempt["label"])
    os.makedirs(version_dir, exist_ok=True)
    shutil.copy(prompt_path, os.path.join(version_dir, "task_prompt.md"))
    number = len(glob.glob(os.path.join(workspace, "kimi_runs", attempt["label"] + "-A*.md"))) + 1
    name = f"{attempt['label']}-A{number}"
    rollout = json.load(open(rollout_path(attempt["run_id"], attempt["rollout"])))
    text = make_learn_bundle.render_attempt(name, rollout).replace(
        f"# Kimi attempt {name}", f"# Kimi attempt {name} (run {attempt['run_id']}, {attempt['rollout']})", 1)
    note = review_note(attempt["run_id"], attempt["rollout"])
    if note:
        text = text.replace("\n## Grader verdict", f"\nReviewer note (human review of this grade): {note}\n\n"
                                                   "## Grader verdict", 1)
    open(os.path.join(workspace, "kimi_runs", name + ".md"), "w").write(text)
    return name


def rollout_path(run_id, rollout_name):
    paths = glob.glob(os.path.join(REPO, "runs", run_id, "tasks", "*", "rollouts", rollout_name + ".json"))
    if not paths:
        raise FileNotFoundError(f"no rollout {rollout_name} in runs/{run_id}")
    return paths[0]


def review_note(run_id, rollout_name):
    """The curation note for an attempt (REAL FAIL, GRADER FAIL, ...), or ''."""
    curation = json.load(open(os.path.join(REPO, "runs", "curation.json")))
    return curation.get("notes", {}).get(f"{run_id}/{rollout_name}", "")


def file_summaries(final_files, summaries_dir, prefix):
    """Keep a summary job's files as <prefix>_RUN_SUMMARIES.md, <prefix>_LEVER_ANALYSIS.md (and _BREAKS.md)."""
    os.makedirs(summaries_dir, exist_ok=True)
    for name in ("RUN_SUMMARIES", "LEVER_ANALYSIS", "BREAKS"):
        text = final_files.get(f"summaries/{name}.md", "")
        if text.strip():
            open(os.path.join(summaries_dir, f"{prefix}_{name}.md"), "w").write(text)


# ---------- step 2: author ----------

def author(loop, round_number, state, summaries_dir):
    """Ergo authors this round's variant; returns the authoring step's record."""
    if state.get("author") is None:
        folder = f"{loop.name}_r{round_number}"
        bundle = build_author_bundle(loop, folder, round_number, summaries_dir)
        state.save("author", {"bundle": bundle, "folder": folder})
    if loop.is_hand_authored:
        state.save("author", dict(state.get("author"), run_id=HAND_AUTHORED_RUN_ID, turns=0, cost_usd=0))
    elif not loop.is_dry_run:
        ergo_until_finished(loop, round_number, state, "author", loop.author_budget_usd)
    outcome = state.get("author")
    log(loop.state_dir, f"round {round_number}: author {outcome.get('run_id', '(dry run)')}, "
                        f"{outcome.get('turns', 0)} turns, ${outcome.get('cost_usd', 0):.2f}")
    return outcome


def build_author_bundle(loop, folder, round_number, summaries_dir):
    """Bundle for the authoring job: board, starting code, master files, breaks, summaries, lever ledger, prompt."""
    bundle = fresh_bundle_dir(folder)
    workspace = os.path.join(bundle, "workspace")
    shutil.copytree(loop_path(loop.config["source_board_dir"]), os.path.join(workspace, "board"), ignore=COPY_IGNORED)
    shutil.copy(EELIB, workspace)
    shutil.copy(loop_path(loop.config["pod_notes"]), workspace)
    copy_master_files(loop, workspace)
    if loop.has_history:
        copy_history(loop, workspace, summaries_dir)
    else:
        copy_ledger(loop, workspace)
    copy_starting_code(loop, workspace)
    copy_extra_files(loop, workspace)
    write_author_reference(workspace, bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(deliverable_graders.author_grader_text())
    code, budget = round_code(loop, round_number), loop.author_budget_usd
    prompt = open(loop.author_prompt).read().format(code=code, variant=round_number, budget=budget)
    prompt += "" if loop.has_history else NO_HISTORY_NOTE
    prompt += ("\n" + open(loop.author_note).read()) if loop.author_note else ""
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt + workspace_listing(workspace))
    # the hand-in is the files Ergo starts with (the prompt says to add none); the gate needs a starter for each
    submission = ["pcb_task/" + name for name in TASK_FILES if os.path.exists(os.path.join(workspace, "pcb_task", name))]
    write_meta(bundle, f"[BREAKER LOOP {loop.name}] Ergo 1.0 authors {code} (round {round_number}, ${budget})",
               submission, "pcb_task")
    return bundle


def copy_master_files(loop, workspace):
    """The master prompt files (starter prompt, authoring rules, system prompt) at the workspace root."""
    for path in loop.config["workspace_root_files"]:
        shutil.copy(loop_path(path), workspace)


def copy_breaks(loop, workspace):
    """DOCUMENTED_FRONTIER_BREAKS.md (which holds Ergo's write-ups of earlier breaks) at the workspace root."""
    shutil.copy(loop_path(loop.config["documented_breaks"]), os.path.join(workspace, "DOCUMENTED_FRONTIER_BREAKS.md"))


def copy_history(loop, workspace, summaries_dir):
    """The history context: documented breaks, every summary so far and the lever ledger as notes/variants.md."""
    copy_breaks(loop, workspace)
    if os.path.isdir(summaries_dir):
        shutil.copytree(summaries_dir, os.path.join(workspace, "summaries"))
    copy_ledger(loop, workspace)


def copy_ledger(loop, workspace):
    """The lever ledger (levers per variant and each model's result) as notes/variants.md."""
    os.makedirs(os.path.join(workspace, "notes"))
    shutil.copy(loop.ledger_path, os.path.join(workspace, "notes", "variants.md"))


def copy_starting_code(loop, workspace):
    """pcb_task/ = the source task's code with the grader it was graded with; strategy and controls start unwritten."""
    task_dir = os.path.join(workspace, "pcb_task")
    shutil.copytree(loop_path(loop.config["source_task_code"]), task_dir, ignore=COPY_IGNORED)
    shutil.rmtree(os.path.join(task_dir, "oracle_src"), ignore_errors=True)
    shutil.copytree(loop_path(loop.config["source_grader"]), os.path.join(task_dir, "oracle_src"), ignore=COPY_IGNORED)
    open(os.path.join(task_dir, "LEARNABLE_STRATEGY.md"), "w").write(STRATEGY_STUB)
    open(os.path.join(task_dir, "control_grades.json"), "w").write("{}\n")


def copy_extra_files(loop, workspace):
    """Context files the task setting names in extra_workspace_files ({workspace path: config path}), if any."""
    for destination, source in loop.config.get("extra_workspace_files", {}).items():
        target = os.path.join(workspace, destination)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy(loop_path(source), target)


def write_author_reference(workspace, bundle):
    """A structural reference for the harness's stage-1 gate only (placeholder report, calibration record)."""
    reference = os.path.join(bundle, "reference_solution", "pcb_task")
    shutil.copytree(os.path.join(workspace, "pcb_task"), reference)
    open(os.path.join(reference, "LEARNABLE_STRATEGY.md"), "w").write(
        "## Strategy\nReference placeholder for the harness gate; the author writes the real report.\n")
    deliverable_graders.write_author_control_placeholder(reference)


def workspace_listing(workspace):
    """A short section naming the context files the loop added, appended to the author prompt."""
    descriptions = {
        "summaries/": "summaries of earlier attempts and their lever analysis (round_<n>_*.md, newest round last)",
        "notes/": "`notes/variants.md` is the lever ledger: each earlier round's levers and how each model did",
        "pcb_task/": "the code to start from (build.py, oracle_src/)",
        "board/": "the original design",
        "previous/": "the earlier task's prompts and the frontier model's submitted board with its grade",
        "packaging/": "the output of the packaging check your hand-in failed",
    }
    entries = sorted(name + ("/" if os.path.isdir(os.path.join(workspace, name)) else "")
                     for name in os.listdir(workspace))
    return ("\n\n## Files in this workspace (listed by the loop)\n"
            + "".join(f"- `{entry}`" + (f": {descriptions[entry]}" if entry in descriptions else "") + "\n"
                      for entry in entries))


# ---------- Ergo runs ----------

def ergo_until_finished(loop, round_number, state, step, budget_usd):
    """Run the step's Ergo job; a void attempt (pod lost, no files) is resumed from its checkpoint, never restarted.
    Saves run id, turns and cost in the step's record; returns the hand-in files."""
    record = state.get(step)
    if record.get("run_id") and not record.get("is_void"):
        return rollout_files(record["run_id"])
    for _ in range(MAX_ERGO_RESUMES + 1):
        resume_from = rollouts_dir(record["run_id"]) if record.get("is_void") else None
        if resume_from:
            log(loop.state_dir, f"round {round_number}: {step} attempt {record['run_id']} is void; resuming it")
        may_pass_cap = loop.may_finish_last_round and (step not in ROUND_START_STEPS or bool(resume_from))
        record.update(run_ergo(loop, record["folder"], budget_usd, record.get("cost_usd", 0), resume_from,
                               may_pass_cap))
        state.save(step, record)
        if not record["is_void"]:
            return rollout_files(record["run_id"])
    raise SystemExit(f"{step}: Ergo's attempt is still void after {MAX_ERGO_RESUMES + 1} tries; see {record['run_id']}")


def run_ergo(loop, folder, budget_usd, cost_before_usd=0.0, resume_from=None, may_pass_cap=False):
    """Ergo on tasks/_ergo_night/<folder>/bundle under the authoring settings; returns run id, turns, cost, is_void.
    may_pass_cap: the step belongs to a round already under way (--finish-last-round), so the cap does not stop it."""
    if not may_pass_cap:
        loop.check_ergo_budget(float(budget_usd) - cost_before_usd)
    bundle = os.path.relpath(os.path.join(AUTHORING_ROOT, folder, "bundle"), REPO)
    title = json.load(open(os.path.join(REPO, bundle, "meta.json")))["title"]
    log_path = os.path.join(loop.state_dir, f"{folder}.ergo.out")
    resume_flags = ["--set", f"RESUME_FROM={resume_from}"] if resume_from else []
    run_command([PYTHON, "-m", "orchestrator.main", "--recheck", bundle, "--env", loop.env_file]
                + ergo_settings(budget_usd) + resume_flags, {"DASHBOARD_TITLE": title}, log_path=log_path)
    match = RUN_ID_PATTERN.search(read_text(log_path))
    paths = glob.glob(os.path.join(rollouts_dir(match.group(1)), "ergo*.json")) if match else []
    if not paths:
        raise RuntimeError(f"Ergo produced no rollout for {folder}; see {log_path}")
    rollout = json.load(open(paths[0]))
    cost_usd = rollout.get("cost_usd") or 0                  # a resumed attempt's cost includes the earlier part
    loop.ergo_spent_usd += cost_usd - cost_before_usd
    is_void = not rollout.get("final_files") and VOID_FAILURE_MARK in str(rollout.get("failure"))
    return {"run_id": match.group(1), "turns": rollout.get("turns"), "cost_usd": cost_usd,
            "stop_reason": rollout.get("stop_reason"), "is_void": is_void}


def rollouts_dir(run_id):
    return glob.glob(os.path.join(REPO, "runs", run_id, "tasks", "*", "rollouts"))[0]


def rollout_files(run_id):
    """The hand-in files of the run's Ergo attempt."""
    path = glob.glob(os.path.join(rollouts_dir(run_id), "ergo*.json"))[0]
    return json.load(open(path)).get("final_files") or {}


def ergo_settings(budget_usd):
    """The --set flags of an authoring run: one Ergo attempt, full output, no history trim, a dollar cap."""
    settings = {"SOLVER_LADDER": f"ergo={ERGO_MODEL}@1", "SOLVER_PROVIDER": ERGO_PROVIDER, "PASS_K": 1,
                "MAX_CONCURRENCY": 1, "MAX_REPAIR_RETRIES": 0, "MAX_SOLVER_TURNS": ERGO_MAX_TURNS,
                "SOLVER_TOKEN_BUDGET": ERGO_TOKEN_BUDGET, "SOLVER_ATTEMPT_MAX_USD": budget_usd,
                "SOLVER_CMD_TIMEOUT_S": ERGO_CMD_TIMEOUT_S,
                "SOLVER_ATTEMPT_TIMEOUT_S": ERGO_ATTEMPT_TIMEOUT_S, "GRADE_TIMEOUT_S": ERGO_GRADE_TIMEOUT_S,
                "SOLVER_HISTORY_FULL_TURNS": 0, "SOLVER_STDOUT_MAX_CHARS": AUTHORING_STDOUT_CHARS,
                "SOLVER_STDERR_MAX_CHARS": AUTHORING_STDERR_CHARS, "MAX_RUN_COST_USD": float(budget_usd) + 1}
    return [flag for key, value in settings.items() for flag in ("--set", f"{key}={value}")]


# ---------- step 3: package ----------

def package(loop, round_number, state, authored):
    """Build the hand-in on a pod, grade the original routing and the starter; returns the record
    (is_ok False stops the round: the original failed, the starter passed, or a grade gave no result)."""
    if state.get("package") is None:
        code, folder = round_code(loop, round_number), authored["folder"]
        package_handin.SCRATCHPAD = loop.state_dir               # built boards and verify grades go here
        author_name = loop.author_name or (HAND_AUTHOR_NAME if loop.is_hand_authored else "Ergo")
        os.environ["TASK_AUTHOR"] = author_name
        os.environ["TASK_TITLE"] = f"[BREAKER LOOP {loop.name}] {code} (authored by {author_name}, round {round_number})"
        output = run_package_steps(loop, folder, authored["run_id"], code)
        open(os.path.join(loop.state_dir, f"{folder}_package.out"), "w").write(output)
        original = ORIGINAL_GRADE_PATTERN.search(output)
        is_original_passing = original is not None and original.group(1) == "True"
        is_ok = STARTER_FAIL_MARK in output and is_original_passing
        original_failing = original.group(2) if original else "(no grade)"
        bundle = os.path.join(AUTHORING_ROOT, folder, "task_bundle")
        state.save("package", {"is_ok": is_ok, "bundle": bundle, "title": os.environ["TASK_TITLE"],
                               "original_failing": original_failing})
        log(loop.state_dir, f"round {round_number}: package {'ok: original passes, starter fails' if is_ok else 'FAILED'}; "
                            f"original routing fails {original_failing}")
    return state.get("package")


def run_package_steps(loop, folder, run_id, code):
    """package_handin's steps (extract, build on a pod, assemble, grade the original and the starter), output
    captured."""
    authoring = os.path.join(AUTHORING_ROOT, folder)
    board_dir = os.path.join(authoring, "bundle", "workspace", "board")
    handin_dir = os.path.join(authoring, "handin")
    built_dir = os.path.join(loop.state_dir, "built", folder)
    log_path = os.path.join(loop.state_dir, f"{folder}_package.trace")
    with open(log_path, "w") as trace:
        original_stdout, sys.stdout = sys.stdout, trace
        try:
            if run_id != HAND_AUTHORED_RUN_ID:
                package_handin.extract_handin(run_id, handin_dir)
            cfg = Cfg.load(os.path.join(REPO, loop.env_file))
            eelib_path = os.path.join(authoring, "bundle", "workspace", "eelib.py")
            package_handin.build_boards(cfg, board_dir, handin_dir, eelib_path, built_dir)
            bundle = package_handin.assemble(code, folder, handin_dir, built_dir, board_dir, loop.config["board_stem"])
            package_handin.grade_through_wrapper(cfg, bundle, os.path.join(loop.state_dir, "verify", folder))
        except Exception as e:      # a failed build or grade stops the round; the trace says why
            print(f"package error: {e!r}")
        finally:
            sys.stdout = original_stdout
    return read_text(log_path)


# ---------- step 3b: repair a failed packaging ----------

def repair_packaging(loop, round_number, state, packaged):
    """When packaging failed, Ergo gets the check's output and its own hand-in to fix, then the fix is packaged;
    up to MAX_PACKAGE_REPAIRS tries. Returns the last packaging record."""
    for attempt in range(1, MAX_PACKAGE_REPAIRS + 1):
        if packaged["is_ok"] or loop.is_hand_authored:
            return packaged
        step = f"repair_{attempt}"
        previous_folder = state.get("handin_folder") or state.get("author")["folder"]
        if state.get(step) is None:
            folder = f"{loop.name}_r{round_number}_fix{attempt}"
            bundle = build_repair_bundle(loop, folder, round_number, previous_folder, attempt)
            state.save(step, {"bundle": bundle, "folder": folder})
        ergo_until_finished(loop, round_number, state, step, repair_budget_usd(loop))
        repaired = state.get(step)
        log(loop.state_dir, f"round {round_number}: {step} {repaired['run_id']}, {repaired.get('turns')} turns, "
                            f"${repaired.get('cost_usd', 0):.2f}")
        state.save(f"package_failed_{attempt}", packaged)
        state.save("package", None)
        state.save("handin_folder", repaired["folder"])
        packaged = package(loop, round_number, state, repaired)
    return packaged


def repair_budget_usd(loop):
    return loop.config.get("repair_budget_usd", DEFAULT_REPAIR_BUDGET_USD)


def build_repair_bundle(loop, folder, round_number, previous_folder, attempt):
    """Bundle for a repair job: the author's workspace with pcb_task/ = the failed hand-in, plus the check's output."""
    bundle = fresh_bundle_dir(folder)
    workspace = os.path.join(bundle, "workspace")
    shutil.copytree(loop_path(loop.config["source_board_dir"]), os.path.join(workspace, "board"), ignore=COPY_IGNORED)
    shutil.copy(EELIB, workspace)
    shutil.copy(loop_path(loop.config["pod_notes"]), workspace)
    copy_master_files(loop, workspace)
    copy_extra_files(loop, workspace)
    shutil.copytree(os.path.join(AUTHORING_ROOT, previous_folder, "handin", "pcb_task"),
                    os.path.join(workspace, "pcb_task"), ignore=COPY_IGNORED)
    # The run gate requires the untouched files to fail the author check (nop_starter); an empty control record
    # does, and the fix must re-grade the original and starter anyway.
    open(os.path.join(workspace, "pcb_task", "control_grades.json"), "w").write("{}\n")
    write_package_output(loop, workspace, previous_folder)
    write_author_reference(workspace, bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(deliverable_graders.author_grader_text())
    code, budget = round_code(loop, round_number), repair_budget_usd(loop)
    prompt = REPAIR_PROMPT.format(code=code, attempt=attempt, tries=MAX_PACKAGE_REPAIRS, budget=budget,
                                  output=PACKAGE_OUTPUT_FILE)
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt + workspace_listing(workspace))
    submission = ["pcb_task/" + name for name in TASK_FILES if os.path.exists(os.path.join(workspace, "pcb_task", name))]
    write_meta(bundle, f"[BREAKER LOOP {loop.name}] Ergo 1.0 fixes {code} packaging (try {attempt}, ${budget})",
               submission, "pcb_task")
    return bundle


def write_package_output(loop, workspace, previous_folder):
    """The failed check's output, with local home paths shortened so no user name leaves this machine."""
    output = read_text(os.path.join(loop.state_dir, f"{previous_folder}_package.out"))
    output = output.replace(REPO, "<repo>").replace(os.path.expanduser("~"), "~")
    target = os.path.join(workspace, PACKAGE_OUTPUT_FILE)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    open(target, "w").write(output)


# ---------- step 4: ladder ----------

def run_ladder(loop, round_number, state, packaged):
    """Fable, Neon, Astra in order until one passes; returns the list of attempt records."""
    attempts = state.get("ladder") or []
    for rung in loop.config["ladder"][len(attempts):]:
        attempt = run_rung(loop, round_number, rung, packaged)
        attempts.append(attempt)
        state.save("ladder", attempts)
        log(loop.state_dir, f"round {round_number}: {rung['label']} {attempt['verdict']} "
                            f"lane score {attempt['lane_score']} stop {attempt['stop_reason']} "
                            f"{attempt['failing_checks'][:FAILING_CHECKS_SHOWN]}")
        if attempt["verdict"] == VERDICT_VOID:
            raise SystemExit(f"{attempt['tag']} is void (no grade); look at {attempt['out_dir']} and re-run to resume")
        if attempt["verdict"] == VERDICT_PASS:
            break
    return attempts


def run_rung(loop, round_number, rung, packaged):
    """One solver attempt on the round's bundle; returns {label, tag, run_id, rollout, verdict, failing_checks}."""
    tag = f"{loop.name}_r{round_number}_{rung['label'].lower()}"
    out_dir = os.path.join(loop.runs_dir, tag, "out")
    env_path = write_env_file(packaged["bundle"], rung)
    title = f"{packaged['title']} - {rung['label'].title()} {rung['effort']}"
    if rung["runner"] == "claude":
        run_claude(loop, rung, tag, packaged["bundle"], env_path, title)
    elif rung["runner"] == "agy":
        run_agy(loop, rung, tag, packaged["bundle"], env_path, title)
    else:
        run_codex(loop, rung, tag, packaged["bundle"], env_path, title)
    verdict, failing = read_verdict(out_dir)
    score, lane_results = read_lane_score(out_dir)
    run_id, rollout_name = dashboard_rollout(tag)
    return {"label": rung["label"], "tag": tag, "out_dir": out_dir, "run_id": run_id, "rollout": rollout_name,
            "verdict": verdict, "failing_checks": failing, "lane_score": score, "lanes_passed": lane_results,
            "stop_reason": read_stop_reason(out_dir)}


def write_env_file(bundle, rung):
    """The solver's environment notes for this bundle and this model's budget; returns the file path."""
    meta = json.load(open(os.path.join(bundle, "meta.json")))
    files = meta["submission_files"]
    companions = (", with " + ", ".join(f"`{name}`" for name in files[1:]) + " next to it") if len(files) > 1 else ""
    text = open(ENV_TEMPLATE).read().format(
        workspace_files=", ".join(f"`{name}`" for name in files), deliverable=files[0], companions=companions,
        max_replies=rung["max_replies"], max_output_tokens=rung["max_output_tokens"],
        cost_cap_usd=rung["cost_cap_usd"], prices=PRICE_TEXT[rung["runner"]],
        timeout_min=rung["timeout_s"] // SECONDS_PER_MINUTE)
    path = os.path.join(os.path.dirname(bundle), f"env_{rung['label'].lower()}.md")
    open(path, "w").write(text)
    return path


def run_claude(loop, rung, tag, bundle, env_path, title):
    """Headless Claude Code on the Claude plan (API keys removed from the environment)."""
    env = {"OUTSIDE_HELPERS_DIR": HELPERS, "OUTSIDE_RUNS_DIR": loop.runs_dir, "DASHBOARD_TITLE": title,
           "HANDIN_COST_CAP": HANDIN_COST_CAP_USD, "HANDIN_TIMEOUT_S": HANDIN_TIMEOUT_S,
           "HANDIN_MAX_TOKENS": HANDIN_MAX_TOKENS}
    command = ["bash", os.path.join(HELPERS, "run_claude_64k.sh"), bundle, str(rung["port"] + loop.port_offset), tag,
               str(rung["cost_cap_usd"]), str(rung["max_replies"]), HANDIN_TURNS, str(rung["max_output_tokens"]),
               str(rung["timeout_s"]), env_path, rung["model"], rung["effort"]]
    run_command(command, env, SUBSCRIPTION_ONLY_UNSET, os.path.join(loop.state_dir, tag + ".out"))


def run_agy(loop, rung, tag, bundle, env_path, title):
    """Neon in Antigravity on the Google plan, with agy's memory set aside for the run."""
    aside_dir = os.path.expanduser(f"~/.gemini/agy_memory_aside_{tag}")
    run_memory_dir = os.path.expanduser(f"~/.gemini/agy_run_memory_{tag}")
    move_agy_memory(AGY_DIR, aside_dir)
    try:
        env = dict(AGY_PRICES, AGY_MAX_USD=str(rung["cost_cap_usd"]), OUTSIDE_RUNS_DIR=loop.runs_dir,
                   DASHBOARD_TITLE=title)
        command = ["bash", os.path.join(HELPERS, "run_agy_bundle.sh"), bundle, str(rung["port"] + loop.port_offset), tag,
                   str(rung["max_replies"]), str(rung["max_output_tokens"]), str(rung["timeout_s"]), env_path,
                   rung["model"]]
        run_command(command, env, (), os.path.join(loop.state_dir, tag + ".out"))
    finally:
        move_agy_memory(AGY_DIR, run_memory_dir)
        move_agy_memory(aside_dir, AGY_DIR)


def move_agy_memory(source_dir, target_dir):
    """Move agy's memory files from source_dir to target_dir (those that exist)."""
    os.makedirs(target_dir, exist_ok=True)
    for name in AGY_MEMORY_ITEMS:
        if os.path.exists(os.path.join(source_dir, name)):
            shutil.move(os.path.join(source_dir, name), os.path.join(target_dir, name))


def run_codex(loop, rung, tag, bundle, env_path, title):
    """Astra through the Codex CLI on the ChatGPT plan, then imported into the dashboard."""
    env = {"OUTSIDE_HELPERS_DIR": HELPERS, "OUTSIDE_RUNS_DIR": loop.runs_dir}
    command = ["bash", "scripts/outside_run_codex.sh", bundle, str(rung["port"] + loop.port_offset), tag,
               str(rung["cost_cap_usd"]),
               str(rung["max_replies"]), str(rung["max_output_tokens"]), str(rung["timeout_s"]), env_path,
               rung["model"], rung["effort"]]
    run_command(command, env, (), os.path.join(loop.state_dir, tag + ".out"))
    run_id = time.strftime("%Y%m%d-%H%M%S") + f"-outside-{tag}"
    run_command([PYTHON, "scripts/outside_run_to_dashboard.py", os.path.join(loop.runs_dir, tag, "out"),
                 "--title", title, "--run-id", run_id])


def read_lane_score(out_dir):
    """(share of lanes passing, {lane: passed}) from grade.json; (None, {}) for single-lane or ungraded tasks."""
    grade_path = os.path.join(out_dir, "grade.json")
    if not os.path.exists(grade_path):
        return None, {}
    score, lane_results = lane_score(json.load(open(grade_path)).get("attempt", {}))
    return score, {str(lane): passed for lane, passed in lane_results.items()}


def read_stop_reason(out_dir):
    """Why the solver stopped (budget, reply cap, finished...) as its runner recorded it, or None."""
    summary_path = os.path.join(out_dir, ATTEMPT_SUMMARY_FILE)
    return json.load(open(summary_path)).get("stop_main") if os.path.exists(summary_path) else None


def read_verdict(out_dir):
    """(PASS / FAIL / VOID, failing check names) from the attempt's grade.json."""
    grade_path = os.path.join(out_dir, "grade.json")
    grade = (json.load(open(grade_path)) if os.path.exists(grade_path) else {}).get("attempt", {})
    errors = " ".join(str(error) for error in grade.get("errors", []))
    if not grade.get("checks") or INFRASTRUCTURE_MARK in errors:
        return VERDICT_VOID, []
    failing = [check["name"] for check in grade["checks"] if not check.get("passed")]
    return (VERDICT_PASS if grade.get("passed") else VERDICT_FAIL), failing


def dashboard_rollout(tag):
    """(run id, rollout name) of the attempt as imported into runs/, for the next round's summary."""
    run_dirs = sorted(glob.glob(os.path.join(REPO, "runs", f"*-outside-{tag}")))
    if not run_dirs:
        return None, None
    rollouts = sorted(glob.glob(os.path.join(run_dirs[-1], "tasks", "*", "rollouts", "*.json")))
    return os.path.basename(run_dirs[-1]), (os.path.basename(rollouts[0])[:-len(".json")] if rollouts else None)


# ---------- step 5: review ----------

def review(loop, round_number, state, packaged, attempts):
    """Ergo summarizes this round's graded ladder attempts and, when the frontier broke, writes up each break."""
    if state.get("review") is None:
        graded = [attempt for attempt in attempts if attempt["verdict"] != VERDICT_VOID and attempt["run_id"]]
        folder = f"{loop.name}_r{round_number}_review"
        prompt_path = os.path.join(packaged["bundle"], "task_prompt.md")
        bundle = build_summary_bundle(loop, folder, round_code(loop, round_number), graded, prompt_path,
                                      has_broken_frontier(attempts))
        state.save("review", {"bundle": bundle, "folder": folder, "attempts": len(graded)})
    outcome = state.get("review")
    if not outcome.get("is_filed"):
        final_files = ergo_until_finished(loop, round_number, state, "review", loop.config["summary_budget_usd"])
        file_summaries(final_files, os.path.join(loop.state_dir, "summaries"), f"round_{round_number}_results")
        outcome = state.get("review")
        outcome["is_filed"] = True
        state.save("review", outcome)
    log(loop.state_dir, f"round {round_number}: review {outcome.get('run_id')}, ${outcome.get('cost_usd', 0):.2f}")


def has_broken_frontier(attempts):
    """True when every frontier model on this ladder (Fable, and Neon when it is a rung) failed with a grade."""
    results = {attempt["label"]: attempt for attempt in attempts}
    frontier = [label for label in FRONTIER_LABELS if label in results] or FRONTIER_LABELS
    return all(results.get(label, {}).get("verdict") == VERDICT_FAIL for label in frontier)


# ---------- step 6: record ----------

def record(loop, round_number, state, authored, attempts):
    """A ledger row for the round, the author's strategy report under it, and found breaks when the frontier failed."""
    if state.get("recorded"):
        return
    code = round_code(loop, round_number)
    handin_folder = state.get("handin_folder") or authored["folder"]      # a repaired hand-in replaces the first
    strategy = read_text(os.path.join(AUTHORING_ROOT, handin_folder, "handin", "pcb_task", "LEARNABLE_STRATEGY.md"))
    results = {attempt["label"]: attempt for attempt in attempts}
    is_broken = has_broken_frontier(attempts)
    append_ledger_row(loop, round_number, code, authored, levers_of(strategy), results, is_broken)
    if loop.has_history:
        append_report(loop, round_number, code, strategy)
    if is_broken and loop.has_history:
        append_breaks(loop, round_number, code, results)
        add_writeup_to_master(loop, round_number)
    state.save("recorded", True)
    log(loop.state_dir, f"round {round_number}: recorded; frontier {'BROKEN' if is_broken else 'not broken'}")


def levers_of(strategy):
    """The '## Levers' section of a strategy report, flattened to one line for the ledger."""
    start = strategy.find(LEVERS_HEADING)
    if start < 0:
        return "(no levers section)"
    section = strategy[start + len(LEVERS_HEADING):]
    section = section.split("\n## ", 1)[0]
    return " ".join(section.split()).replace("|", "/")


def append_ledger_row(loop, round_number, code, authored, levers, results, has_broken_frontier):
    """One table row: round, task, Ergo cost, levers, each ladder model's verdict and failing checks."""
    cells = []
    for rung in loop.config["ladder"]:
        attempt = results.get(rung["label"])
        cells.append(NOT_RUN if attempt is None else
                     attempt["verdict"] + (f": {', '.join(attempt['failing_checks'][:FAILING_CHECKS_SHOWN])}"
                                           if attempt["failing_checks"] else ""))
    broken = NOT_RUN if not loop.config["ladder"] else ("yes" if has_broken_frontier else "no")
    row = (f"| {round_number} | {code} (Ergo ${authored.get('cost_usd', 0):.2f}, {authored.get('turns')} turns) | "
           f"{levers} | " + " | ".join(cells or [NOT_RUN]) + f" | {broken} |")
    text = open(loop.ledger_path).read()
    table_end = text.index("\n\n## Round reports")
    open(loop.ledger_path, "w").write(text[:table_end] + "\n" + row + text[table_end:])


def append_report(loop, round_number, code, strategy):
    with open(loop.ledger_path, "a") as ledger:
        ledger.write(f"\n### Round {round_number}: {code}\n{strategy.strip() or '(no strategy report)'}\n")


def append_breaks(loop, round_number, code, results):
    """One row per failing frontier model, in DOCUMENTED_FRONTIER_BREAKS.md's column order."""
    astra = results.get("ASTRA", {}).get("verdict", "not run")
    with open(loop.breaks_path, "a") as breaks:
        for label in FRONTIER_LABELS:
            attempt = results[label]
            for check in failing_check_rows(attempt["out_dir"]):
                breaks.write(f"| loop r{round_number} | {code}, {label.title()} high | {check['name']} | "
                             f"{check.get('value')} | {check_limit(check)} | Astra {astra}; run {attempt['run_id']}; "
                             "unreviewed |\n")


def add_writeup_to_master(loop, round_number):
    """Append Ergo's break write-up rows to the master DOCUMENTED_FRONTIER_BREAKS.md, numbered '<loop> r<n>'."""
    writeup = read_text(os.path.join(loop.state_dir, "summaries", f"round_{round_number}_results_BREAKS.md"))
    rows = [row for row in writeup.splitlines() if row.strip().startswith("|")
            and "---" not in row and "What failed" not in row]
    if not rows:
        log(loop.state_dir, f"round {round_number}: Ergo wrote no break rows; master breaks file unchanged")
        return
    master_path = loop_path(loop.config["documented_breaks"])
    master = read_text(master_path).rstrip("\n")
    if BREAKS_MASTER_HEADING not in master:
        master += "\n\n" + BREAKS_MASTER_HEADING + "\n\n" + deliverable_graders.BREAKS_HEADER.rstrip("\n")
    numbered = ["| " + f"{loop.name} r{round_number}" + " |" + row.strip().split("|", 2)[2] for row in rows]
    open(master_path, "w").write(master + "\n" + "\n".join(numbered) + "\n")


def failing_check_rows(out_dir):
    grade = json.load(open(os.path.join(out_dir, "grade.json"))).get("attempt", {})
    return [check for check in grade.get("checks", []) if not check.get("passed")]


def check_limit(check):
    return " ".join(f"{key} {check[key]}" for key in ("lo", "hi") if check.get(key) is not None) or "-"


# ---------- the loop ----------

class Loop:
    """One named loop: its config, state folder, ledger, found breaks and Ergo spend."""

    def __init__(self, arguments):
        self.config = json.load(open(arguments.task))
        if arguments.code_prefix:
            self.config["code_prefix"] = arguments.code_prefix
        self.config.setdefault("history_name", self.config["code_prefix"].rsplit("-", 1)[0] + " base task")
        self.name = arguments.name or os.path.splitext(os.path.basename(arguments.task))[0] + "_brk"
        self.author_prompt = os.path.abspath(arguments.author_prompt or loop_path(self.config["author_prompt"]))
        self.is_dry_run = arguments.dry_run
        self.env_file = arguments.env
        self.has_history = arguments.with_history
        self.is_hand_authored = arguments.hand_authored
        self.author_name = arguments.author_name
        self.port_offset = arguments.port_offset
        self.author_note = arguments.author_note and os.path.abspath(arguments.author_note)
        self.author_budget_usd = arguments.author_budget_usd or self.config["author_budget_usd"]
        self.ergo_budget_usd = arguments.ergo_budget_usd
        self.may_finish_last_round = arguments.finish_last_round
        self.state_dir = os.path.join(LOOP_DIR, "rounds", self.name)
        self.ergo_spent_usd = self.spend_recorded_so_far()
        self.runs_dir = os.path.join(self.state_dir, "runs")
        self.ledger_path = os.path.join(self.state_dir, "LEVER_LEDGER.md")
        self.breaks_path = os.path.join(self.state_dir, "BREAKS_FOUND.md")
        os.makedirs(self.runs_dir, exist_ok=True)
        self.start_ledger()

    def start_ledger(self):
        if os.path.exists(self.ledger_path):
            return
        ladder = " | ".join(rung["label"].title() for rung in self.config["ladder"]) or NO_LADDER_COLUMN
        header = (f"# Lever ledger: {self.name}\n\nOne row per round. A round broke the frontier when Fable and Neon "
                  "both failed; Astra then says whether the task can be done.\n\n"
                  f"| round | task | levers | {ladder} | frontier broken |\n"
                  "|---|---|---|" + "---|" * max(len(self.config["ladder"]), 1) + "---|\n\n## Round reports\n")
        open(self.ledger_path, "w").write(header)

    def spend_recorded_so_far(self):
        """Ergo dollars recorded by earlier sessions of this loop (summary and author steps of every round)."""
        spent = 0.0
        for path in glob.glob(os.path.join(self.state_dir, "round_*", "state.json")):
            steps = json.load(open(path))
            spent += sum((record or {}).get("cost_usd", 0) for step, record in steps.items()
                         if step in ("summary", "author", "review") or step.startswith("repair_"))
        return spent

    def check_ergo_budget(self, step_budget_usd):
        """Stop the loop before a step that could pass the Ergo cap; with --finish-last-round, only once the cap
        is already reached (a round may start with any money left and is then finished)."""
        if self.may_finish_last_round:
            if self.ergo_spent_usd >= self.ergo_budget_usd:
                raise SystemExit(f"Ergo budget: ${self.ergo_spent_usd:.2f} spent, cap ${self.ergo_budget_usd} reached")
            return
        if self.ergo_spent_usd + float(step_budget_usd) > self.ergo_budget_usd:
            raise SystemExit(f"Ergo budget: ${self.ergo_spent_usd:.2f} spent, a ${step_budget_usd} step would pass "
                             f"${self.ergo_budget_usd}")


def round_code(loop, round_number):
    return f"{loop.config['code_prefix']}-{round_number}"


def fresh_bundle_dir(folder):
    bundle = os.path.join(AUTHORING_ROOT, folder, "bundle")
    shutil.rmtree(bundle, ignore_errors=True)
    os.makedirs(os.path.join(bundle, "workspace"))
    return bundle


def write_meta(bundle, title, submission_files, sanity_folder):
    meta = {"title": title, "domain": "pcb_si", "lever_ids": [], "fairness": "authoring_run",
            "submission_files": submission_files, "sanity_cmd": f"test -d {sanity_folder}",
            "summary": title + ". Graded only on whether the deliverables exist and have the right shape."}
    json.dump(meta, open(os.path.join(bundle, "meta.json"), "w"), indent=1)


def run_round(loop, round_number):
    """Summarize, author, package, ladder, review, record; returns False when the round could not produce a task."""
    round_dir = os.path.join(loop.state_dir, f"round_{round_number}")
    os.makedirs(round_dir, exist_ok=True)
    state = RoundState(round_dir)
    summaries_dir = summarize(loop, round_number, state)
    authored = author(loop, round_number, state, summaries_dir)
    if loop.is_dry_run:
        return True
    packaged = package(loop, round_number, state, authored)
    packaged = repair_packaging(loop, round_number, state, packaged)
    if not packaged["is_ok"]:
        return False
    attempts = run_ladder(loop, round_number, state, packaged)
    if loop.has_history:
        review(loop, round_number, state, packaged, attempts)
    record(loop, round_number, state, authored, attempts)
    return True


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", required=True, help="the task's loop settings (breaker_loop/tasks/*.json)")
    parser.add_argument("--rounds", type=int, default=1, help="how many rounds to run (finished rounds are skipped)")
    parser.add_argument("--author-prompt", help="author prompt to use instead of the task setting's author_prompt")
    parser.add_argument("--name", help="loop name: its state folder under breaker_loop/rounds/ (default <task>_brk)")
    parser.add_argument("--ergo-budget-usd", type=float, default=12.0, help="stop before Ergo spend passes this")
    parser.add_argument("--finish-last-round", action="store_true",
                        help="start a round while any Ergo budget is left and finish it (author, resumes, repairs) "
                             "even past the cap")
    parser.add_argument("--dry-run", action="store_true", help="build the round-1 bundles only; no model calls")
    parser.add_argument("--env", default=DEFAULT_ENV, help="cluster and harness settings file (repository-relative)")
    parser.add_argument("--with-history", action="store_true",
                        help="give the author summaries, documented breaks and the ledger; run the review and write-ups")
    parser.add_argument("--hand-authored", action="store_true",
                        help="the hand-in is already in tasks/_ergo_night/<loop>_r<n>/handin (no Ergo author run)")
    parser.add_argument("--author-name", help="author shown in the task title, e.g. for a hand-in Ergo wrote in "
                                              "another harness (default: Ergo, or Claude with --hand-authored)")
    parser.add_argument("--author-budget-usd", type=float, help="Ergo authoring budget (default: the task setting)")
    parser.add_argument("--code-prefix", help="task code prefix instead of the task setting's code_prefix")
    parser.add_argument("--port-offset", type=int, default=0, help="added to every rung's bridge port (parallel loops)")
    parser.add_argument("--author-note", help="a file of extra instructions appended to Ergo's authoring prompt")
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    loop = Loop(arguments)
    log(loop.state_dir, f"loop {loop.name}: {arguments.rounds} round(s), author prompt {loop.author_prompt}"
                        + (" (dry run)" if loop.is_dry_run else ""))
    for round_number in range(1, arguments.rounds + 1):
        if not run_round(loop, round_number):
            log(loop.state_dir, f"round {round_number}: no task (packaging failed); loop stopped")
            break
        if loop.is_dry_run:
            break
    log(loop.state_dir, f"loop {loop.name}: done; Ergo spent ${loop.ergo_spent_usd:.2f} in all")


if __name__ == "__main__":
    main()
