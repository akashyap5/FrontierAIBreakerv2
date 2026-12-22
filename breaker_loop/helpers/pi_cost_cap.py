"""Stop a pi authoring container once its cumulative Bedrock cost reaches a dollar cap, or after a time limit.

usage: pi_cost_cap.py JOB_DIR CONTAINER_NAME CAP_USD [MAX_MINUTES]
Exits when the job writes out/exit_code.txt on its own, or after stopping the container at the cap
(then it writes exit_code.txt itself so other watchers see the job as ended).
"""
import json
import os
import subprocess
import sys
import time

POLL_S = 30
STOP_GRACE_S = "20"                   # docker stop -t: seconds pi gets to flush its session file
INPUT_USD_PER_TOKEN = 1.10e-6         # Bedrock US list prices for us.amazon.ergo-1.0 (input and cache write)
CACHE_READ_USD_PER_TOKEN = 0.033e-6
OUTPUT_USD_PER_TOKEN = 3.30e-6
CAP_EXIT_MARK = "stopped_at_cost_cap"
TIME_EXIT_MARK = "stopped_at_time_limit"
SECONDS_PER_MINUTE = 60


def reply_cost_usd(usage):
    """Dollar cost of one reply from pi's usage record."""
    return ((usage.get("input", 0) + usage.get("cacheWrite", 0)) * INPUT_USD_PER_TOKEN
            + usage.get("cacheRead", 0) * CACHE_READ_USD_PER_TOKEN
            + usage.get("output", 0) * OUTPUT_USD_PER_TOKEN)


def job_cost_usd(events_path):
    """Sum of every reply's cost from pi's message_end events (0 before the first reply)."""
    if not os.path.exists(events_path):
        return 0.0
    cost_usd = 0.0
    with open(events_path) as events:
        for line in events:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "message_end":
                cost_usd += reply_cost_usd((event.get("message") or {}).get("usage") or {})
    return cost_usd


def stop_job(container_name, exit_path, mark, cost_usd):
    """Stop the container and mark the job as ended by this watcher."""
    subprocess.run(["docker", "stop", "-t", STOP_GRACE_S, container_name], check=False)
    with open(exit_path, "w") as exit_file:
        exit_file.write(f"{mark} ${cost_usd:.2f}\n")
    print(f"{mark}: stopped {container_name} at ${cost_usd:.2f}")


def main(job_dir, container_name, cap_usd, max_minutes=None):
    """Poll the job's cost until it ends, hits the cap, or runs past the time limit."""
    exit_path = os.path.join(job_dir, "out", "exit_code.txt")
    events_path = os.path.join(job_dir, "out", "events.jsonl")
    deadline_s = time.time() + max_minutes * SECONDS_PER_MINUTE if max_minutes else None
    while not os.path.exists(exit_path):
        cost_usd = job_cost_usd(events_path)
        if cost_usd >= cap_usd:
            return stop_job(container_name, exit_path, CAP_EXIT_MARK, cost_usd)
        if deadline_s and time.time() > deadline_s:
            return stop_job(container_name, exit_path, TIME_EXIT_MARK, cost_usd)
        time.sleep(POLL_S)
    print(f"{container_name} ended on its own at ${job_cost_usd(events_path):.2f}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]) if len(sys.argv) > 4 else None)
