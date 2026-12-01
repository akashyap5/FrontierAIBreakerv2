"""Dev helper: grade control boards with a bundle's own grader, each in a fresh pod.

  .venv/bin/python scripts/grade_controls.py tasks/<family>/<bundle> DIR_WITH_ONE_SUBDIR_PER_CONTROL [--json OUT]

Each subdirectory holds the deliverable file(s) of one control (e.g. controls/reference/board.kicad_pcb)."""
import argparse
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
GRADE_LABEL = "controls"
DEFAULT_TIMEOUT_S = 500
BUNDLE_FILE_SKIPPED = "task.json"            # run metadata, not part of the bundle the grader sees
NAME_COLUMN_WIDTH = 34
NO_RESULT_PREVIEW_CHARS = 300
FAILED_DETAIL_PREVIEW_CHARS = 110


def main():
    """Grade every selected control folder and print one result line (plus values) per control."""
    args = parse_args()
    bundle = load_bundle(args.bundle)
    pool = SandboxPool(Cfg.load(CONFIG_PATH), POOL_RUN_ID)
    grades_by_control = {}
    for control_name in selected_controls(args.controls, args.only):
        control_dir = os.path.join(args.controls, control_name)
        files = read_submission_files(bundle, control_dir)
        with pool.claim() as sandbox:
            grade_result = grade(sandbox, bundle, bundle.submission(files), GRADE_LABEL, args.timeout)
        control_grade = grade_result["grade"]
        if control_grade is None:
            print(f"{control_name:{NAME_COLUMN_WIDTH}} grader printed no result: {str(grade_result)[:NO_RESULT_PREVIEW_CHARS]}")
            continue
        grades_by_control[control_name] = control_grade
        print_control_grade(control_name, control_grade)
    if args.json:
        with open(args.json, "w") as json_file:
            json.dump(grades_by_control, json_file, indent=1)


def parse_args():
    """Read the command line (bundle dir, controls dir and options)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle")
    parser.add_argument("controls")
    parser.add_argument("--json", default="")
    parser.add_argument("--only", default="")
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


def selected_controls(controls_dir, only_names):
    """Return the control folder names in sorted order, limited to the comma list `only_names` when given."""
    wanted_names = only_names.split(",") if only_names else None
    return [name for name in sorted(os.listdir(controls_dir))
            if os.path.isdir(os.path.join(controls_dir, name)) and (wanted_names is None or name in wanted_names)]


def read_submission_files(bundle, control_dir):
    """Return {submission file: text} for the bundle's submission files that exist in control_dir."""
    files = {}
    for file_name in bundle.meta["submission_files"]:
        file_path = os.path.join(control_dir, file_name)
        if os.path.isfile(file_path):
            with open(file_path) as submission_file:
                files[file_name] = submission_file.read()
    return files


def print_control_grade(control_name, control_grade):
    """Print the verdict line (failed checks listed) and a second line with every measured value."""
    checks = control_grade["checks"]
    failed_checks = "; ".join(describe_failed_check(check) for check in checks if not check["passed"])
    verdict = "PASS" if control_grade["passed"] else "FAIL: " + failed_checks
    print(f"{control_name:{NAME_COLUMN_WIDTH}} reward={control_grade.get('reward')} {verdict}")
    measured_values = ", ".join(f"{check['name']}={check['value']}" for check in checks if check.get("value") is not None)
    print(" " * NAME_COLUMN_WIDTH, measured_values)


def describe_failed_check(check):
    """Return 'name[=value][ (detail)]' for a failed check."""
    description = check["name"]
    if check.get("value") is not None:
        description += f"={check['value']}"
    if check.get("detail"):
        description += f" ({str(check.get('detail'))[:FAILED_DETAIL_PREVIEW_CHARS]})"
    return description


if __name__ == "__main__":
    main()
