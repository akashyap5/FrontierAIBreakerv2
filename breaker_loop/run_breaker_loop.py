"""Frontier-breaker loop: rounds in which Ergo authors a harder variant of a PCB routing task and a solver ladder
tries it.

Each round, in a fixed order:
  1. Summarize: Ergo summarizes the previous attempts (round 1: the task's history from the config; later rounds:
     the previous round's ladder attempts) with the summarization prompt.
  2. Author: Ergo gets the author prompt, the master rules, the documented breaks, every summary so far and the lever
     ledger, and hands in a new task variant (levers in its strategy report).
  3. Package: the hand-in is built on a pod; gold must pass and the starter must fail, or the round stops.
  4. Ladder: Fable high, then Neon high, then Astra high; the ladder stops at the first pass.
  5. Record: one row per round in the lever ledger; when Fable and Neon both fail, their failing checks are added to
     the found-breaks file (unreviewed: the grader has not been audited).

Every step writes its result to rounds/<loop>/round_<n>/state.json and is skipped when re-run, so an interrupted loop
resumes where it stopped. A void solver attempt (no grade) stops the loop for a person to look at.

    .venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/jetson.json --rounds 2
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --author-prompt PATH   # any author prompt
    .venv/bin/python breaker_loop/run_breaker_loop.py --task ... --dry-run              # bundles only, no models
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
import package_handin  # noqa: E402  (build on a pod, assemble the solver bundle, grade gold and starter)
from orchestrator.config import Cfg  # noqa: E402

PYTHON = os.path.join(REPO, ".venv", "bin", "python")
LOCAL_ENV = "configs/local.env"
EELIB = os.path.join(REPO, "docker", "eelib.py")
AUTHORING_ROOT = os.path.join(REPO, "tasks", "_ergo_night")
ENV_TEMPLATE = os.path.join(HELPERS, "ENV_TEMPLATE.md")

ERGO_MODEL = "amazon/ergo-1.0"
ERGO_PROVIDER = "amazon-bedrock"
ERGO_MAX_TURNS = 400
ERGO_TOKEN_BUDGET = 4000000
ERGO_ATTEMPT_TIMEOUT_S = 5400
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
GATE_PASS_MARKS = ("gold: passed=True", "starter: passed=False")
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
    if state.get("summary") is None:
        attempts, prompt_path = attempts_to_summarize(loop, round_number)
        folder = f"{loop.name}_r{round_number}_summary"
        bundle = build_summary_bundle(loop, folder, round_number, attempts, prompt_path)
        state.save("summary", {"bundle": bundle, "folder": folder, "attempts": len(attempts)})
    outcome = state.get("summary")
    if not loop.is_dry_run and not outcome.get("is_filed"):
        final_files = ergo_until_finished(loop, round_number, state, "summary", loop.config["summary_budget_usd"])
        file_summaries(final_files, summaries_dir, round_number)
        outcome["is_filed"] = True
        state.save("summary", outcome)
    log(loop.state_dir, f"round {round_number}: summary {outcome.get('run_id', '(dry run)')}, "
                        f"{outcome['attempts']} attempts, ${outcome.get('cost_usd', 0):.2f}")
    return summaries_dir


def attempts_to_summarize(loop, round_number):
    """Round 1: the config's history attempts. Later rounds: the previous round's graded ladder attempts."""
    if round_number == 1:
        return loop.config["history_attempts"], loop_path(loop.config["history_prompt"])
    previous = RoundState(os.path.join(loop.state_dir, f"round_{round_number - 1}"))
    graded = [attempt for attempt in (previous.get("ladder") or []) if attempt["verdict"] != VERDICT_VOID]
    previous_bundle = (previous.get("package") or {}).get("bundle", "")
    return graded, os.path.join(previous_bundle, "task_prompt.md")


def build_summary_bundle(loop, folder, round_number, attempts, prompt_path):
    """Bundle for the summary job: attempt files with their review notes, the prompt the models saw, the rules."""
    bundle = fresh_bundle_dir(folder)
    workspace = os.path.join(bundle, "workspace")
    for subfolder in ("kimi_runs", "summaries"):
        os.makedirs(os.path.join(workspace, subfolder))
    for name in make_summary_bundle.SUMMARY_FILES:          # the gate needs a starter for every deliverable
        open(os.path.join(workspace, name), "w").write(STRATEGY_STUB)
    copy_rules_and_breaks(loop, workspace)
    labels = [write_attempt_file(workspace, attempt, prompt_path) for attempt in attempts]
    make_summary_bundle.write_reference(bundle, labels)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(make_summary_bundle.GRADER.format(
        labels=labels, summary_max=make_summary_bundle.SUMMARY_MAX_CHARS,
        analysis_max=make_summary_bundle.ANALYSIS_MAX_CHARS))
    code = round_code(loop, round_number - 1) if round_number > 1 else loop.config["history_name"]
    prompt = open(loop_path(loop.config["summary_prompt"])).read().format(
        code=code, board=loop.config["board_label"], labels=", ".join(labels), budget=loop.config["summary_budget_usd"])
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt)
    write_meta(bundle, f"[BREAKER LOOP {loop.name}] Ergo 1.0 summarizes {code} (round {round_number}, "
                       f"${loop.config['summary_budget_usd']})", make_summary_bundle.SUMMARY_FILES, "summaries")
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


def file_summaries(final_files, summaries_dir, round_number):
    """Keep the summary job's two files as round_<n>_RUN_SUMMARIES.md and round_<n>_LEVER_ANALYSIS.md."""
    os.makedirs(summaries_dir, exist_ok=True)
    for name in ("RUN_SUMMARIES", "LEVER_ANALYSIS"):
        text = final_files.get(f"summaries/{name}.md", "")
        if text.strip():
            open(os.path.join(summaries_dir, f"round_{round_number}_{name}.md"), "w").write(text)


# ---------- step 2: author ----------

def author(loop, round_number, state, summaries_dir):
    """Ergo authors this round's variant; returns the authoring step's record."""
    if state.get("author") is None:
        folder = f"{loop.name}_r{round_number}"
        bundle = build_author_bundle(loop, folder, round_number, summaries_dir)
        state.save("author", {"bundle": bundle, "folder": folder})
    if not loop.is_dry_run:
        ergo_until_finished(loop, round_number, state, "author", loop.config["author_budget_usd"])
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
    copy_rules_and_breaks(loop, workspace)
    if os.path.isdir(summaries_dir):
        shutil.copytree(summaries_dir, os.path.join(workspace, "summaries"))
    os.makedirs(os.path.join(workspace, "notes"))
    shutil.copy(loop.ledger_path, os.path.join(workspace, "notes", "variants.md"))
    copy_starting_code(loop, workspace)
    write_author_reference(workspace, bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(make_learn_bundle.GRADER)
    code, budget = round_code(loop, round_number), loop.config["author_budget_usd"]
    prompt = open(loop.author_prompt).read().format(code=code, variant=round_number, budget=budget)
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt + workspace_listing(workspace))
    # the hand-in is the files Ergo starts with (the prompt says to add none); the gate needs a starter for each
    submission = ["pcb_task/" + name for name in TASK_FILES if os.path.exists(os.path.join(workspace, "pcb_task", name))]
    write_meta(bundle, f"[BREAKER LOOP {loop.name}] Ergo 1.0 authors {code} (round {round_number}, ${budget})",
               submission, "pcb_task")
    return bundle


def copy_rules_and_breaks(loop, workspace):
    """Master files at the workspace root, and DOCUMENTED_FRONTIER_BREAKS.md with the loop's own finds appended."""
    for path in loop.config["workspace_root_files"]:
        shutil.copy(loop_path(path), workspace)
    breaks = read_text(loop_path(loop.config["documented_breaks"])).rstrip("\n")
    found = read_text(loop.breaks_path).strip()
    if found:
        breaks += "\n\n## Found by the breaker loop (unreviewed: the grader was not audited)\n\n" + found
    open(os.path.join(workspace, "DOCUMENTED_FRONTIER_BREAKS.md"), "w").write(breaks + "\n")


def copy_starting_code(loop, workspace):
    """pcb_task/ = the source task's code with the grader it was graded with; strategy and controls start unwritten."""
    task_dir = os.path.join(workspace, "pcb_task")
    shutil.copytree(loop_path(loop.config["source_task_code"]), task_dir, ignore=COPY_IGNORED)
    shutil.rmtree(os.path.join(task_dir, "oracle_src"), ignore_errors=True)
    shutil.copytree(loop_path(loop.config["source_grader"]), os.path.join(task_dir, "oracle_src"), ignore=COPY_IGNORED)
    open(os.path.join(task_dir, "LEARNABLE_STRATEGY.md"), "w").write(STRATEGY_STUB)
    open(os.path.join(task_dir, "control_grades.json"), "w").write("{}\n")


def write_author_reference(workspace, bundle):
    """A structural reference for the harness's stage-1 gate only (placeholder report, gold pass / starter fail)."""
    reference = os.path.join(bundle, "reference_solution", "pcb_task")
    shutil.copytree(os.path.join(workspace, "pcb_task"), reference)
    open(os.path.join(reference, "LEARNABLE_STRATEGY.md"), "w").write(
        "## Strategy\nReference placeholder for the harness gate; the author writes the real report.\n")
    json.dump({"gold": {"passed": True}, "starter": {"passed": False}},
              open(os.path.join(reference, "control_grades.json"), "w"))


def workspace_listing(workspace):
    """A short section naming the context files the loop added, appended to the author prompt."""
    descriptions = {
        "summaries/": "summaries of earlier attempts and their lever analysis (round_<n>_*.md, newest round last)",
        "notes/": "`notes/variants.md` is the lever ledger: each earlier round's levers and how each model did",
        "pcb_task/": "the code to start from (build.py, oracle_src/)",
        "board/": "the original design",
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
        record.update(run_ergo(loop, record["folder"], budget_usd, record.get("cost_usd", 0), resume_from))
        state.save(step, record)
        if not record["is_void"]:
            return rollout_files(record["run_id"])
    raise SystemExit(f"{step}: Ergo's attempt is still void after {MAX_ERGO_RESUMES} resumes; see {record['run_id']}")


def run_ergo(loop, folder, budget_usd, cost_before_usd=0.0, resume_from=None):
    """Ergo on tasks/_ergo_night/<folder>/bundle under the authoring settings; returns run id, turns, cost, is_void."""
    loop.check_ergo_budget(float(budget_usd) - cost_before_usd)
    bundle = os.path.relpath(os.path.join(AUTHORING_ROOT, folder, "bundle"), REPO)
    title = json.load(open(os.path.join(REPO, bundle, "meta.json")))["title"]
    log_path = os.path.join(loop.state_dir, f"{folder}.ergo.out")
    resume_flags = ["--set", f"RESUME_FROM={resume_from}"] if resume_from else []
    run_command([PYTHON, "-m", "orchestrator.main", "--recheck", bundle, "--env", LOCAL_ENV]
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
                "SOLVER_ATTEMPT_TIMEOUT_S": ERGO_ATTEMPT_TIMEOUT_S, "GRADE_TIMEOUT_S": ERGO_GRADE_TIMEOUT_S,
                "SOLVER_HISTORY_FULL_TURNS": 0, "SOLVER_STDOUT_MAX_CHARS": AUTHORING_STDOUT_CHARS,
                "SOLVER_STDERR_MAX_CHARS": AUTHORING_STDERR_CHARS, "MAX_RUN_COST_USD": float(budget_usd) + 1}
    return [flag for key, value in settings.items() for flag in ("--set", f"{key}={value}")]


# ---------- step 3: package ----------

def package(loop, round_number, state, authored):
    """Build the hand-in on a pod and grade gold and the starter; returns the record (is_ok False stops the round)."""
    if state.get("package") is None:
        code, folder = round_code(loop, round_number), authored["folder"]
        package_handin.SCRATCHPAD = loop.state_dir               # built boards and verify grades go here
        os.environ["TASK_TITLE"] = f"[BREAKER LOOP {loop.name}] {code} (authored by Ergo, round {round_number})"
        output = run_package_steps(loop, folder, authored["run_id"], code)
        open(os.path.join(loop.state_dir, f"{folder}_package.out"), "w").write(output)
        is_ok = all(mark in output for mark in GATE_PASS_MARKS)
        bundle = os.path.join(AUTHORING_ROOT, folder, "task_bundle")
        state.save("package", {"is_ok": is_ok, "bundle": bundle, "title": os.environ["TASK_TITLE"]})
        log(loop.state_dir, f"round {round_number}: package {'ok: gold passes, starter fails' if is_ok else 'FAILED'}")
    return state.get("package")


def run_package_steps(loop, folder, run_id, code):
    """package_handin's steps (extract, build on a pod, assemble, grade gold and starter), with output captured."""
    authoring = os.path.join(AUTHORING_ROOT, folder)
    board_dir = os.path.join(authoring, "bundle", "workspace", "board")
    handin_dir = os.path.join(authoring, "handin")
    built_dir = os.path.join(loop.state_dir, "built", folder)
    log_path = os.path.join(loop.state_dir, f"{folder}_package.trace")
    with open(log_path, "w") as trace:
        original_stdout, sys.stdout = sys.stdout, trace
        try:
            package_handin.extract_handin(run_id, handin_dir)
            cfg = Cfg.load(os.path.join(REPO, LOCAL_ENV))
            eelib_path = os.path.join(authoring, "bundle", "workspace", "eelib.py")
            package_handin.build_boards(cfg, board_dir, handin_dir, eelib_path, built_dir)
            bundle = package_handin.assemble(code, folder, handin_dir, built_dir, board_dir, loop.config["board_stem"])
            package_handin.grade_through_wrapper(cfg, bundle, os.path.join(loop.state_dir, "verify", folder))
        except Exception as e:      # a failed build or grade stops the round; the trace says why
            print(f"package error: {e!r}")
        finally:
            sys.stdout = original_stdout
    return read_text(log_path)


# ---------- step 4: ladder ----------

def run_ladder(loop, round_number, state, packaged):
    """Fable, Neon, Astra in order until one passes; returns the list of attempt records."""
    attempts = state.get("ladder") or []
    for rung in loop.config["ladder"][len(attempts):]:
        attempt = run_rung(loop, round_number, rung, packaged)
        attempts.append(attempt)
        state.save("ladder", attempts)
        log(loop.state_dir, f"round {round_number}: {rung['label']} {attempt['verdict']} "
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
    run_id, rollout_name = dashboard_rollout(tag)
    return {"label": rung["label"], "tag": tag, "out_dir": out_dir, "run_id": run_id, "rollout": rollout_name,
            "verdict": verdict, "failing_checks": failing}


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
    command = ["bash", os.path.join(HELPERS, "run_claude_64k.sh"), bundle, str(rung["port"]), tag,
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
        command = ["bash", os.path.join(HELPERS, "run_agy_bundle.sh"), bundle, str(rung["port"]), tag,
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
    command = ["bash", "scripts/outside_run_codex.sh", bundle, str(rung["port"]), tag, str(rung["cost_cap_usd"]),
               str(rung["max_replies"]), str(rung["max_output_tokens"]), str(rung["timeout_s"]), env_path,
               rung["model"], rung["effort"]]
    run_command(command, env, (), os.path.join(loop.state_dir, tag + ".out"))
    run_id = time.strftime("%Y%m%d-%H%M%S") + f"-outside-{tag}"
    run_command([PYTHON, "scripts/outside_run_to_dashboard.py", os.path.join(loop.runs_dir, tag, "out"),
                 "--title", title, "--run-id", run_id])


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


# ---------- step 5: record ----------

def record(loop, round_number, state, authored, attempts):
    """A ledger row for the round, the author's strategy report under it, and found breaks when the frontier failed."""
    if state.get("recorded"):
        return
    code = round_code(loop, round_number)
    strategy = read_text(os.path.join(AUTHORING_ROOT, authored["folder"], "handin", "pcb_task", "LEARNABLE_STRATEGY.md"))
    results = {attempt["label"]: attempt for attempt in attempts}
    has_broken_frontier = all(results.get(label, {}).get("verdict") == VERDICT_FAIL for label in FRONTIER_LABELS)
    append_ledger_row(loop, round_number, code, authored, levers_of(strategy), results, has_broken_frontier)
    append_report(loop, round_number, code, strategy)
    if has_broken_frontier:
        append_breaks(loop, round_number, code, results)
    state.save("recorded", True)
    log(loop.state_dir, f"round {round_number}: recorded; frontier {'BROKEN' if has_broken_frontier else 'not broken'}")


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
        cells.append("not run" if attempt is None else
                     attempt["verdict"] + (f": {', '.join(attempt['failing_checks'][:FAILING_CHECKS_SHOWN])}"
                                           if attempt["failing_checks"] else ""))
    row = (f"| {round_number} | {code} (Ergo ${authored.get('cost_usd', 0):.2f}, {authored.get('turns')} turns) | "
           f"{levers} | " + " | ".join(cells) + f" | {'yes' if has_broken_frontier else 'no'} |")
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
        self.config.setdefault("history_name", self.config["code_prefix"].rsplit("-", 1)[0] + " base task")
        self.name = arguments.name or os.path.splitext(os.path.basename(arguments.task))[0] + "_brk"
        self.author_prompt = os.path.abspath(arguments.author_prompt or loop_path(self.config["author_prompt"]))
        self.is_dry_run = arguments.dry_run
        self.ergo_budget_usd = arguments.ergo_budget_usd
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
        ladder = " | ".join(rung["label"].title() for rung in self.config["ladder"])
        header = (f"# Lever ledger: {self.name}\n\nOne row per round. A round broke the frontier when Fable and Neon "
                  "both failed; Astra then says whether the task can be done.\n\n"
                  f"| round | task | levers | {ladder} | frontier broken |\n"
                  "|---|---|---|" + "---|" * len(self.config["ladder"]) + "---|\n\n## Round reports\n")
        open(self.ledger_path, "w").write(header)

    def spend_recorded_so_far(self):
        """Ergo dollars recorded by earlier sessions of this loop (summary and author steps of every round)."""
        spent = 0.0
        for path in glob.glob(os.path.join(self.state_dir, "round_*", "state.json")):
            steps = json.load(open(path))
            spent += sum((steps.get(step) or {}).get("cost_usd", 0) for step in ("summary", "author"))
        return spent

    def check_ergo_budget(self, step_budget_usd):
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
    """Summarize, author, package, ladder, record; returns False when the round could not produce a task."""
    round_dir = os.path.join(loop.state_dir, f"round_{round_number}")
    os.makedirs(round_dir, exist_ok=True)
    state = RoundState(round_dir)
    summaries_dir = summarize(loop, round_number, state)
    authored = author(loop, round_number, state, summaries_dir)
    if loop.is_dry_run:
        return True
    packaged = package(loop, round_number, state, authored)
    if not packaged["is_ok"]:
        return False
    attempts = run_ladder(loop, round_number, state, packaged)
    record(loop, round_number, state, authored, attempts)
    return True


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", required=True, help="the task's loop settings (breaker_loop/tasks/*.json)")
    parser.add_argument("--rounds", type=int, default=1, help="how many rounds to run (finished rounds are skipped)")
    parser.add_argument("--author-prompt", help="author prompt to use instead of the task setting's author_prompt")
    parser.add_argument("--name", help="loop name: its state folder under breaker_loop/rounds/ (default <task>_brk)")
    parser.add_argument("--ergo-budget-usd", type=float, default=12.0, help="stop before Ergo spend passes this")
    parser.add_argument("--dry-run", action="store_true", help="build the round-1 bundles only; no model calls")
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
