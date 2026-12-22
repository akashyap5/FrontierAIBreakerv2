"""Tonight's Kimi work until the night's $20 is used (user, 12-09 ~01:00): as many learnable tasks as possible.

Learnable (user): 1 pass in 3. A task at 2 of 3 gets single extra attempts until 2 of 4 or 3 of 5 (learnable) or
4 of 5 (too easy). 0 of 3 is too hard (ease), 3 of 3 too easy (harden). New measurements start with two attempts;
2 of 2 is too easy. Void attempts are resumed (kimi_x3.sh), never restarted.

Steps: resume CYNTHION-LEARN-1 round 2's void attempt now and settle it; settle BUTTERSTICK-LEARN-1 when its job ends;
then, while the budget allows, edit an open task (at most MAX_EDITS per task, one lever, aimed at 1 in 3) or author a
new task from NEW_TASKS.

    python3 finish_night.py --part-of night_loop.py
(the argument keeps the breaker phase, which waits for "night_loop.py" processes, waiting for this one too)
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import night_loop  # noqa: E402
from night_loop import (ERGO_BUDGET_USD, LOGS, REPO, TOOLS, Budget, ergo, file_strategy_report, kimi_rollouts,  # noqa: E402
                        levers_of, log, log_round, package, regrade_no_results, run, run_id_in, spend_since,
                        summarize, tally)

NIGHT_BUDGET_USD = 20.0
NIGHT_START_STAMP = "20261208-235032"
WAIT_POLL_S = 60
MAX_EDITS = 2                                  # user: "let it try 1-2 times to fix it"
MAX_ATTEMPTS = 5
night_loop.EXPECTED_USD.update({"kimi_pair": 4.0, "kimi_one": 2.0})
NEW_TASKS = [   # (code, design entry in make_new_task_bundle.DESIGNS, folder, Kimi turns)
    ("KINTEX-LEARN-2", "learn_kintex_pcie_tx0_r1", "learn_kintex_new", 74),     # 2x Astra's 37 on the Kintex lane
    ("CYNTHION-LEARN-2", "cynthion_second", "learn_cynthion2_new", 66),         # 2x Astra's 33 on CYNTHION-LEARN-1
    ("BUTTERSTICK-LEARN-2", "butterstick_second", "learn_butterstick2_new", 80),
]
CYNTHION_R2_RUN = "20261208-235849-train"
TASKS = {
    "CYNTHION-LEARN-1": {"folder": "learn_cynthion_learn_1_r2", "turns": 66, "edits": 0, "round": "r2",
                         "prior": "4/5", "author": "$0.21 / 20"},
    "BUTTERSTICK-LEARN-1": {"folder": "learn_butterstick_new", "turns": 80, "edits": 0, "round": "r0",
                            "prior": "new", "author": "$1.38 / 85", "tag": "learn_butterstick_new_kimi"},
}
tasks_lock = threading.Lock()


class NightBudget(Budget):
    """The night's $20: every run since the night started except the breaker phase's Ergo runs."""

    def __init__(self, limit_usd):
        super().__init__(limit_usd, breaker=False)


def decide(passes, graded):
    """learnable / too easy / too hard / continue (one more attempt)."""
    if graded < 2:
        return "continue"
    if graded == 2:
        return "too easy" if passes == 2 else "continue"
    if passes == 0:
        return "too hard"
    if graded == 3:
        return {1: "learnable", 2: "continue"}.get(passes, "too easy")
    if graded == 4:
        return "learnable" if passes <= 2 else ("continue" if passes == 3 else "too easy")
    return "learnable" if passes <= 3 else "too easy"


def graded_names(run_id):
    return [os.path.basename(path)[:-5] for path in kimi_rollouts(run_id)
            if (json.load(open(path)).get("grade") or {}).get("checks")]


def kimi_job(bundle, tag, turns, attempts, budget, extra=""):
    """One kimi_x3.sh job; returns (run_id, passes, graded, fails) after regrading no-result attempts, or None."""
    cap = f"{max(budget.limit_usd - budget.spent(), 1):.2f}"
    log(f"{tag}: Kimi x{attempts} at {turns} turns{' (resume)' if extra else ''}")
    run(f"bash {LOGS}/kimi_x3.sh {bundle} {tag} 'Kimi K3.1 Pro high x{attempts}, {turns} turns (night, staged)'",
        {"KIMI_TURNS": str(turns), "KIMI_RUN_CAP": cap, "KIMI_K": str(attempts), "KIMI_EXTRA": extra})
    run_id = run_id_in(f"{LOGS}/{tag}.out")
    if not run_id:
        return None
    regrade_no_results(bundle, run_id)
    return (run_id, *tally(run_id))


def add(measured, job):
    runs, passes, graded, fails = measured
    return runs + [job[0]], passes + job[1], graded + job[2], fails + job[3]


def settle(code, task, budget):
    """Add single attempts while the decision is 'continue' (at most MAX_ATTEMPTS graded); returns the decision."""
    bundle = f"tasks/_ergo_night/{task['folder']}/task_bundle"
    while decide(*task["measured"][1:3]) == "continue" and task["measured"][2] < MAX_ATTEMPTS:
        if not budget.allows("kimi_one"):
            break
        job = kimi_job(bundle, f"{task['folder']}_kimi_a{task['measured'][2] + 1}", task["turns"], 1, budget)
        if not job or job[2] == 0:
            log(f"{code}: extra attempt produced no grade; stopping here")
            break
        task["measured"] = add(task["measured"], job)
    result = decide(*task["measured"][1:3])
    log(f"{code}: Kimi {task['measured'][1]}/{task['measured'][2]} -> {result} (runs {', '.join(task['measured'][0])})")
    return result


def record(code, task, round_label, folder, author, prior):
    runs, passes, graded, fails = task["measured"]
    log_round(code, round_label, levers_of(folder), author, ("+".join(runs), passes, graded, fails), task["turns"], prior)


def launcher_running(tag):
    return bool(subprocess.run(["pgrep", "-f", f"kimi_x3.sh .* {tag} "], capture_output=True).stdout.strip())


def wait_for_launcher(tag, bundle):
    """Wait for an already running kimi_x3.sh job (started by an earlier controller); returns its tally or None."""
    while launcher_running(tag):
        time.sleep(WAIT_POLL_S)
    run_id = run_id_in(f"{LOGS}/{tag}.out")
    if not run_id:
        return None
    regrade_no_results(bundle, run_id)
    return (run_id, *tally(run_id))


def settle_cynthion(budget):
    """Resume round 2's void attempt (pod lost at turn 15), then settle and log."""
    task = TASKS["CYNTHION-LEARN-1"]
    rollouts = f"runs/{CYNTHION_R2_RUN}/tasks/{CYNTHION_R2_RUN}-t000/rollouts"
    bundle = f"tasks/_ergo_night/{task['folder']}/task_bundle"
    job = wait_for_launcher("cynthion_r2_resume", bundle) if launcher_running("cynthion_r2_resume") else kimi_job(f"tasks/_ergo_night/{task['folder']}/task_bundle", "cynthion_r2_resume", task["turns"], 3, budget,
                   f"--set RESUME_FROM={rollouts}")
    task["measured"] = ([job[0]], *job[1:]) if job else ([CYNTHION_R2_RUN], *tally(CYNTHION_R2_RUN))
    task["result"] = settle("CYNTHION-LEARN-1", task, budget)
    record("CYNTHION-LEARN-1", task, task["round"], task["folder"], task["author"], task["prior"])


def settle_butterstick(budget):
    """Wait for round 0's job (its launcher resumes voids), then settle and log."""
    task = TASKS["BUTTERSTICK-LEARN-1"]
    while subprocess.run(["pgrep", "-f", f"kimi_x3.sh .* {task['tag']} "], capture_output=True).stdout.strip():
        time.sleep(WAIT_POLL_S)
    run_id = run_id_in(f"{LOGS}/{task['tag']}.out")
    bundle = f"tasks/_ergo_night/{task['folder']}/task_bundle"
    regrade_no_results(bundle, run_id)
    passes, graded, fails = tally(run_id)
    if graded < 3:      # the job was stopped (hung attempt): resume it, never restart
        rollouts = f"runs/{run_id}/tasks/{run_id}-t000/rollouts"
        resume_tag = "learn_butterstick_new_resume"
        job = (wait_for_launcher(resume_tag, bundle) if launcher_running(resume_tag) else
               kimi_job(bundle, resume_tag, task["turns"], 3, budget, f"--set RESUME_FROM={rollouts}"))
        run_id, passes, graded, fails = job or (run_id, passes, graded, fails)
    task["measured"] = ([run_id], passes, graded, fails)
    task["result"] = settle("BUTTERSTICK-LEARN-1", task, budget)
    record("BUTTERSTICK-LEARN-1", task, task["round"], task["folder"], task["author"], task["prior"])


def measure_new_version(code, task, folder, budget):
    """Two attempts, then settle."""
    job = kimi_job(f"tasks/_ergo_night/{folder}/task_bundle", f"{folder}_kimi", task["turns"], 2, budget)
    if not job:
        return False
    task["measured"] = ([job[0]], *job[1:])
    task["result"] = settle(code, task, budget)
    return True


def edit_once(code, task, budget):
    """One Ergo round on the task's current version (one lever, aimed at 1 in 3), then measure."""
    runs, passes, graded, _ = task["measured"]
    direction = "ease" if task["result"] == "too hard" else "harden"
    folder = task["folder"]
    suffix = re.search(r"_r(\d+)$", folder)
    next_round = int(suffix.group(1)) + 1 if suffix else 1
    run_specs = [(run_id, graded_names(run_id)) for run_id in runs]
    summarize(code, f"R{next_round - 1}", [(run_id, names) for run_id, names in run_specs if names],
              f"tasks/_ergo_night/{folder}/task_bundle/task_prompt.md")
    if not os.path.exists(f"{night_loop.SUMMARIES}/{code}_R{next_round - 1}_RUN_SUMMARIES.md"):
        log(f"{code} r{next_round}: no summary came back; round stopped")
        return
    print(run(f"python3 {TOOLS}/make_learn_bundle.py {folder} {code} {next_round} {','.join(runs)} "
              f"{ERGO_BUDGET_USD['edit']} {direction}")[-200:])
    new_folder = f"learn_{code.lower().replace('-', '_')}_r{next_round}"
    task["edits"] += 1
    edit_run, rollout = ergo(new_folder, ERGO_BUDGET_USD["edit"])
    if not edit_run or not package(new_folder, edit_run):
        log(f"{code} r{next_round}: edit not usable")
        return
    file_strategy_report(code, f"round {next_round}", new_folder, edit_run, rollout)
    task["folder"] = new_folder      # before measuring: extra attempts must run on the new version
    if measure_new_version(code, task, new_folder, budget):
        record(code, task, f"r{next_round}", new_folder, f"${rollout.get('cost_usd') or 0:.2f} / {rollout.get('turns')}",
               f"{passes}/{graded}")


def new_task(code, design, folder, turns, budget):
    """Author a new task, package it and measure it; returns its record or None."""
    print(run(f"python3 {TOOLS}/make_new_task_bundle.py {folder} {code} {design} {ERGO_BUDGET_USD['new']}")[-200:])
    author_run, rollout = ergo(folder, ERGO_BUDGET_USD["new"])
    if not author_run or not package(folder, author_run):
        log(f"{code}: authoring not usable")
        return None
    file_strategy_report(code, "new task", folder, author_run, rollout)
    task = {"folder": folder, "turns": turns, "edits": 0}
    if not measure_new_version(code, task, folder, budget):
        return None
    record(code, task, "r0", folder, f"${rollout.get('cost_usd') or 0:.2f} / {rollout.get('turns')}", "new")
    return task


def next_step():
    open_codes = [code for code, task in TASKS.items() if task.get("result") in ("too easy", "too hard")
                  and task["edits"] < MAX_EDITS]
    if open_codes:
        return "edit", sorted(open_codes)[0]
    remaining = [spec for spec in NEW_TASKS if spec[0] not in TASKS]
    return ("new", remaining[0]) if remaining else (None, None)


def main():
    budget = NightBudget(NIGHT_BUDGET_USD)
    budget.start_stamp = NIGHT_START_STAMP
    if "--settled" in sys.argv:     # both measured and logged by the 00:55 controller (spend was double-counted there)
        load_settled(budget)
        log(f"finish: continuing after settling; ${budget.spent():.2f} of ${NIGHT_BUDGET_USD} spent")
    else:
        log(f"finish: 1-in-3 rule; resuming Cynthion r2's void; ${budget.spent():.2f} of ${NIGHT_BUDGET_USD} spent")
        settle_both(budget)
    continue_night(budget)


SETTLED_RUNS = {"CYNTHION-LEARN-1": "20261209-005516-train", "BUTTERSTICK-LEARN-1": "20261209-031522-train"}
# BUTTERSTICK-LEARN-1 round 1 (E5.2 by share, Ergo's "E5.4"): its first two attempts; round 0 was 3/3
BUTTERSTICK_R1 = {"folder": "learn_butterstick_learn_1_r1", "edits": 1, "round": "r1", "prior": "3/3",
                  "author": "$0.96 / 56"}


def load_settled(budget):
    """Rebuild state from finished runs; a measurement still at 'continue' gets its extra attempts and is logged."""
    TASKS["BUTTERSTICK-LEARN-1"].update(BUTTERSTICK_R1)
    for code, run_id in SETTLED_RUNS.items():
        task = TASKS[code]
        task["measured"] = ([run_id], *tally(run_id))
        task["result"] = decide(*task["measured"][1:3])
        if task["result"] == "continue":
            task["result"] = settle(code, task, budget)
            record(code, task, task["round"], task["folder"], task["author"], task["prior"])


def settle_both(budget):
    settlers = [threading.Thread(target=settle_cynthion, args=(budget,)),
                threading.Thread(target=settle_butterstick, args=(budget,))]
    for thread in settlers:
        thread.start()
    for thread in settlers:
        thread.join()


def continue_night(budget):
    while True:
        action, target = next_step()
        if action == "edit" and budget.allows("summary") and budget.allows("edit") and budget.allows("kimi_pair"):
            log(f"finish: edit {target} ({TASKS[target]['result']})")
            edit_once(target, TASKS[target], budget)
        elif action == "new" and budget.allows("new") and budget.allows("kimi_pair"):
            log(f"finish: new task {target[0]}")
            task = new_task(*target, budget)
            TASKS[target[0]] = task or {"result": "authoring failed", "edits": MAX_EDITS}
        else:
            break
    summary = {code: task.get("result") for code, task in TASKS.items()}
    log(f"finish: Kimi night done: {summary}; spent ${budget.spent():.2f} of ${NIGHT_BUDGET_USD}")


if __name__ == "__main__":
    main()
