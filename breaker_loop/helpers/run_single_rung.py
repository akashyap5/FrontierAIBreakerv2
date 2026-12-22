"""Run one solver attempt on an already packaged round of another loop, without authoring anything.

  python helpers/run_single_rung.py TASK_CONFIG NEW_LOOP_NAME RUNG_LABEL SOURCE_LOOP SOURCE_ROUND

The attempt's files go to rounds/NEW_LOOP_NAME/, and its record to attempt_<label>.json there.
"""
import json
import os
import sys

LOOP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, LOOP_DIR)
import run_breaker_loop as breaker_loop  # noqa: E402  (needs the path above)

ARGUMENT_COUNT = 5


def packaged_round(source_loop, round_number):
    """The package record (bundle path and title) of a finished round. Older rounds stored the bundle as an
    absolute path, written as ~/ee-rlvr-project/... once the username was scrubbed from the repo."""
    state_path = os.path.join(LOOP_DIR, "rounds", source_loop, f"round_{round_number}", "state.json")
    with open(state_path) as state_file:
        package = json.load(state_file)["package"]
    return package | {"bundle": os.path.expanduser(package["bundle"])}


def open_loop(config_path, loop_name):
    """A loop object for the new state folder, built with the loop's own argument parser."""
    sys.argv = [sys.argv[0], "--task", config_path, "--name", loop_name]
    return breaker_loop.Loop(breaker_loop.parse_arguments())


def main():
    if len(sys.argv) != ARGUMENT_COUNT + 1:
        raise SystemExit(__doc__)
    config_path, loop_name, rung_label, source_loop, source_round = sys.argv[1:]
    loop = open_loop(config_path, loop_name)
    rung = next(rung for rung in loop.config["ladder"] if rung["label"] == rung_label)
    breaker_loop.log(loop.state_dir, f"{rung_label}: starting on {source_loop} round {source_round}")
    attempt = breaker_loop.run_rung(loop, int(source_round), rung, packaged_round(source_loop, source_round))
    with open(os.path.join(loop.state_dir, f"attempt_{rung_label.lower()}.json"), "w") as attempt_file:
        json.dump(attempt, attempt_file, indent=1)
    breaker_loop.log(loop.state_dir, f"{rung_label} {attempt['verdict']} stop {attempt['stop_reason']} "
                                     f"{attempt['failing_checks']}")


if __name__ == "__main__":
    main()
