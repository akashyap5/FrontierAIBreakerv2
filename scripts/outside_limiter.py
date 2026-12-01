"""Keeps an outside Codex run inside an agreed budget. Reads the Codex session record (one token_count event per
model reply) and stops the agent when a limit is reached.  python3 limiter.py LIMITS_JSON OUT_JSON START_EPOCH

Every poll rewrites OUT_JSON with what the run has used so far; the last state is also printed when the run ends."""
import glob
import json
import os
import subprocess
import sys
import time

CODEX_SESSION_GLOB = "~/.codex/sessions/*/*/*/*.jsonl"   # year/month/day/<session>.jsonl
SESSION_MTIME_SLACK_S = 5          # a session file created just before START_EPOCH still belongs to this run
CODEX_PROCESS_PATTERN = "MacOS/codex exec"
POLL_INTERVAL_S = 5
TOKEN_COUNT_MARKER = '"token_count"'                     # cheap pre-filter before parsing a line as JSON
TOKENS_PER_MILLION = 1e6
PRICE_USD_PER_MILLION_TOKENS = {"in": 8.0, "cached": 0.4, "out": 40.0}   # OpenRouter list price


def main():
    """Poll the session record until the agent ends or a limit stops it."""
    limits_path, state_path, start_epoch_s = sys.argv[1], sys.argv[2], float(sys.argv[3])
    with open(limits_path) as limits_file:
        limits = json.load(limits_file)
    while True:
        usage = read_session_usage(newest_session_file(start_epoch_s))
        elapsed_s = time.time() - start_epoch_s
        cost_usd = list_price_usd(usage["total_token_usage"])
        state = usage_state(usage, cost_usd, elapsed_s)
        stop_reason = first_limit_reached(state["turns"], state["output_tokens"], cost_usd, elapsed_s, limits)
        if stop_reason and is_codex_running():
            subprocess.run(["pkill", "-f", CODEX_PROCESS_PATTERN])
            state["stopped_by"] = stop_reason
        with open(state_path, "w") as state_file:
            json.dump(state, state_file)
        if stop_reason or not is_codex_running():
            print(json.dumps(state))
            sys.exit(0)
        time.sleep(POLL_INTERVAL_S)


def newest_session_file(start_epoch_s):
    """Return the most recently written Codex session file of this run, or None before Codex has written one."""
    session_files = [path for path in glob.glob(os.path.expanduser(CODEX_SESSION_GLOB))
                     if os.path.getmtime(path) >= start_epoch_s - SESSION_MTIME_SLACK_S]
    return max(session_files, key=os.path.getmtime) if session_files else None


def is_codex_running():
    """True while a `codex exec` process exists."""
    return subprocess.run(["pgrep", "-f", CODEX_PROCESS_PATTERN], capture_output=True).returncode == 0


def read_session_usage(session_path):
    """Sum up the session's token_count events: replies, cumulative token usage, largest reply, plan usage."""
    usage = {"turns": 0, "total_token_usage": None, "largest_reply_tokens": 0, "plan_5h_percent": None}
    if not session_path:
        return usage
    with open(session_path) as session_file:
        for line in session_file:
            if TOKEN_COUNT_MARKER not in line:
                continue
            try:
                payload = json.loads(line)["payload"]
            except Exception:
                continue
            if not payload.get("info"):
                continue
            usage["turns"] += 1
            usage["total_token_usage"] = payload["info"]["total_token_usage"]
            reply_tokens = payload["info"]["last_token_usage"]["output_tokens"]
            usage["largest_reply_tokens"] = max(usage["largest_reply_tokens"], reply_tokens)
            usage["plan_5h_percent"] = (payload.get("rate_limits") or {}).get("primary", {}).get("used_percent")
    return usage


def usage_state(usage, cost_usd, elapsed_s):
    """Return the state record written to OUT_JSON (keys are read by the run summaries)."""
    total_tokens = usage["total_token_usage"]
    return {"turns": usage["turns"], "output_tokens": total_tokens["output_tokens"] if total_tokens else 0,
            "largest_reply_tokens": usage["largest_reply_tokens"], "api_equivalent_usd": round(cost_usd, 2),
            "elapsed_s": round(elapsed_s), "plan_5h_percent": usage["plan_5h_percent"], "stopped_by": None}


def list_price_usd(total_tokens):
    """Return what the cumulative token usage would cost at list price (cached input is billed separately)."""
    if not total_tokens:
        return 0.0
    uncached_input_tokens = total_tokens["input_tokens"] - total_tokens["cached_input_tokens"]
    return (uncached_input_tokens * PRICE_USD_PER_MILLION_TOKENS["in"]
            + total_tokens["cached_input_tokens"] * PRICE_USD_PER_MILLION_TOKENS["cached"]
            + total_tokens["output_tokens"] * PRICE_USD_PER_MILLION_TOKENS["out"]) / TOKENS_PER_MILLION


def first_limit_reached(turns, output_tokens, cost_usd, elapsed_s, limits):
    """Return the name of the first limit the run has reached (in a fixed order), or None.

    Cost and time are compared unrounded; the state file holds rounded copies."""
    if turns >= limits["max_turns"]:
        return "max_turns"
    if output_tokens >= limits["max_output_tokens_total"]:
        return "max_output_tokens_total"
    if cost_usd >= limits["max_budget_usd"]:
        return "max_budget_usd"
    if elapsed_s >= limits["task_timeout_sec"]:
        return "task_timeout_sec"
    return None


if __name__ == "__main__":
    main()
