"""Copy the fail reasons of the breaker runs into the dashboard's reviewer notes (runs/curation.json "notes").

Each failed or contested attempt on a task in the since-Jetson scope of breaker_loop/routing_levers.json gets a note:
the operator's note from breaker_loop/result_overrides.json when there is one, otherwise a summary of the checks the
grade failed. Notes written by hand earlier are kept; notes this script wrote are refreshed.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator import run_records  # noqa: E402  (needs the repo root on the path)

RUNS_DIR = "runs"
CURATION_PATH = os.path.join(RUNS_DIR, "curation.json")
OVERRIDES_PATH = "breaker_loop/result_overrides.json"
LEVER_CATALOG_PATH = "breaker_loop/routing_levers.json"
BREAK_SCOPE_KEY = "since_jetson_break"
OUTSIDE_RUN_PATTERN = "*-outside-*"         # run ids of frontier models run through their own CLIs
JSON_SUFFIX = ".json"
AUTO_NOTE_PREFIX = "Fail reason: "          # marks notes this script owns, so a rerun may replace them
OPERATOR_NOTE_PREFIX = "Fail reason (operator): "
NOTED_RESULTS = ("fail", "contested")       # override results that describe a fail
MAX_CHECKS_PER_FAMILY = 4                   # failing nets listed per check family before "and N more"
TASK_CODE = re.compile(r"\b([A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+)\b")
CHECK_FAMILY = re.compile(r"^([a-z]+(?:_[a-z]+)*?)_(?=[a-z0-9]*\d|[a-z]+[0-9]|hpa|ha|dqs|tx|rx|clk|d\d|lane|pair)")


def main():
    """Write one note per failed breaker attempt and report how many changed."""
    scope_codes = set(json.load(open(LEVER_CATALOG_PATH))[BREAK_SCOPE_KEY]["tasks"])
    overrides = json.load(open(OVERRIDES_PATH))
    curation = json.load(open(CURATION_PATH))
    notes = curation.setdefault("notes", {})
    written = 0
    for run_id in run_records.list_run_ids(RUNS_DIR, OUTSIDE_RUN_PATTERN):
        tasks = run_records.read_run_tasks(RUNS_DIR, run_id)
        if not run_title_codes(tasks) & scope_codes:
            continue
        written += note_run(run_id, tasks, overrides, notes)
    open(CURATION_PATH, "w").write(json.dumps(curation, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {written} reviewer notes into {CURATION_PATH}")


def run_title_codes(tasks):
    """Task codes named in the run's dashboard title."""
    codes = set()
    for task in tasks:
        codes |= set(TASK_CODE.findall((task["status"] or {}).get("title") or ""))
    return codes


def note_run(run_id, tasks, overrides, notes):
    """Set the note of each failed attempt in one run; returns how many notes were set."""
    override = overrides.get(run_id) or {}
    written = 0
    for task in tasks:
        for file_name, rollout in task["rollouts"]:
            key = f"{run_id}/{file_name[:-len(JSON_SUFFIX)]}"
            if rollout is None or is_hand_written(notes.get(key)):
                continue
            note = fail_note(rollout, override)
            if note:
                notes[key] = note
                written += 1
    return written


def is_hand_written(note):
    """True for a note this script did not write (hand notes are never overwritten)."""
    return bool(note) and not note.startswith((AUTO_NOTE_PREFIX, OPERATOR_NOTE_PREFIX))


def fail_note(rollout, override):
    """The operator's note for a failed attempt, else a summary of its failed checks; None for passes and voids."""
    if override.get("result") in NOTED_RESULTS and override.get("note"):
        return OPERATOR_NOTE_PREFIX + override["note"]
    if override.get("result") in ("pass", "skip") or rollout.get("passed") or rollout.get("error"):
        return None
    summary = failed_checks_summary(rollout)
    return AUTO_NOTE_PREFIX + summary if summary else None


def failed_checks_summary(rollout):
    """'spacing_signal: HPA06_P, HPA07_N; skew: hpa05cc' style list of the failed checks, grouped by family."""
    families = {}
    for check in failed_checks(rollout):
        name = check.get("name", "")
        match = CHECK_FAMILY.match(name)
        family, subject = (match.group(1), name[match.end():]) if match else (name, "")
        families.setdefault(family, []).append(subject)
    parts = []
    for family, subjects in families.items():
        shown = [subject for subject in subjects if subject][:MAX_CHECKS_PER_FAMILY]
        extra = len([subject for subject in subjects if subject]) - len(shown)
        parts.append(family + (": " + ", ".join(shown) if shown else "") + (f" and {extra} more" if extra > 0 else ""))
    return "; ".join(parts)


def failed_checks(rollout):
    """The check records the grade marks as failed."""
    grade = rollout.get("grade") or {}
    attempt = grade.get("attempt") if isinstance(grade.get("attempt"), dict) else grade
    checks = attempt.get("checks") if isinstance(attempt, dict) else None
    return [check for check in checks or [] if isinstance(check, dict) and check.get("passed") is False]


if __name__ == "__main__":
    sys.exit(main())
