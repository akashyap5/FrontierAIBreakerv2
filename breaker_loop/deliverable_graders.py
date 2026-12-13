"""Deliverables checks for the breaker loop's two Ergo jobs, as grader-script templates (oracle_grade.py of each job's
bundle), and the placeholder reference files that let the harness's stage-1 gate accept those bundles.

- Authoring: the task folder's files exist, and the author's control record has a calibration grade of the original
  routing (no pass required: no gold has to pass) and a failing starter.
- Review: one summary section per attempt, size limits, and, when the frontier broke, a break write-up table.
"""
import json
import os

AUTHOR_GRADER = '''"""Deliverables check for a breaker authoring round: the task folder's files exist and are not empty, and the
author's control record has the original routing graded (calibration, no pass required) and the starter failing."""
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
        grader.error("missing or empty: " + ", ".join(f"{{TASK_DIR}}/{{name}}" for name in missing))
    try:
        grades = json.load(open(os.path.join(folder, "control_grades.json")))
    except (OSError, ValueError):
        grades = {{}}
    has_calibration = isinstance(grades.get("original"), dict) and bool(grades["original"])
    starter_failed = (grades.get("starter") or {{}}).get("passed") is False
    grader.count("original_calibration_missing", 0 if has_calibration else 1, max=0)
    grader.count("starter_missing_or_passing", 0 if starter_failed else 1, max=0)


if __name__ == "__main__":
    result_grader = eelib.Grader()
    main(result_grader)
    result_grader.finish()
'''

REVIEW_GRADER = '''"""Deliverables check for a breaker review job: both summary files exist, every attempt has its own section, the
files are short enough to be a summary, and (when the frontier broke) the break write-up has at least one row."""
import os
import sys

import eelib

LABELS = {labels!r}
SUMMARY = "summaries/RUN_SUMMARIES.md"
ANALYSIS = "summaries/LEVER_ANALYSIS.md"
BREAKS = "summaries/BREAKS.md"
NEEDS_BREAKS = {needs_breaks!r}
MIN_FILE_BYTES = 200


def read(root, name):
    path = os.path.join(root, name)
    return open(path).read() if os.path.isfile(path) else ""


def break_rows(text):
    """Table rows of the write-up, without the header and separator rows."""
    rows = [line for line in text.splitlines() if line.strip().startswith("|")]
    return [row for row in rows if "---" not in row and "What failed" not in row]


def main(grader):
    root = os.path.abspath(sys.argv[1])
    summary, analysis = read(root, SUMMARY), read(root, ANALYSIS)
    grader.count("missing_files", sum(len(text) < MIN_FILE_BYTES for text in (summary, analysis)), max=0)
    missing = [label for label in LABELS if "## " + label not in summary]
    grader.count("attempts_without_section", len(missing), max=0)
    if missing:
        grader.error("no section for: " + ", ".join(missing))
    grader.count("summary_chars", len(summary), max={summary_max})
    grader.count("analysis_chars", len(analysis), max={analysis_max})
    if NEEDS_BREAKS:
        grader.count("break_writeup_missing", 0 if break_rows(read(root, BREAKS)) else 1, max=0)


if __name__ == "__main__":
    result_grader = eelib.Grader()
    main(result_grader)
    result_grader.finish()
'''

BREAKS_FILE = "summaries/BREAKS.md"
BREAKS_HEADER = "| # | Version, model | What failed | Value | Limit | Note |\n|---|---|---|---|---|---|\n"
PLACEHOLDER_TEXT = "Reference placeholder for the harness gate."
PLACEHOLDER_PADDING_CHARS = 300          # clears MIN_FILE_BYTES in the graders above


def author_grader_text():
    return AUTHOR_GRADER.format()


def review_grader_text(labels, needs_breaks, summary_max_chars, analysis_max_chars):
    return REVIEW_GRADER.format(labels=labels, needs_breaks=needs_breaks, summary_max=summary_max_chars,
                                analysis_max=analysis_max_chars)


def write_author_control_placeholder(reference_task_dir):
    """control_grades.json for the authoring bundle's reference: a calibration entry and a failing starter."""
    json.dump({"original": {"passed": False, "note": PLACEHOLDER_TEXT}, "starter": {"passed": False}},
              open(os.path.join(reference_task_dir, "control_grades.json"), "w"))


def write_breaks_placeholder(bundle):
    """summaries/BREAKS.md for the review bundle's reference, with one row so the gate's reference passes."""
    path = os.path.join(bundle, "reference_solution", BREAKS_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(BREAKS_HEADER + f"| - | placeholder | - | - | - | {PLACEHOLDER_TEXT} |\n"
                          + "." * PLACEHOLDER_PADDING_CHARS + "\n")
