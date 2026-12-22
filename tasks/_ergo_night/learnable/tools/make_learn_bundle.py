"""Build Ergo's authoring bundle for one learnability round: the current task, Kimi's attempts on it (reasoning,
commands, output, grade), the strategies file and the round prompt.

    python3 make_learn_bundle.py SOURCE_FOLDER CODE ROUND KIMI_RUN_ID [BUDGET_USD]

SOURCE_FOLDER is a folder under tasks/_ergo_night/ with bundle/workspace (board, helpers, eelib.py, POD_NOTES.md),
handin/pcb_task (the task code) and task_bundle/oracle/pcb_task/oracle_src (the grader Kimi was graded with).
Writes tasks/_ergo_night/learn_<code>_r<round>/bundle.
"""
import glob
import json
import os
import shutil
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
NIGHT = f"{REPO}/tasks/_ergo_night"
STRATEGIES = f"{REPO}/docs/learnable/kimi_learnable_strategies.md"
PROMPT_TEMPLATE = f"{REPO}/docs/learnable/ERGO_LEARNABLE_PROMPT.md"
SUMMARIES_DIR = f"{REPO}/docs/learnable/summaries"   # Ergo's run summaries; given instead of raw traces
IGNORED = shutil.ignore_patterns("__pycache__", "*.pyc", "out", "grade_work")
STUB = "(to write)\n"

# Trace rendering caps, so three 150-turn attempts stay a readable size for the author.
REASONING_CHARS, COMMAND_CHARS, OUTPUT_HEAD_CHARS, OUTPUT_TAIL_CHARS, DETAIL_CHARS = 1500, 1500, 800, 600, 1500

TASK_FILES = ["LEARNABLE_STRATEGY.md", "DESIGN.md", "AUTHOR_REPORT.md", "PROGRESS.md", "build.py", "task_prompt.md",
              "control_grades.json", "oracle_src/oracle_grade.py", "oracle_src/si_checks.py", "oracle_src/zdiff2d.py",
              "oracle_src/drc_baseline.py", "oracle_src/board_integrity.py", "oracle_src/REVIEW_RULES.md"]

DIRECTIONS = {
    "ease": "Change the task so Kimi passes about 1 of 3 (aim for 1 pass and 2 fails): make it easier, but keep it a real routing task.",
    "harden": "Kimi passed too often: make the task slightly harder so Kimi passes about 1 of 3 (aim for 1 pass and 2 fails).",
}

GRADER = '''"""Deliverables check for a learnability round: the task folder's files exist and are not empty, the author's
strategy report is written, and the author's own control record has gold passing and the starter failing."""
import json
import os
import sys

import eelib

TASK_DIR = "pcb_task"
REQUIRED_FILES = ["LEARNABLE_STRATEGY.md", "DESIGN.md", "AUTHOR_REPORT.md", "build.py", "task_prompt.md",
                  "control_grades.json", "oracle_src/oracle_grade.py", "oracle_src/REVIEW_RULES.md"]
MIN_FILE_BYTES = 50


def main(grader):
    folder = os.path.join(os.path.abspath(sys.argv[1]), TASK_DIR)
    missing = [name for name in REQUIRED_FILES
               if not os.path.isfile(os.path.join(folder, name))
               or os.path.getsize(os.path.join(folder, name)) < MIN_FILE_BYTES]
    grader.count("missing_deliverables", len(missing), max=0)
    if missing:
        grader.error("missing or empty: " + ", ".join(f"{TASK_DIR}/{name}" for name in missing))
    try:
        grades = json.load(open(os.path.join(folder, "control_grades.json")))
    except (OSError, ValueError):
        grades = {}
    gold_passed = (grades.get("gold") or {}).get("passed") is True
    starter_failed = (grades.get("starter") or {}).get("passed") is False
    grader.count("gold_missing_or_failing", 0 if gold_passed else 1, max=0)
    grader.count("starter_missing_or_passing", 0 if starter_failed else 1, max=0)


if __name__ == "__main__":
    result_grader = eelib.Grader()
    main(result_grader)
    result_grader.finish()
'''


def clip(text, limit):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + f"\n[... {len(text) - limit} more characters]"


def clip_output(text):
    text = text or ""
    if len(text) <= OUTPUT_HEAD_CHARS + OUTPUT_TAIL_CHARS:
        return text
    cut = len(text) - OUTPUT_HEAD_CHARS - OUTPUT_TAIL_CHARS
    return text[:OUTPUT_HEAD_CHARS] + f"\n[... {cut} characters cut ...]\n" + text[-OUTPUT_TAIL_CHARS:]


def command_of(call):
    try:
        return json.loads(call.get("args") or "{}").get("command", call.get("args"))
    except ValueError:
        return call.get("args")


def failing_checks(rollout):
    return [c for c in (rollout.get("grade") or {}).get("checks", []) if not c.get("passed")]


def render_attempt(index, rollout):
    """One attempt as markdown: outcome, the grader's checks, then each turn's reasoning, commands and output."""
    lines = [f"# Kimi attempt {index}: {'PASS' if rollout.get('passed') else 'FAIL'}",
             f"stop: {rollout.get('stop_reason')}, replies: {rollout.get('turns')}, cost: ${rollout.get('cost_usd', 0):.2f}",
             "", "## Grader verdict on the final board", "| check | value | limit | passed |", "|---|---|---|---|"]
    for check in (rollout.get("grade") or {}).get("checks", []):
        limit = " ".join(f"{key} {check[key]}" for key in ("lo", "hi") if check.get(key) is not None)
        value = check.get("value") if check.get("value") is not None else clip(str(check.get("detail")), DETAIL_CHARS)
        lines.append(f"| {check['name']} | {value} | {limit} | {check.get('passed')} |")
    if not (rollout.get("grade") or {}).get("checks"):
        lines.append(f"| (no grade) | {clip(str(rollout.get('failure')), DETAIL_CHARS)} | | |")
    lines += ["", "## Turns"]
    for step in rollout.get("trace") or []:
        lines += ["", f"### Turn {step.get('turn')}"]
        if step.get("reasoning"):
            lines += ["Reasoning:", clip(step["reasoning"], REASONING_CHARS)]
        if step.get("content"):
            lines += ["Message:", clip(step["content"], REASONING_CHARS)]
        for call in step.get("calls") or []:
            lines += ["```", clip(str(command_of(call)), COMMAND_CHARS), "```", "Output:", "```",
                      clip_output(str(call.get("result"))), "```"]
    return "\n".join(lines) + "\n"


def write_kimi_runs(workspace, run_id, include_traces=False):
    """kimi_runs/SUMMARY.md (and, with include_traces, attempt_<i>.md for each graded attempt); returns
    (passes, attempts). Since 12-08 the author gets Ergo's run summaries instead of raw traces."""
    folder = os.path.join(workspace, "kimi_runs")
    os.makedirs(folder)
    run_ids = run_id.split(",")         # several runs when extra attempts were measured separately
    paths = [path for run in run_ids for path in sorted(glob.glob(f"{REPO}/runs/{run}/tasks/*/rollouts/kimi*.json"))]
    summary = ["# Kimi K3.1 Pro on the current version", "", f"Runs {', '.join(run_ids)}. Void attempts (infra errors) are left out.", "",
               "| attempt | result | stop | replies | cost | failing checks |", "|---|---|---|---|---|---|"]
    passes = attempts = 0
    for path in paths:
        rollout = json.load(open(path))
        if not (rollout.get("grade") or {}).get("checks"):
            continue                      # void: no grade (pod 503 or eviction)
        attempts += 1
        passes += bool(rollout.get("passed"))
        if include_traces:
            open(os.path.join(folder, f"attempt_{attempts}.md"), "w").write(render_attempt(attempts, rollout))
        names = ", ".join(c["name"] for c in failing_checks(rollout)) or "-"
        summary.append(f"| {attempts} | {'PASS' if rollout.get('passed') else 'FAIL'} | {rollout.get('stop_reason')} | "
                       f"{rollout.get('turns')} | ${rollout.get('cost_usd', 0):.2f} | {names} |")
    open(os.path.join(folder, "SUMMARY.md"), "w").write("\n".join(summary) + "\n")
    return passes, attempts


def copy_task(source, workspace):
    """pcb_task/ = the current task code with the grader Kimi was graded with; strategy and controls start unwritten."""
    task = os.path.join(workspace, "pcb_task")
    shutil.copytree(os.path.join(source, "handin", "pcb_task"), task, ignore=IGNORED)
    graded_with = os.path.join(source, "task_bundle", "oracle", "pcb_task", "oracle_src")
    if os.path.isdir(graded_with):
        shutil.rmtree(os.path.join(task, "oracle_src"))
        shutil.copytree(graded_with, os.path.join(task, "oracle_src"), ignore=IGNORED)
    open(os.path.join(task, "LEARNABLE_STRATEGY.md"), "w").write(STUB)
    open(os.path.join(task, "control_grades.json"), "w").write("{}\n")
    missing = [name for name in TASK_FILES if not os.path.exists(os.path.join(task, name))]
    if missing:
        sys.exit(f"source task lacks {missing}")


def copy_reference(workspace, bundle):
    """A structural reference for the stage-1 gate only: the task with a placeholder strategy and control record."""
    reference = os.path.join(bundle, "reference_solution", "pcb_task")
    shutil.copytree(os.path.join(workspace, "pcb_task"), reference)
    open(os.path.join(reference, "LEARNABLE_STRATEGY.md"), "w").write(
        "## Strategy\nReference placeholder for the harness gate; the author writes the real report.\n")
    json.dump({"gold": {"passed": True}, "starter": {"passed": False}},
              open(os.path.join(reference, "control_grades.json"), "w"))


def build(source_folder, code, round_number, run_id, budget, direction):
    source = os.path.join(NIGHT, source_folder)
    bundle = os.path.join(NIGHT, f"learn_{code.lower().replace('-', '_')}_r{round_number}", "bundle")
    shutil.rmtree(bundle, ignore_errors=True)
    workspace = os.path.join(bundle, "workspace")
    os.makedirs(workspace)
    source_workspace = os.path.join(source, "bundle", "workspace")
    for name in ("board", "helpers"):
        shutil.copytree(os.path.join(source_workspace, name), os.path.join(workspace, name), ignore=IGNORED)
    for name in ("eelib.py", "POD_NOTES.md"):
        shutil.copy(os.path.join(source_workspace, name), workspace)
    os.makedirs(os.path.join(workspace, "notes"))
    shutil.copy(STRATEGIES, os.path.join(workspace, "notes"))
    shutil.copytree(SUMMARIES_DIR, os.path.join(workspace, "notes", "summaries"))
    copy_task(source, workspace)
    passes, attempts = write_kimi_runs(workspace, run_id)
    copy_reference(workspace, bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(GRADER)
    prompt = open(PROMPT_TEMPLATE).read().format(code=code, round=round_number, budget=budget, passes=passes,
                                                 attempts=attempts, direction=DIRECTIONS[direction])
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt)
    meta = {"title": f"[LEARNABLE R{round_number} 12-08] Ergo 1.0 continues {code} (learnable for Kimi K3.1 Pro, ${budget})",
            "domain": "pcb_si", "lever_ids": [], "fairness": "authoring_run",
            "submission_files": ["pcb_task/" + name for name in TASK_FILES], "sanity_cmd": "test -d pcb_task",
            "summary": f"Round {round_number}: Ergo changes {code} so Kimi K3.1 Pro passes 1-2 of 3; Kimi passed "
                       f"{passes} of {attempts} on the current version. Graded only on deliverables and control shape."}
    json.dump(meta, open(os.path.join(bundle, "meta.json"), "w"), indent=1)
    print(bundle, f"kimi {passes}/{attempts}")
    return bundle


if __name__ == "__main__":
    folder_arg, code_arg, round_arg, run_arg = sys.argv[1:5]
    budget_arg = sys.argv[5] if len(sys.argv) > 5 else "3"
    direction_arg = sys.argv[6] if len(sys.argv) > 6 else "ease"
    build(folder_arg, code_arg, int(round_arg), run_arg, budget_arg, direction_arg)
