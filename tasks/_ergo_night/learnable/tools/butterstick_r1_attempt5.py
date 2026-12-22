"""BUTTERSTICK-LEARN-1 round 1, 5th Kimi attempt (user 12-09 ~07:00: "do a last Kimi attempt. 3/5 still acceptable"), then log the
round's result and stop the hang watchdog. Voids are resumed by kimi_x3.sh.

    python3 butterstick_r1_attempt4.py
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from finish_night import BUTTERSTICK_R1, add, decide, record, TASKS  # noqa: E402
from night_loop import LOGS, log, regrade_no_results, run, run_id_in, tally  # noqa: E402

EARLIER_RUNS = ["20261209-031522-train", "20261209-050755-train", "20261209-061922-train"]   # attempts 1-2, 3 (resumed), 4
ATTEMPT_CAP_USD = 8.25
BUNDLE = f"tasks/_ergo_night/{BUTTERSTICK_R1['folder']}/task_bundle"
TAG = "learn_butterstick_learn_1_r1_kimi_a5"


STRATEGIES = "docs/learnable/kimi_learnable_strategies.md"
ROUND_ROW_PREFIXES = ("| 12-09 | BUTTERSTICK-LEARN-1 r1 |", "| r1 (night) | BUTTERSTICK-LEARN-1 |")


def drop_unsettled_rows():
    """Remove round 1's earlier rows; record() writes the final ones."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../..", STRATEGIES)
    lines = open(path).read().split("\n")
    open(path, "w").write("\n".join(line for line in lines if not line.startswith(ROUND_ROW_PREFIXES)))


def main():
    log(f"{TAG}: Kimi 5th and last attempt (user)")
    run(f"bash {LOGS}/kimi_x3.sh {BUNDLE} {TAG} 'Kimi K3.1 Pro high x1, 80 turns (attempt 5)'",
        {"KIMI_TURNS": "80", "KIMI_K": "1", "KIMI_RUN_CAP": f"{ATTEMPT_CAP_USD}"})
    fourth_run = run_id_in(f"{LOGS}/{TAG}.out")
    regrade_no_results(BUNDLE, fourth_run)
    measured = ([], 0, 0, [])
    for run_id in EARLIER_RUNS + [fourth_run]:
        measured = add(measured, (run_id, *tally(run_id)))
    task = TASKS["BUTTERSTICK-LEARN-1"]
    task.update(BUTTERSTICK_R1, turns=80, measured=measured)
    result = decide(*measured[1:3])
    log(f"BUTTERSTICK-LEARN-1: Kimi {measured[1]}/{measured[2]} -> {result} (runs {', '.join(measured[0])}); stopping (user)")
    drop_unsettled_rows()
    record("BUTTERSTICK-LEARN-1", task, "r1", task["folder"], task["author"], task["prior"])
    subprocess.run(["pkill", "-f", "hang_watchdog.py"])
    log("hang watchdog stopped; night over")


if __name__ == "__main__":
    main()
