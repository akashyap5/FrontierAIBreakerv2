"""Deliverables check for the authoring run: the task folder's key files exist and are not empty. Quality is judged
separately by Claude and Astra against the guides; this only records whether the author handed something in."""
import json
import os
import sys

import eelib

TASK_DIR = "pcb_task"
REQUIRED_FILES = ["DESIGN.md", "AUTHOR_REPORT.md", "build.py", "board_gen.py", "task_prompt.md",
                  "controls_expected.json", "oracle_src/oracle_grade.py"]
MIN_FILE_BYTES = 50
DODGE_CONTROL = "neg_dodge"
MIN_CONTROLS = 6        # reference, alternate, neg_dodge and at least three isolated rule negatives


def main(grader):
    folder = os.path.join(os.path.abspath(sys.argv[1]), TASK_DIR)
    missing = [name for name in REQUIRED_FILES
               if not os.path.isfile(os.path.join(folder, name))
               or os.path.getsize(os.path.join(folder, name)) < MIN_FILE_BYTES]
    grader.count("missing_deliverables", len(missing), max=0)   # a count, so the harness's margin gate accepts it
    if missing:
        grader.error("missing or empty: " + ", ".join(f"{TASK_DIR}/{name}" for name in missing))
    check_control_record(grader, folder)


def check_control_record(grader, folder):
    """The author's own control grades must show a failing dodge control and enough isolated controls."""
    try:
        grades = json.load(open(os.path.join(folder, "control_grades.json")))
    except (OSError, ValueError):
        grades = {}
    dodge = grades.get(DODGE_CONTROL) or {}
    grader.count("neg_dodge_missing_or_passing", 0 if dodge.get("passed") is False else 1, max=0)
    grader.count("controls_short", max(0, MIN_CONTROLS - len(grades)), max=0)


if __name__ == "__main__":
    result_grader = eelib.Grader()
    main(result_grader)
    result_grader.finish()
