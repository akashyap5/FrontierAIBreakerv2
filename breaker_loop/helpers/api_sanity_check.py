"""Run one packaged task through the API harness on Astra first, then on cheaper models with a turn limit set from
Astra's own turn count. Runs one attempt at a time, so it fits beside an authoring run.

usage (from the repository root): api_sanity_check.py BUNDLE_DIR STATE_DIR TASK_LABEL
    [--resume-lead ROLLOUTS_DIR]   continue an interrupted Astra run
    [--lead-turns TURNS]           Astra is already done in TURNS turns: run only the other models
    [--resume-follower NAME=ROLLOUTS_DIR]   continue an interrupted attempt of one of the other models
    [--only NAME]                  run just this one of the other models
"""
import argparse
import glob
import json
import math
import os
import re
import subprocess
import sys
import time

ENV_FILE = "configs/local.env"
RUN_ID_PATTERN = re.compile(r"(\d{8}-\d{6}-train)")
RUN_COST_CAP_USD = 10.0
ATTEMPT_COST_CAP_USD = 9.25        # below the run cap, so a capped attempt ends and is graded instead of going void
ASTRA_MAX_TURNS = 140              # user's limit; its Codex CLI pass on MNT-NEXT-1 took 128
NO_ATTEMPT_COST_CAP_USD = 0.0      # 0 turns the per-attempt cap off
ASTRA_RUN_COST_CAP_USD = 60.0      # safety net only: the user removed Astra's spending cap
FOLLOWER_TURN_FACTOR = 1.5
MAX_STARTS = 3                     # starts per model: KiCad can crash in the pre-checks, a sandbox can be lost mid-run
RESTART_WAIT_S = 30
LEAD_MODEL = {"name": "astra_xhigh", "model": "openai/gpt-6.3-astra", "effort": "xhigh"}
LEAD_SETTINGS = {"SOLVER_ATTEMPT_MAX_USD": NO_ATTEMPT_COST_CAP_USD, "MAX_RUN_COST_USD": ASTRA_RUN_COST_CAP_USD}
FOLLOWER_MODELS = [
    {"name": "kimi_high", "model": "moonshotai/kimi-k3.1-pro", "effort": "high"},
    {"name": "mistral_high", "model": "mistralai/mistral-large-4-0", "effort": "high"},
]
SHARED_SETTINGS = {
    "PASS_K": 1, "MAX_CONCURRENCY": 1, "MAX_REPAIR_RETRIES": 0, "SOLVER_TOKEN_BUDGET": 1500000,
    "SOLVER_REPLY_MAX_TOKENS": 64000, "SOLVER_REPLY_TIMEOUT_S": 1800, "SOLVER_CMD_TIMEOUT_S": 900,
    "SOLVER_ATTEMPT_TIMEOUT_S": 21600, "GRADE_TIMEOUT_S": 900, "MAX_RUN_COST_USD": RUN_COST_CAP_USD,
    "SOLVER_ATTEMPT_MAX_USD": ATTEMPT_COST_CAP_USD,
    "MIN_REF_MARGIN": 0.0,         # a real board's original sits at its limits; it still has to pass the grader
}


def main():
    args = parse_args()
    os.makedirs(args.state_dir, exist_ok=True)
    lead_turns = args.lead_turns or run_lead(args)["turns"]
    follower_max_turns = math.ceil(lead_turns * FOLLOWER_TURN_FACTOR)
    print(f"turn limit for the other models: {follower_max_turns}", flush=True)
    resume_name, _, resume_dir = (args.resume_follower or "").partition("=")
    for solver in FOLLOWER_MODELS:
        if args.only and solver["name"] != args.only:
            continue
        resume_settings = {"RESUME_FROM": resume_dir} if solver["name"] == resume_name else {}
        run_solver(solver, args, follower_max_turns, resume_settings)


def parse_args():
    """Read the command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle_dir")
    parser.add_argument("state_dir")
    parser.add_argument("task_label")
    parser.add_argument("--resume-lead", metavar="ROLLOUTS_DIR")
    parser.add_argument("--lead-turns", type=int)
    parser.add_argument("--resume-follower", metavar="NAME=ROLLOUTS_DIR")
    parser.add_argument("--only", choices=[solver["name"] for solver in FOLLOWER_MODELS])
    return parser.parse_args()


def run_lead(args):
    """Astra's attempt, continued from an earlier run if one is given."""
    resume_settings = {"RESUME_FROM": args.resume_lead} if args.resume_lead else {}
    return run_solver(LEAD_MODEL, args, ASTRA_MAX_TURNS, dict(LEAD_SETTINGS, **resume_settings))


def run_solver(solver, args, max_turns, extra_settings=None):
    """One attempt by one model (extra_settings override the shared ones). Starts again if the pre-checks stopped the
    run before the model was called, and continues the attempt if its sandbox was lost. Prints and returns the result."""
    settings = dict(SHARED_SETTINGS, SOLVER_LADDER=f"{solver['name']}={solver['model']}@1",
                    SOLVER_REASONING=solver["effort"], MAX_SOLVER_TURNS=max_turns)
    settings.update(extra_settings or {})
    log_path = os.path.join(args.state_dir, f"{solver['name']}.out")
    for start_number in range(1, MAX_STARTS + 1):
        print(f"START {solver['name']} turn limit {max_turns} (start {start_number})", flush=True)
        start_harness(solver["name"], args, settings, log_path)
        result = read_result(log_path, solver["name"])
        if result and result["is_void"]:
            print(f"VOID {json.dumps(result)}; continuing it", flush=True)
            if result["has_checkpoint"]:       # else the sandbox was lost while rebuilding: keep the earlier save
                settings["RESUME_FROM"] = result["rollouts_dir"]
        elif result:
            print(f"RESULT {json.dumps(result)}", flush=True)
            return result
        time.sleep(RESTART_WAIT_S)
    raise SystemExit(f"STOPPED: {solver['name']} has no finished attempt after {MAX_STARTS} starts; see {log_path}")


def start_harness(solver_name, args, settings, log_path):
    """Run the API harness on the bundle with these settings and wait for it."""
    setting_flags = [flag for key, value in settings.items() for flag in ("--set", f"{key}={value}")]
    with open(log_path, "w") as log_file:
        subprocess.run([sys.executable, "-B", "-m", "orchestrator.main", "--recheck", args.bundle_dir, "--env", ENV_FILE]
                       + setting_flags, stdout=log_file, stderr=subprocess.STDOUT,
                       env=dict(os.environ, DASHBOARD_TITLE=f"[API CHECK] {args.task_label} {solver_name}"))


def read_result(log_path, solver_name):
    """Verdict, turns and cost of the attempt whose run id is in the log; None if no model was called."""
    run_id_match = RUN_ID_PATTERN.search(open(log_path).read())
    rollout_paths = glob.glob(f"runs/{run_id_match.group(1)}/tasks/*/rollouts/{solver_name}*.json") if run_id_match else []
    if not rollout_paths:
        return None
    rollout = json.load(open(rollout_paths[0]))
    return {"solver": solver_name, "run_id": run_id_match.group(1), "passed": rollout.get("passed"),
            "turns": rollout.get("turns"), "cost_usd": rollout.get("cost_usd"), "stop_reason": rollout.get("stop_reason"),
            "is_void": bool(rollout.get("error")), "failure": str(rollout.get("failure"))[:200],
            "has_checkpoint": bool(rollout.get("checkpoint")), "rollouts_dir": os.path.dirname(rollout_paths[0])}


if __name__ == "__main__":
    main()
