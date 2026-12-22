"""One more Ergo round on BUTTERSTICK-LEARN-1 (user 12-09 ~07:10: "give 1 more round to ergo ... Budget $10 for the
whole thing", the running 5th attempt included; "if it's not learnable": only when round 1 is not). Resumes round 1's void 5th attempt and logs round 1, then: summary of round 1's five
attempts, one Ergo edit aimed at 1 pass in 3, package check, staged Kimi (2 attempts, a 3rd only if needed), log.
Runs the hang watchdog while Kimi runs and stops it at the end.

    python3 ergo_butterstick_r2.py
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from finish_night import BUTTERSTICK_R1, TASKS, add, decide, edit_once, record  # noqa: E402
from night_loop import Budget, LOGS, REPO, TOOLS, log, regrade_no_results, run, run_id_in, tally  # noqa: E402
from butterstick_r1_attempt5 import drop_unsettled_rows  # noqa: E402

BUDGET_USD = 10.0
BUDGET_START_STAMP = "20261209-070600"      # the 5th attempt's start
ROUND1_RUNS = ["20261209-031522-train", "20261209-050755-train", "20261209-061922-train"]
FIFTH_VOID_RUN = "20261209-070620-train"       # pod lost (HTTP 503) at 07:14; resumed, never restarted
FIFTH_TAG = "learn_butterstick_learn_1_r1_kimi_a5_resume"
ATTEMPT_CAP_USD = 8.25
WAIT_POLL_S = 60
BUNDLE = f"tasks/_ergo_night/{BUTTERSTICK_R1['folder']}/task_bundle"


def resume_fifth_attempt():
    """Resume the void 5th attempt from its checkpoint (or wait for a resume already running); returns the run id
    holding its grade."""
    while subprocess.run(["pgrep", "-f", f"kimi_x3.sh .* {FIFTH_TAG} "], capture_output=True).stdout.strip():
        time.sleep(WAIT_POLL_S)
    if os.path.exists(f"{LOGS}/{FIFTH_TAG}.out"):
        run_id = run_id_in(f"{LOGS}/{FIFTH_TAG}.out")
        regrade_no_results(BUNDLE, run_id)
        return run_id
    rollouts = f"runs/{FIFTH_VOID_RUN}/tasks/{FIFTH_VOID_RUN}-t000/rollouts"
    log(f"{FIFTH_TAG}: resuming round 1's 5th attempt")
    run(f"bash {LOGS}/kimi_x3.sh {BUNDLE} {FIFTH_TAG} 'Kimi K3.1 Pro high x1, 80 turns (attempt 5, resume)'",
        {"KIMI_TURNS": "80", "KIMI_K": "1", "KIMI_RUN_CAP": f"{ATTEMPT_CAP_USD}",
         "KIMI_EXTRA": f"--set RESUME_FROM={rollouts}"})
    run_id = run_id_in(f"{LOGS}/{FIFTH_TAG}.out")
    regrade_no_results(BUNDLE, run_id)
    return run_id


def log_round_one(task):
    measured = task["measured"]
    log(f"BUTTERSTICK-LEARN-1 r1: Kimi {measured[1]}/{measured[2]} -> {decide(*measured[1:3])} (runs {', '.join(measured[0])})")
    drop_unsettled_rows()
    record("BUTTERSTICK-LEARN-1", task, "r1", task["folder"], task["author"], task["prior"])


def main():
    budget = Budget(BUDGET_USD, breaker=False)
    budget.start_stamp = BUDGET_START_STAMP
    watchdog = subprocess.Popen([sys.executable, "-u", f"{TOOLS}/hang_watchdog.py"], cwd=REPO,
                                stdout=open(f"{LOGS}/hang_watchdog3.out", "w"), stderr=subprocess.STDOUT)
    try:
        run_round(budget)
    finally:
        watchdog.terminate()
    log(f"ergo r2: done, ${budget.spent():.2f} of ${BUDGET_USD} spent; hang watchdog stopped")


def run_round(budget):
    fifth_run = resume_fifth_attempt()
    measured = ([], 0, 0, [])
    for run_id in ROUND1_RUNS + [fifth_run]:
        measured = add(measured, (run_id, *tally(run_id)))
    task = TASKS["BUTTERSTICK-LEARN-1"]
    task.update(BUTTERSTICK_R1, turns=80, measured=measured, result=decide(*measured[1:3]))
    log_round_one(task)
    if task["result"] == "learnable":       # user: the Ergo round only if round 1 is not learnable
        log("ergo r2: round 1 is learnable; no Ergo round")
        return
    if task["result"] == "continue":
        task["result"] = "too easy" if measured[1] * 3 > measured[2] else "too hard"
    log(f"ergo r2: BUTTERSTICK-LEARN-1 r1 at {measured[1]}/{measured[2]}; one Ergo round ({task['result']}), "
        f"${budget.spent():.2f} of ${BUDGET_USD} spent")
    edit_once("BUTTERSTICK-LEARN-1", task, budget)


if __name__ == "__main__":
    main()
