"""ButterStick breaker phase (user, 12-08/09): after the Kimi learnability night ends, Ergo authors ButterStick variants
meant to fail Claude Opus 5.5 high and Gemini 4 Neon high (user 12-09: Opus and Neon only, no Fable runs), with $5 of
Ergo authoring.

  1. Ergo summarizes the five frontier attempts on BUTTERSTICK-SYZYGY2-TX (reasoning, commands, grades) and says
     what could break each model; filed in docs/learnable/breakers/summaries/.
  2. Per variant: Ergo authors it (one breaker lever), the hand-in is packaged (gold passes, starter fails), then
     Opus high (headless Claude Code, Claude plan) and Neon high (Antigravity, Google plan) each run once. A variant
     that fails both gets one Astra run (ChatGPT plan) as the fairness check.
  3. Each variant's report and results go into docs/learnable/breakers/butterstick_variants.md, which the next variant
     reads.
Only Ergo's OpenRouter spend counts against the budget; the solver runs are plan-funded.

    python3 breaker_phase.py BUDGET_USD
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import night_loop  # noqa: E402
from night_loop import LOGS, NIGHT, REPO, SCRATCH, TOOLS, Budget, ergo, log, package, run  # noqa: E402

NIGHT_LOOP_PROCESS = "night_loop.py"
WAIT_POLL_S = 60
BREAKER_DOCS = f"{REPO}/docs/learnable/breakers"
VARIANTS_LOG = f"{BREAKER_DOCS}/butterstick_variants.md"
SUMMARY_PROMPT = "docs/learnable/ERGO_BREAKER_SUMMARY_PROMPT.md"
BASE_TASK = "open_design_breaker"                       # BUTTERSTICK-SYZYGY2-TX: its env files and prompt
BASE_PROMPT = f"tasks/_ergo_night/{BASE_TASK}/task_bundle/task_prompt.md"
FRONTIER_ATTEMPTS = [("OPUS", "20261206-193533-outside-opus_high_butterstick", "opus_0"),
                     ("OPUSb", "20261206-210216-outside-opus_high_butterstick_r2", "opus_0"),
                     ("FABLE", "20261206-200219-outside-fable_high_butterstick", "fable_0"),
                     ("NEON", "20261208-121734-outside-neon_agy_butterstick", "neon_0"),
                     ("NEONb", "20261208-131353-outside-neon_agy_butterstick_r2", "neon_0")]
MAX_VARIANTS = 3
VARIANT_BUDGET_USD = "1.25"
SUMMARY_BUDGET_USD = "1.0"
night_loop.EXPECTED_USD.update({"variant": 1.25, "breaker_summary": 0.5})
CLAUDE_MODELS = {"opus": ("claude-opus-5-5", "8852")}     # user 12-09: Opus and Neon only
NEON_PORT = "8851"
ASTRA_PORT = "8854"
PLAN_LIMIT_MARK = "hit your usage limit"     # Codex refuses when the ChatGPT plan window is used up
BASE_SUBMISSION = ["ButterStick.kicad_pcb", "ButterStick.kicad_pro"]


def wait_for_night_loop():
    """Start only once the Kimi night loop process has ended."""
    while subprocess.run(["pgrep", "-f", NIGHT_LOOP_PROCESS], capture_output=True).stdout.strip():
        time.sleep(WAIT_POLL_S)
    log("breaker phase: night loop has ended, starting")


def summarize_frontier():
    """Step 1: Ergo summarizes the five frontier attempts; the files go to docs/learnable/breakers/summaries/."""
    rollout = finished_summary_rollout()
    if rollout is None:
        specs = [f"{label}={run_id}:{name}@{BASE_PROMPT}" for label, run_id, name in FRONTIER_ATTEMPTS]
        print(run(f"python3 {TOOLS}/make_summary_bundle.py summary_butterstick_frontier BUTTERSTICK-SYZYGY2-TX "
                  + " ".join(specs) + f" --prompt {SUMMARY_PROMPT}")[-300:])
        _, rollout = ergo("summary_butterstick_frontier", SUMMARY_BUDGET_USD)
    files = (rollout or {}).get("final_files") or {}
    for name in ("RUN_SUMMARIES", "LEVER_ANALYSIS"):
        text = files.get(f"summaries/{name}.md", "")
        if len(text) > 200:
            open(f"{BREAKER_DOCS}/summaries/BUTTERSTICK-SYZYGY2-TX_FRONTIER_{name}.md", "w").write(text)
    log(f"breaker summary filed ({len(files.get('summaries/RUN_SUMMARIES.md', ''))} chars)")


def finished_summary_rollout():
    """The summary job an earlier start of this phase already ran (12-09 00:39), if it finished; else None."""
    summary_runs = sorted(glob.glob(f"{REPO}/runs/*-train/tasks/*/rollouts/ergo*.json"))
    for path in reversed(summary_runs):
        rollout = __import__("json").load(open(path))
        if "summaries/RUN_SUMMARIES.md" in (rollout.get("final_files") or {}) and \
                "summarizes BUTTERSTICK-SYZYGY2-TX (frontier" in open(glob.glob(os.path.dirname(os.path.dirname(path)) + "/status.json")[0]).read():
            log("breaker summary: reusing the finished summary run " + path.split("/runs/")[1].split("/")[0])
            return rollout
    return None


def write_env_files(folder):
    """The solver environment notes of the base task, with a note when the variant hands in other files."""
    meta_path = f"{NIGHT}/{folder}/task_bundle/meta.json"
    submission = __import__("json").load(open(meta_path))["submission_files"]
    for name in ("env_claude.md", "env_neon.md"):
        text = open(f"{NIGHT}/{BASE_TASK}/{name}").read()
        if sorted(submission) != sorted(BASE_SUBMISSION):
            text += "\n- Hand in all of these files in `/sandbox/workspace`: " + ", ".join(f"`{n}`" for n in submission) + ".\n"
        open(f"{NIGHT}/{folder}/{name}", "w").write(text)


def outside_verdict(out_path):
    """(PASS/FAIL/VOID, failing check names) from an outside run's output."""
    text = open(out_path).read() if os.path.exists(out_path) else ""
    match = re.search(r"GRADE passed\s*=\s*(True|False)", text)
    if not match:
        return "VOID", []
    # agy runs print "name value False |", Claude runs "name value=... passed=False |"
    failing = re.findall(r"^\s+(\S+) \S+ (?:passed=)?False \|", text, re.M)
    return ("PASS" if match.group(1) == "True" else "FAIL"), failing[:6]


def run_frontier_models(folder, variant):
    """Opus high and Neon high once each, in parallel; returns {model: (verdict, failing checks)}."""
    tags = {model: f"brk_v{variant}_{model}_high" for model in ("opus", "neon")}
    commands = {model: f"bash {SCRATCH}/exp/run_one.sh {folder} {tags[model]} {name} {port}"
                for model, (name, port) in CLAUDE_MODELS.items()}
    commands["neon"] = f"bash {SCRATCH}/exp/neon_run.sh {folder} {tags['neon']} {NEON_PORT}"
    threads = [threading.Thread(target=run, args=(command,)) for command in commands.values()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    results = {model: outside_verdict(f"{SCRATCH}/exp/{tag}.out") for model, tag in tags.items()}
    log(f"variant {variant}: " + ", ".join(f"{model} {verdict} {checks}" for model, (verdict, checks) in results.items()))
    return results


def astra_check(folder, variant):
    """Astra once on a variant every frontier model failed: a pass shows the task can be done."""
    code = f"BUTTERSTICK-BRK-{variant}"
    night_loop.ASTRA_PORT = ASTRA_PORT
    turns = night_loop.astra_turns(code, f"{NIGHT}/{folder}/task_bundle")
    events_path = f"{LOGS}/astra_runs/astra_{code.lower().replace('-', '_')}/out/events.jsonl"
    if os.path.exists(events_path) and PLAN_LIMIT_MARK in open(events_path).read():
        return "not run: ChatGPT plan usage limit"
    return f"PASS ({turns} turns)" if turns else "FAIL"


def log_variant(variant, folder, run_id, rollout, results, astra):
    """One row in the variants table and the author's report under it."""
    cell = {model: f"{verdict}" + (f": {', '.join(checks)}" if checks else "") for model, (verdict, checks) in results.items()}
    levers = night_loop.levers_of(folder)
    row = (f"| v{variant} ({folder}, Ergo ${rollout.get('cost_usd') or 0:.2f} / {rollout.get('turns')} turns) | {levers} "
           f"| {cell.get('opus', '-')} | {cell.get('fable', '-')} | {cell.get('neon', '-')} | {astra} | run {run_id} |")
    text = open(VARIANTS_LOG).read().rstrip("\n")
    table_end = text.find("\n\n## Variant reports")
    if table_end < 0:
        text += "\n\n## Variant reports\n"
        table_end = text.find("\n\n## Variant reports")
    text = text[:table_end] + "\n" + row + text[table_end:]
    report_path = f"{NIGHT}/{folder}/handin/pcb_task/LEARNABLE_STRATEGY.md"
    if os.path.exists(report_path):
        text += f"\n\n### Variant {variant}\n" + open(report_path).read().strip()
    open(VARIANTS_LOG, "w").write(text + "\n")


def author_and_measure(variant, budget):
    """One variant: author, package, run Opus and Neon, Astra if both fail, log."""
    folder, code = f"brk_butterstick_v{variant}", f"BUTTERSTICK-BRK-{variant}"
    print(run(f"python3 {TOOLS}/make_breaker_bundle.py {folder} {code} {variant} {VARIANT_BUDGET_USD}")[-200:])
    run_id, rollout = ergo(folder, VARIANT_BUDGET_USD)
    if not run_id or not package(folder, run_id):
        log_variant(variant, folder, run_id, rollout or {}, {}, "not packaged: gold/starter check failed")
        return
    write_env_files(folder)
    results = run_frontier_models(folder, variant)
    has_broken_all = all(verdict == "FAIL" for verdict, _ in results.values())
    astra = astra_check(folder, variant) if has_broken_all else "-"
    log_variant(variant, folder, run_id, rollout, results, astra)


def main():
    budget = Budget(float(sys.argv[1]), breaker=True)
    wait_for_night_loop()
    budget.start_stamp = time.strftime("%Y%m%d-%H%M%S")      # count only this phase's Ergo runs
    if budget.allows("breaker_summary"):
        summarize_frontier()
    for variant in range(1, MAX_VARIANTS + 1):
        if not budget.allows("variant"):
            break
        author_and_measure(variant, budget)
    log(f"breaker phase done: Ergo spent ${budget.spent():.2f}")


if __name__ == "__main__":
    main()
