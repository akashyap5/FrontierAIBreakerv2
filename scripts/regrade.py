"""Dev helper: grade the saved submissions of a run again, with the grader of a bundle directory.

  .venv/bin/python scripts/regrade.py runs/<run>/tasks/<task>/rollouts tasks/<family>/<bundle> [--json OUT]

Every attempt file stores the deliverables it handed in (`final_files`), so an attempt can be re-graded after a
grader change, or looked at check by check when deciding whether a failure is a real engineering failure.
"""
import argparse
import glob
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
from orchestrator.bundle import Bundle  # noqa: E402  (needs REPO_ROOT on sys.path)
from orchestrator.config import Cfg  # noqa: E402
from orchestrator.gates import grade  # noqa: E402
from orchestrator.sandbox_client import SandboxPool  # noqa: E402

CONFIG_PATH = os.path.join(REPO_ROOT, "configs", "local.env")
POOL_RUN_ID = "dev"
GRADE_LABEL = "regrade"
DEFAULT_TIMEOUT_S = 500
BUNDLE_FILE_SKIPPED = "task.json"            # run metadata, not part of the bundle the grader sees
ROLLOUT_SUFFIX = ".json"
NAME_COLUMN_WIDTH = 10
VALUES_LINE_PREFIX = "           values:"    # indented to sit under the check list of the line above
FAILED_DETAIL_PREVIEW_CHARS = 120


def main():
    """Regrade every rollout file in the folder and print one result line (plus values) per attempt."""
    args = parse_args()
    bundle = load_bundle(args.bundle)
    pool = SandboxPool(Cfg.load(CONFIG_PATH), POOL_RUN_ID)
    grades_by_attempt = {}
    for rollout_path in sorted(glob.glob(os.path.join(args.rollouts, "*" + ROLLOUT_SUFFIX))):
        with open(rollout_path) as rollout_file:
            rollout = json.load(rollout_file)
        attempt_name = os.path.basename(rollout_path)[:-len(ROLLOUT_SUFFIX)]
        heading = attempt_heading(attempt_name, rollout)
        if not rollout.get("final_files"):
            print(heading, "| no submitted files stored")
            continue
        with pool.claim() as sandbox:
            attempt_grade = grade(sandbox, bundle, bundle.submission(rollout["final_files"]), GRADE_LABEL, args.timeout)["grade"]
        if attempt_grade is None:
            print(heading, "| grader printed no result")
            continue
        grades_by_attempt[attempt_name] = attempt_grade
        print_attempt_grade(heading, attempt_grade)
    if args.json:
        with open(args.json, "w") as json_file:
            json.dump(grades_by_attempt, json_file, indent=1)


def parse_args():
    """Read the command line (rollouts dir, bundle dir and options)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("rollouts")
    parser.add_argument("bundle")
    parser.add_argument("--json", default="")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    return parser.parse_args()


def load_bundle(bundle_dir):
    """Read every file of a bundle directory (except task.json) into a Bundle."""
    files = {}
    for folder, _, file_names in os.walk(bundle_dir):
        for file_name in file_names:
            if file_name == BUNDLE_FILE_SKIPPED:
                continue
            with open(os.path.join(folder, file_name)) as bundle_file:
                files[os.path.relpath(os.path.join(folder, file_name), bundle_dir)] = bundle_file.read()
    return Bundle(files)


def attempt_heading(attempt_name, rollout):
    """Return the line start that identifies an attempt: name, stop reason, turns, cost and label."""
    return (f"{attempt_name:{NAME_COLUMN_WIDTH}} stop={rollout.get('stop_reason')} turns={rollout.get('turns')} "
            f"cost=${rollout.get('cost_usd', 0):.2f} label={rollout.get('label')}")


def print_attempt_grade(heading, attempt_grade):
    """Print the verdict (failed checks listed) and a second line with every measured value."""
    checks = attempt_grade.get("checks", [])
    failed_checks = "; ".join(describe_failed_check(check) for check in checks if not check["passed"])
    print(heading, "| passed" if attempt_grade["passed"] else "| FAILED:", failed_checks)
    measured_values = ", ".join(f"{check['name']}={check['value']}" for check in checks if check.get("value") is not None)
    print(VALUES_LINE_PREFIX, measured_values)


def describe_failed_check(check):
    """Return 'name=value' for a failed check with a value, else 'name[ (detail)]'."""
    if check.get("value") is not None:
        return f"{check['name']}={check.get('value')}"
    if check.get("detail"):
        return check["name"] + f" ({str(check.get('detail'))[:FAILED_DETAIL_PREVIEW_CHARS]})"
    return check["name"]


if __name__ == "__main__":
    main()
