"""Keeps a headless Claude Code run inside an agreed budget and records what it used.
  python3 limiter_claude.py LIMITS_JSON STATE_JSON EVENTS_JSONL PIDFILE START_EPOCH WORK_DIR
Turns = distinct model replies seen in the event stream. Tokens come from the session transcript that Claude Code
writes under ~/.claude/projects (final usage per reply); cost is computed at list price.
WORK_DIR is the agent's working folder; it names the transcript folder of this run."""
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time

CLAUDE_TRANSCRIPT_GLOB = "~/.claude/projects/*/*.jsonl"
TRANSCRIPT_MTIME_SLACK_S = 2       # a transcript created just before START_EPOCH still belongs to this run
POLL_INTERVAL_S = 5
TOKENS_PER_MILLION = 1e6
DEFAULT_PRICE_USD_PER_MILLION_TOKENS = {"in": 4.0, "cache_write": 5.0, "cache_read": 0.2, "out": 20.0}   # Opus 5.5 list
NON_ALPHANUMERIC = re.compile(r"[^A-Za-z0-9]")
# Claude Code names a project folder after its path; /private/tmp may also appear as /tmp.
PRIVATE_TMP_KEY, TMP_KEY = "-private-tmp", "-tmp"


def main():
    """Poll the event stream and transcript until the agent ends or a limit stops it."""
    limits_path, state_path, events_path, pid_path = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    start_epoch_s = float(sys.argv[5])
    project_key = NON_ALPHANUMERIC.sub("-", os.path.realpath(sys.argv[6]))
    with open(limits_path) as limits_file:
        limits = json.load(limits_file)
    price = limits.get("price") or DEFAULT_PRICE_USD_PER_MILLION_TOKENS
    while True:
        reply_count = count_replies(events_path)
        transcript_path = newest_transcript(project_key, start_epoch_s)
        usage_by_reply = read_reply_usage(transcript_path)
        cost_usd = list_price_usd(usage_by_reply, price)
        elapsed_s = time.time() - start_epoch_s
        state = usage_state(reply_count, usage_by_reply, cost_usd, elapsed_s, transcript_path)
        stop_reason = first_limit_reached(state["turns"], state["output_tokens"], cost_usd, elapsed_s, limits)
        if stop_reason and is_agent_running(pid_path):
            stop_agent(pid_path)
            state["stopped_by"] = stop_reason
        with open(state_path, "w") as state_file:
            json.dump(state, state_file)
        if stop_reason or not is_agent_running(pid_path):
            print(json.dumps(state))
            sys.exit(0)
        time.sleep(POLL_INTERVAL_S)


def is_agent_running(pid_path):
    """True while the process whose id is in pid_path exists."""
    try:
        with open(pid_path) as pid_file:
            os.kill(int(pid_file.read()), 0)
        return True
    except Exception:
        return False


def stop_agent(pid_path):
    """Send SIGTERM to the agent's child processes, then to the agent itself."""
    with open(pid_path) as pid_file:
        agent_pid = pid_file.read().strip()
    subprocess.run(["pkill", "-TERM", "-P", agent_pid])
    try:
        os.kill(int(agent_pid), signal.SIGTERM)
    except Exception:
        pass


def count_replies(events_path):
    """Return the number of distinct assistant message ids in the stream-json event log (0 before it exists)."""
    reply_ids = set()
    try:
        with open(events_path) as events_file:
            for line in events_file:
                try:
                    event = json.loads(line)
                except Exception:
                    continue
                if event.get("type") == "assistant" and event.get("message", {}).get("id"):
                    reply_ids.add(event["message"]["id"])
    except FileNotFoundError:
        pass
    return len(reply_ids)


def newest_transcript(project_key, start_epoch_s):
    """Return the most recently written transcript in this run's Claude Code project folder, or None."""
    allowed_folders = (project_key, project_key.replace(PRIVATE_TMP_KEY, TMP_KEY))
    transcripts = [path for path in glob.glob(os.path.expanduser(CLAUDE_TRANSCRIPT_GLOB))
                   if os.path.getmtime(path) >= start_epoch_s - TRANSCRIPT_MTIME_SLACK_S
                   and os.path.basename(os.path.dirname(path)) in allowed_folders]
    return max(transcripts, key=os.path.getmtime) if transcripts else None


def read_reply_usage(transcript_path):
    """Return {message id: usage} from the transcript; a later record of the same reply replaces the earlier one."""
    usage_by_reply = {}
    if not transcript_path:
        return usage_by_reply
    with open(transcript_path) as transcript_file:
        for line in transcript_file:
            try:
                record = json.loads(line)
            except Exception:
                continue
            message = record.get("message") or {}
            if record.get("type") == "assistant" and message.get("id") and message.get("usage"):
                usage_by_reply[message["id"]] = message["usage"]
    return usage_by_reply


def total_tokens(usage_by_reply, usage_key):
    """Sum one usage field over all replies (missing or null counts as 0)."""
    return sum((usage.get(usage_key) or 0) for usage in usage_by_reply.values())


def list_price_usd(usage_by_reply, price):
    """Return what the replies would cost at list price."""
    return (total_tokens(usage_by_reply, "input_tokens") * price["in"]
            + total_tokens(usage_by_reply, "cache_creation_input_tokens") * price["cache_write"]
            + total_tokens(usage_by_reply, "cache_read_input_tokens") * price["cache_read"]
            + total_tokens(usage_by_reply, "output_tokens") * price["out"]) / TOKENS_PER_MILLION


def usage_state(reply_count, usage_by_reply, cost_usd, elapsed_s, transcript_path):
    """Return the state record written to STATE_JSON (keys are read by the run summaries)."""
    largest_reply_tokens = max([(usage.get("output_tokens") or 0) for usage in usage_by_reply.values()] or [0])
    return {"turns": reply_count, "output_tokens": total_tokens(usage_by_reply, "output_tokens"),
            "largest_reply_tokens": largest_reply_tokens, "api_equivalent_usd": round(cost_usd, 2),
            "elapsed_s": round(elapsed_s), "transcript_found": bool(transcript_path), "stopped_by": None}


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
