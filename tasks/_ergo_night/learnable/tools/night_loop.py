"""Unattended learnability night (user, 12-08): Ergo on its own tries to leave two tasks that Kimi K3.1 Pro passes 1-2
of 3, within one dollar budget for the night.

Each task is a track. A round on a track is:
  1. Ergo summarizes and diagnoses Kimi's attempts on the current version (reasoning, commands, grades), and the
     summary is filed in docs/learnable/summaries/ for every later round;
  2. Ergo changes the task (one lever, easing after 0/3, hardening after 3/3), working from the summaries;
  3. the hand-in is packaged and checked: gold passes, the starter fails;
  4. Kimi x3 measures it. Attempts whose grader printed no result are regraded twice on fresh pods; other void
     attempts are resumed once. The round is logged in the strategies file.
A new task starts with Ergo authoring it, then an Astra run sets Kimi's turn limit (2x Astra's replies, at most 80).
A track stops when the task is learnable, after MAX_FIX_ROUNDS edits, or when the next step could pass the budget.
Kimi jobs run one at a time; Ergo and Astra steps run alongside.

    python3 night_loop.py BUDGET_USD
"""
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time

REPO = os.path.expanduser("~/ee-rlvr-project")
NIGHT = f"{REPO}/tasks/_ergo_night"
TOOLS = f"{NIGHT}/learnable/tools"
SCRATCH = "/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad"
LOGS = f"{SCRATCH}/exp/learnable"
NIGHT_LOG = f"{LOGS}/night.log"
STRATEGIES = f"{REPO}/docs/learnable/kimi_learnable_strategies.md"
SUMMARIES = f"{REPO}/docs/learnable/summaries"
PYTHON = f"{REPO}/.venv/bin/python"

MAX_FIX_ROUNDS = 2                  # user: "let it try 1-2 times to fix it"
KIMI_TURN_CAP = 80                  # Kimi's limit is 2x Astra's replies, at most this
ASTRA_TURN_FACTOR = 2
ERGO_BUDGET_USD = {"summary": "1.5", "edit": "3", "new": "4"}
# Planned cost of each step, used to decide whether it still fits the night's budget (from 12-08's runs).
EXPECTED_USD = {"summary": 0.6, "edit": 0.8, "new": 2.0, "kimi": 6.0}
NO_RESULT_PREFIX = "oracle produced no result"
REGRADE_REPEATS = "2"
ASTRA_PORT = "8793"
ASTRA_ENV_TEMPLATE = f"{NIGHT}/learn_cynthion_new/env_astra_160.md"
ASTRA_LIMITS = ["16.50", "160", "600000", "14400"]     # cost cap, replies, output tokens, seconds (as on 12-08)

kimi_lock = threading.Lock()
log_lock = threading.Lock()


def log(text):
    """One line to the night log (and stdout)."""
    line = f"{time.strftime('%H:%M')} {text}"
    with log_lock:
        open(NIGHT_LOG, "a").write(line + "\n")
        print(line, flush=True)


# ---------- budget ----------

BREAKER_PROMPT_MARKS = ("frontier models fail", "Summarize frontier models' attempts")   # the breaker phase's Ergo runs


def is_breaker_run(run_dir):
    """Whether the run is one of the breaker phase's Ergo runs (its own $5, apart from the Kimi night's $20)."""
    prompts = glob.glob(f"{run_dir}/tasks/*/bundle/task_prompt.md")
    head = open(prompts[0]).read(400) if prompts else ""
    return any(mark in head for mark in BREAKER_PROMPT_MARKS)


def attempt_identity(rollout):
    """Resumed and kept attempts copy their earlier trace, so the first turn's time names one attempt across runs."""
    trace = rollout.get("trace") or []
    return (rollout.get("model"), rollout.get("idx"), trace[0].get("t")) if trace and trace[0].get("t") else None


def spend_since(start_stamp, breaker=None):
    """Dollars spent by runs started after start_stamp (YYYYmmdd-HHMMSS). Each attempt counts once at its largest
    cost (a resume run repeats the cost carried over from the run it resumed); a run's judge calls come from its
    status total. breaker=True counts only the breaker phase's runs, False only the others. Astra is not counted."""
    attempt_cost, other_cost = {}, 0.0
    for run_dir in sorted(glob.glob(f"{REPO}/runs/2*-train")):
        if os.path.basename(run_dir)[:15] < start_stamp:
            continue
        if breaker is not None and is_breaker_run(run_dir) != breaker:
            continue
        rollouts = [json.load(open(path)) for path in glob.glob(f"{run_dir}/tasks/*/rollouts/*.json")]
        rollout_total = sum(rollout.get("cost_usd") or 0 for rollout in rollouts)
        status_total = sum(json.load(open(path)).get("cost_usd") or 0 for path in glob.glob(f"{run_dir}/tasks/*/status.json"))
        for index, rollout in enumerate(rollouts):
            key = attempt_identity(rollout) or (run_dir, index)
            attempt_cost[key] = max(attempt_cost.get(key, 0), rollout.get("cost_usd") or 0)
        other_cost += max(status_total - rollout_total, 0)
    return sum(attempt_cost.values()) + other_cost


class Budget:
    def __init__(self, limit_usd, breaker=None):
        self.limit_usd, self.start_stamp, self.breaker = limit_usd, time.strftime("%Y%m%d-%H%M%S"), breaker

    def spent(self):
        return spend_since(self.start_stamp, self.breaker)

    def allows(self, step):
        spent = self.spent()
        if spent + EXPECTED_USD[step] > self.limit_usd:
            log(f"budget: ${spent:.2f} spent, {step} (~${EXPECTED_USD[step]}) would pass ${self.limit_usd}; stopping")
            return False
        return True


# ---------- steps ----------

def run(command, env_extra=None):
    """Run a shell command from the repository root; returns its stdout+stderr."""
    env = dict(os.environ, **(env_extra or {}))
    result = subprocess.run(command, shell=True, cwd=REPO, env=env, capture_output=True, text=True)
    return result.stdout + result.stderr


def run_id_in(out_path):
    match = re.search(r"run (\d+-\d+-train)", open(out_path).read()) if os.path.exists(out_path) else None
    return match.group(1) if match else None


def ergo(folder, budget_usd):
    """Ergo on tasks/_ergo_night/<folder>/bundle; returns (run_id, rollout) or (None, None)."""
    run(f"bash {TOOLS}/ergo_round.sh {folder} {budget_usd}")
    run_id = run_id_in(f"{LOGS}/{folder}.ergo.out")
    paths = glob.glob(f"{REPO}/runs/{run_id}/tasks/*/rollouts/ergo*.json") if run_id else []
    if not paths:
        log(f"{folder}: Ergo produced no rollout")
        return None, None
    rollout = json.load(open(paths[0]))
    log(f"{folder}: Ergo run {run_id}, {rollout.get('turns')} turns, ${rollout.get('cost_usd') or 0:.2f}")
    return run_id, rollout


def summarize(code, label, run_specs, prompt_path):
    """Step 1: Ergo summarizes the attempts in run_specs [(run_id, [rollout names])]; files the summary."""
    folder = f"summary_{code.lower().replace('-', '_')}_{label.lower()}"
    specs = [f"{label}{chr(ord('a') + i) if i else ''}={run_id}:{','.join(names)}@{prompt_path}"
             for i, (run_id, names) in enumerate(run_specs)]
    print(run(f"python3 {TOOLS}/make_summary_bundle.py {folder} {code} " + " ".join(specs))[-300:])
    _, rollout = ergo(folder, ERGO_BUDGET_USD["summary"])
    files = (rollout or {}).get("final_files") or {}
    for name in ("RUN_SUMMARIES", "LEVER_ANALYSIS"):
        text = files.get(f"summaries/{name}.md", "")
        if len(text) > 200:
            open(f"{SUMMARIES}/{code}_{label}_{name}.md", "w").write(text)
    log(f"{code} {label}: summary filed ({len(files.get('summaries/RUN_SUMMARIES.md', ''))} chars)")


def package(folder, run_id):
    """Step 3: build the bundle, grade gold and the starter; returns True when gold passes and the starter fails."""
    output = run(f"{PYTHON} {TOOLS}/package_handin.py {folder} {run_id}")
    open(f"{LOGS}/{folder}_package.out", "w").write(output)
    is_ok = "gold: passed=True" in output and "starter: passed=False" in output
    log(f"{folder}: package {'ok (gold pass, starter fail)' if is_ok else 'FAILED: ' + output[-300:]}")
    return is_ok


def file_strategy_report(code, round_label, folder, run_id, rollout):
    """Copy the author's LEARNABLE_STRATEGY.md into the strategies file, newest first."""
    report_path = f"{NIGHT}/{folder}/handin/pcb_task/LEARNABLE_STRATEGY.md"
    if not os.path.exists(report_path):
        return
    heading = (f"### {code} {round_label} (Ergo, run {run_id}, {rollout.get('turns')} turns, "
               f"${rollout.get('cost_usd') or 0:.2f}; night loop)")
    text = open(STRATEGIES).read()
    anchor = text.index("## Author strategy reports")
    insert_at = text.index("\n", anchor) + 1
    text = text[:insert_at] + "\n" + heading + "\n" + open(report_path).read().strip() + "\n" + text[insert_at:]
    open(STRATEGIES, "w").write(text)


def levers_of(folder):
    """The first line under `## Levers` in the author's report, for the log rows."""
    report_path = f"{NIGHT}/{folder}/handin/pcb_task/LEARNABLE_STRATEGY.md"
    if not os.path.exists(report_path):
        return "?"
    match = re.search(r"## Levers\s*\n(.+)", open(report_path).read())
    return match.group(1).strip()[:300].replace("|", "/") if match else "?"


def kimi_rollouts(run_id):
    return sorted(glob.glob(f"{REPO}/runs/{run_id}/tasks/*/rollouts/kimi*.json"))


def regrade_no_results(bundle, run_id):
    """Attempts whose grader printed no result: regrade twice on fresh pods and store the agreed grade."""
    for path in kimi_rollouts(run_id):
        rollout = json.load(open(path))
        if str(rollout.get("failure") or "").startswith(NO_RESULT_PREFIX):
            output = run(f"{PYTHON} {LOGS}/regrade_rollout.py {bundle} {path} {REGRADE_REPEATS} --write")
            log(f"regrade {run_id}/{os.path.basename(path)}: {output.strip().splitlines()[-1][:120] if output.strip() else '?'}")


def tally(run_id):
    """(passes, graded attempts, failing check names of each fail)."""
    passes, graded, fails = 0, 0, []
    for path in kimi_rollouts(run_id):
        rollout = json.load(open(path))
        if not (rollout.get("grade") or {}).get("checks"):
            continue
        graded += 1
        if rollout.get("passed"):
            passes += 1
        else:
            fails.append([c["name"] for c in rollout["grade"]["checks"] if not c.get("passed")][:6])
    return passes, graded, fails


def kimi(bundle, tag, turns, budget):
    """Step 4: Kimi x3 (one job at a time), regrade no-result attempts, resume other voids once; returns
    (run_id, passes, graded, fails) or None when the budget does not allow it."""
    with kimi_lock:
        if not budget.allows("kimi"):
            return None
        cap = f"{max(budget.limit_usd - budget.spent(), 1):.2f}"      # safety only; attempts stop at $8.25 each
        env = {"KIMI_TURNS": str(turns), "KIMI_RUN_CAP": cap}
        log(f"{tag}: Kimi x3 at {turns} turns on {bundle}")
        run(f"bash {LOGS}/kimi_x3.sh {bundle} {tag} 'Kimi K3.1 Pro high x3, {turns} turns (night loop)'", env)
        run_id = run_id_in(f"{LOGS}/{tag}.out")
        if not run_id:
            log(f"{tag}: Kimi job did not start")
            return None
        regrade_no_results(bundle, run_id)
        passes, graded, fails = tally(run_id)
        if graded < 3 and kimi_rollouts(run_id) and budget.allows("summary"):
            rollouts = os.path.dirname(kimi_rollouts(run_id)[0])
            env["KIMI_EXTRA"] = f"--set RESUME_FROM={os.path.relpath(rollouts, REPO)}"
            log(f"{tag}: {graded}/3 graded, resuming the void attempts")
            run(f"bash {LOGS}/kimi_x3.sh {bundle} {tag}_resume 'Kimi K3.1 Pro high x3, {turns} turns (night loop, resume)'", env)
            run_id = run_id_in(f"{LOGS}/{tag}_resume.out") or run_id
            regrade_no_results(bundle, run_id)
            passes, graded, fails = tally(run_id)
    log(f"{tag}: Kimi {passes}/{graded} (run {run_id}); fails: {fails}")
    return run_id, passes, graded, fails


def verdict(passes, graded):
    if graded >= 3:
        return "learnable" if 1 <= passes <= 2 else ("too hard" if passes == 0 else "too easy")
    if graded == 2 and passes == 1:
        return "learnable"
    return "inconclusive"


def log_round(code, round_label, levers, author_cost, measured, turns, prior_result):
    """One row in the round log and one in the lever history."""
    run_id, passes, graded, fails = measured
    result = verdict(passes, graded)
    text = open(STRATEGIES).read()
    round_row = (f"| {round_label} (night) | {code} | {levers} | {author_cost} | **{passes}/{graded}** at {turns} turns "
                 f"(run {run_id}) | {'; '.join(', '.join(f) for f in fails) or '-'} | {result} | night loop, automatic row |")
    history_row = (f"| {time.strftime('%m-%d')} | {code} {round_label} | {levers} | see Levers | {prior_result} -> "
                   f"{passes}/{graded} | {result} | night loop, automatic row |")
    for heading, row in (("## Round log", round_row), ("## Lever history", history_row)):
        start = text.index(heading)
        table_end = text.index("\n\n", start)
        text = text[:table_end] + "\n" + row + text[table_end:]
    open(STRATEGIES, "w").write(text)
    return result


# ---------- tracks ----------

def astra_turns(code, bundle):
    """Astra on the new task (ChatGPT plan); returns its reply count when it passes, else None."""
    meta = json.load(open(f"{bundle}/meta.json"))
    board_files = [name for name in meta["submission_files"]]
    env_text = open(ASTRA_ENV_TEMPLATE).read()
    env_text = re.sub(r"\(`/sandbox/workspace`: [^)]*\(untouched copies\),\n  `LICENSE`\)",
                      "(`/sandbox/workspace`: " + ", ".join(f"`{name}`" for name in board_files) +
                      ", `starter/` (untouched copies),\n  `LICENSE`)", env_text)
    env_text = re.sub(r"The deliverable is `/sandbox/workspace/.*?next to it\.",
                      f"The deliverable is `/sandbox/workspace/{board_files[0]}` in the container, with "
                      + ", ".join(f"`{name}`" for name in board_files[1:]) + " next to it.", env_text, flags=re.S)
    env_path = f"{os.path.dirname(bundle)}/env_astra_160.md"
    open(env_path, "w").write(env_text)
    tag = f"astra_{code.lower().replace('-', '_')}"
    env = {"OUTSIDE_HELPERS_DIR": SCRATCH, "OUTSIDE_RUNS_DIR": f"{LOGS}/astra_runs"}
    output = run(f"bash scripts/outside_run_codex.sh {os.path.relpath(bundle, REPO)} {ASTRA_PORT} {tag} "
                 + " ".join(ASTRA_LIMITS) + f" {env_path}", env)
    open(f"{LOGS}/{tag}.out", "w").write(output)
    turns_match = re.search(r"'turns': (\d+)", output)
    has_passed = "GRADE passed = True" in output
    log(f"{code}: Astra {'PASS' if has_passed else 'FAIL'} in {turns_match.group(1) if turns_match else '?'} turns")
    return int(turns_match.group(1)) if (has_passed and turns_match) else None


def improve(code, folder, measured, turns, budget, prior_result):
    """Rounds of summarize -> edit -> package -> Kimi until learnable or MAX_FIX_ROUNDS edits."""
    for fix_round in range(1, MAX_FIX_ROUNDS + 1):
        run_id, passes, graded, _ = measured
        result = verdict(passes, graded)
        if result in ("learnable", "inconclusive"):
            return result
        direction = "ease" if result == "too hard" else "harden"
        round_number = int(re.search(r"_r(\d+)$", folder).group(1)) + 1 if re.search(r"_r(\d+)$", folder) else 1
        if not (budget.allows("summary") and budget.allows("edit")):
            return result
        names = [os.path.basename(path)[:-5] for path in kimi_rollouts(run_id)
                 if (json.load(open(path)).get("grade") or {}).get("checks")]
        summarize(code, f"R{round_number - 1}", [(run_id, names)], f"tasks/_ergo_night/{folder}/task_bundle/task_prompt.md")
        print(run(f"python3 {TOOLS}/make_learn_bundle.py {folder} {code} {round_number} {run_id} "
                  f"{ERGO_BUDGET_USD['edit']} {direction}")[-200:])
        new_folder = f"learn_{code.lower().replace('-', '_')}_r{round_number}"
        edit_run, rollout = ergo(new_folder, ERGO_BUDGET_USD["edit"])
        if not edit_run or not package(new_folder, edit_run):
            log(f"{code} r{round_number}: edit not usable; stopping this track")
            return result
        file_strategy_report(code, f"round {round_number}", new_folder, edit_run, rollout)
        measured = kimi(f"tasks/_ergo_night/{new_folder}/task_bundle", f"{new_folder}_kimi", turns, budget)
        if not measured:
            return result
        log_round(code, f"r{round_number}", levers_of(new_folder), f"${rollout.get('cost_usd') or 0:.2f} / {rollout.get('turns')}",
                  measured, turns, f"{passes}/{graded}")
        folder = new_folder
    return verdict(measured[1], measured[2])


def track_cynthion(budget):
    """CYNTHION-LEARN-1: round 1 measured 4/5 (too easy). Summarize all five attempts, then harden."""
    code, folder, turns = "CYNTHION-LEARN-1", "learn_cynthion_learn_1_r1", 66
    runs_r1 = [("20261208-225322-train", ["kimi_0", "kimi_1", "kimi_2"]), ("20261208-230623-train", ["kimi_0"]),
               ("20261208-230804-train", ["kimi_0"])]
    if not (budget.allows("summary") and budget.allows("edit")):
        return "budget"
    summarize(code, "R1", runs_r1, f"tasks/_ergo_night/{folder}/task_bundle/task_prompt.md")
    print(run(f"python3 {TOOLS}/make_learn_bundle.py {folder} {code} 2 {','.join(r for r, _ in runs_r1)} "
              f"{ERGO_BUDGET_USD['edit']} harden")[-200:])
    edit_run, rollout = ergo("learn_cynthion_learn_1_r2", ERGO_BUDGET_USD["edit"])
    if not edit_run or not package("learn_cynthion_learn_1_r2", edit_run):
        return "edit failed"
    file_strategy_report(code, "round 2", "learn_cynthion_learn_1_r2", edit_run, rollout)
    measured = kimi("tasks/_ergo_night/learn_cynthion_learn_1_r2/task_bundle", "cynthion_r2_kimi", turns, budget)
    if not measured:
        return "budget"
    log_round(code, "r2", levers_of("learn_cynthion_learn_1_r2"), f"${rollout.get('cost_usd') or 0:.2f} / {rollout.get('turns')}",
              measured, turns, "4/5")
    return improve(code, "learn_cynthion_learn_1_r2", measured, turns, budget, "4/5") if verdict(*measured[1:3]) != "learnable" else "learnable"


def track_new(budget, code="BUTTERSTICK-LEARN-1", design="butterstick_base", folder="learn_butterstick_new"):
    """A new task on another open design: Ergo authors it, Astra sets the turn limit, Kimi measures, then fixes."""
    if not budget.allows("new"):
        return "budget"
    print(run(f"python3 {TOOLS}/make_new_task_bundle.py {folder} {code} {design} {ERGO_BUDGET_USD['new']}")[-200:])
    author_run, rollout = ergo(folder, ERGO_BUDGET_USD["new"])
    if not author_run or not package(folder, author_run):
        return "authoring failed"
    file_strategy_report(code, "new task", folder, author_run, rollout)
    astra = astra_turns(code, f"{NIGHT}/{folder}/task_bundle")
    if astra is None:
        return "Astra failed: task needs a fairness look before Kimi"
    turns = min(KIMI_TURN_CAP, ASTRA_TURN_FACTOR * astra)
    measured = kimi(f"tasks/_ergo_night/{folder}/task_bundle", f"{folder}_kimi", turns, budget)
    if not measured:
        return "budget"
    log_round(code, "r0", levers_of(folder), f"${rollout.get('cost_usd') or 0:.2f} / {rollout.get('turns')}",
              measured, turns, "new")
    return improve(code, folder, measured, turns, budget, "new")


def run_track(name, track, budget, results):
    """Run one track; an exception ends only that track and is logged."""
    try:
        results[name] = track(budget)
    except Exception as e:  # noqa: BLE001 - an unattended night must log and carry on with the other track
        results[name] = f"error: {e!r}"
        log(f"{name}: track stopped by {e!r}")
    log(f"{name}: track finished: {results[name]}")


def main():
    budget = Budget(float(sys.argv[1]))
    log(f"night loop start: budget ${budget.limit_usd}, runs from {budget.start_stamp}")
    results = {}
    tracks = {"CYNTHION-LEARN-1": track_cynthion, "BUTTERSTICK-LEARN-1": track_new}
    threads = [threading.Thread(target=run_track, args=(name, track, budget, results)) for name, track in tracks.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    log(f"night loop done: {results}; spent ${budget.spent():.2f}")


if __name__ == "__main__":
    main()
