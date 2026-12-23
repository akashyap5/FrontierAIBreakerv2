"""What Claude and the re-author jobs are told about one expert-review task: its runs, their outcomes, and where the
task bundle and each run's output folder are. Built by the dashboard from its polled state and written into a job
folder as context.json, so a job never has to rebuild the dashboard state."""
import re

from orchestrator import run_bundle

REVIEW_KEY_PATTERN = re.compile(r"^\[BREAKER LOOP (\w+)\]\s+([A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+)")   # as in dashboard.html
MODEL_SUFFIX_PATTERN = re.compile(r"\s+-\s+[\w.]+\s+(?:low|medium|high|xhigh|max)$")
BREAKER_KEY_PATTERN = re.compile(r"^(\w+) ([A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+)$")
TASK_CODE_PATTERN = re.compile(r"[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+")
ENTRY_FIELDS = ("key", "label", "board", "verdict", "fairness_notes", "improvement_notes", "aliases")


def review_key_for_title(title):
    """'<loop> <TASK-CODE>' for a breaker-loop run title, else the title without its model suffix."""
    match = REVIEW_KEY_PATTERN.match(title or "")
    return f"{match.group(1)} {match.group(2)}" if match else MODEL_SUFFIX_PATTERN.sub("", title or "")


def build_context(entry, runs, chosen_run_id=None):
    """{entry fields, runs: [...], chosen_run_id} for one review entry; runs are the dashboard's run records."""
    keys = {entry["key"], *entry.get("aliases", [])}
    attempts = [attempt_record(run, task) for run in runs for task in run.get("tasks", [])
                if review_key_for_title(task.get("title")) in keys]
    return {**{field: entry.get(field) for field in ENTRY_FIELDS}, "runs": attempts,
            "chosen_run_id": chosen_run_id or newest_outside_run_id(attempts)}


def attempt_record(run, task):
    """One run of the task: who ran it, how it ended, and where its files are."""
    attempt = (task.get("attempts") or [{}])[-1]
    bundle = run.get("bundle") or {}
    return {"run_id": run["run_id"], "title": task.get("title"), "model": attempt.get("model"),
            "harness": attempt.get("harness"), "outcome": attempt_outcome(attempt), "turns": attempt.get("turns"),
            "cost_usd": attempt.get("cost_usd"), "note": attempt.get("note"), "source": run.get("source"),
            "output_dir": run_bundle.repo_relative_path(run.get("source")), "bundle_dir": bundle.get("bundle_dir")}


def attempt_outcome(attempt):
    """pass, fail, void or running."""
    if not attempt.get("done"):
        return "running"
    if attempt.get("void"):
        return "void"
    return "pass" if attempt.get("passed") else "fail"


def newest_outside_run_id(attempts):
    """The newest run that has a task bundle on record (run ids start with their start time)."""
    candidates = sorted((attempt["run_id"] for attempt in attempts if attempt["output_dir"]), reverse=True)
    return candidates[0] if candidates else None


def runs_text(context):
    """The runs as short lines for a Claude brief."""
    lines = []
    for attempt in context["runs"]:
        cost = f"${attempt['cost_usd']:.2f}" if attempt.get("cost_usd") is not None else "cost ?"
        lines.append(f"- {attempt['run_id']}: {attempt['model']} + {attempt['harness'] or 'our harness'}, "
                     f"{attempt['outcome']}, {attempt['turns']} turns, {cost}")
        lines.append(f"    output folder: {attempt['output_dir'] or 'not recorded'}; task bundle: {attempt['bundle_dir'] or 'unknown'}")
        if attempt.get("note"):
            lines.append(f"    operator note: {attempt['note']}")
    return "\n".join(lines) or "(no runs found)"


def split_key(key):
    """(breaker loop, task code) from a review key: '<loop> <CODE>', or a whole run title holding a task code (tasks
    outside the breaker loop), whose loop name is then made from the code."""
    match = BREAKER_KEY_PATTERN.match(key)
    if match:
        return match.group(1), match.group(2)
    code_match = TASK_CODE_PATTERN.search(key)
    code = code_match.group(0) if code_match else "TASK"
    return code.lower().replace("-", "_"), code
