"""Resume BUTTERSTICK-LEARN-1 round 1's third attempt (pod lost at turn 44, 05:07) and log round 1's final result.

    python3 finish_butterstick_r1.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from finish_night import BUTTERSTICK_R1, add, decide, record, TASKS  # noqa: E402
from night_loop import LOGS, log, regrade_no_results, run, run_id_in, tally  # noqa: E402

PAIR_RUN = "20261209-031522-train"
THIRD_RUN = "20261209-043201-train"
CARRIED_USD = 1.39
NIGHT_LEFT_USD = 2.03
BUNDLE = f"tasks/_ergo_night/{BUTTERSTICK_R1['folder']}/task_bundle"
TAG = "learn_butterstick_learn_1_r1_kimi_a3_resume"


def main():
    rollouts = f"runs/{THIRD_RUN}/tasks/{THIRD_RUN}-t000/rollouts"
    log(f"{TAG}: resuming the third attempt from its checkpoint (turn 44)")
    run(f"bash {LOGS}/kimi_x3.sh {BUNDLE} {TAG} 'Kimi K3.1 Pro high x1, 80 turns (night, resume)'",
        {"KIMI_TURNS": "80", "KIMI_K": "1", "KIMI_RUN_CAP": f"{CARRIED_USD + NIGHT_LEFT_USD:.2f}",
         "KIMI_EXTRA": f"--set RESUME_FROM={rollouts}"})
    third_run = run_id_in(f"{LOGS}/{TAG}.out")
    regrade_no_results(BUNDLE, third_run)
    task = TASKS["BUTTERSTICK-LEARN-1"]
    task.update(BUTTERSTICK_R1, turns=80)
    task["measured"] = add(([PAIR_RUN], *tally(PAIR_RUN)), (third_run, *tally(third_run)))
    result = decide(*task["measured"][1:3])
    log(f"BUTTERSTICK-LEARN-1: Kimi {task['measured'][1]}/{task['measured'][2]} -> {result} (runs {', '.join(task['measured'][0])})")
    record("BUTTERSTICK-LEARN-1", task, "r1", task["folder"], task["author"], task["prior"])


if __name__ == "__main__":
    main()
