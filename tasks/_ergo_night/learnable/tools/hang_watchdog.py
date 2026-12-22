"""Stop a Kimi job whose last running attempt has hung, so kimi_x3.sh resumes it from its checkpoint (user, 12-09:
always resume, never restart; time lost is fine).

A job is stopped only when every other attempt in it has handed in (their grades are kept in memory until the job
ends, so stopping earlier would force them to replay) and the remaining attempt has logged no turn for HANG_S.
Checks every POLL_S until no Kimi job has run for IDLE_EXIT_S.

    python3 hang_watchdog.py
"""
import glob
import json
import os
import re
import signal
import subprocess
import time

REPO = os.path.expanduser("~/ee-rlvr-project")
LOG = "/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad/exp/learnable/night.log"
HANG_S = 40 * 60          # longer than one 15-minute reply deadline plus one 15-minute command
POLL_S = 120
IDLE_EXIT_S = 3 * 3600    # the night's Kimi work is over when no job has run for this long
JOB_PATTERN = r"orchestrator\.main --recheck (\S+) .*SOLVER_LADDER=kimi"


def log(text):
    open(LOG, "a").write(f"{time.strftime('%H:%M')} watchdog: {text}\n")


def kimi_jobs():
    """[(pid, start epoch)] of running Kimi orchestrator jobs."""
    listing = subprocess.run(["ps", "-eo", "pid,lstart,command"], capture_output=True, text=True).stdout
    jobs = []
    for line in listing.splitlines():
        if re.search(JOB_PATTERN, line):
            pid = int(line.split()[0])
            started = time.mktime(time.strptime(" ".join(line.split()[1:6]), "%a %b %d %H:%M:%S %Y"))
            jobs.append((pid, started))
    return jobs


def run_folder_of(started):
    """The run folder created when the job started (named by its start time)."""
    candidates = [path for path in glob.glob(f"{REPO}/runs/*-train")
                  if abs(time.mktime(time.strptime(os.path.basename(path)[:15], "%Y%m%d-%H%M%S")) - started) < 20]
    return candidates[0] if candidates else None


def hung_attempt(run_folder):
    """The name of an attempt that is the only one still running and silent for HANG_S, else None."""
    rollouts = [json.load(open(path)) | {"name": os.path.basename(path)}
                for path in glob.glob(f"{run_folder}/tasks/*/rollouts/kimi*.json")]
    running = [rollout for rollout in rollouts if not rollout.get("stop_reason")]
    if len(running) != 1:
        return None
    trace = running[0].get("trace") or []
    last_turn_at = float(trace[-1]["t"]) if trace and trace[-1].get("t") else os.path.getmtime(
        glob.glob(f"{run_folder}/tasks/*/rollouts/{running[0]['name']}")[0])
    return running[0]["name"] if time.time() - last_turn_at > HANG_S else None


def main():
    last_seen = time.time()
    while time.time() - last_seen < IDLE_EXIT_S:
        for pid, started in kimi_jobs():
            last_seen = time.time()
            run_folder = run_folder_of(started)
            name = hung_attempt(run_folder) if run_folder else None
            if name:
                log(f"{os.path.basename(run_folder)} {name} silent > {HANG_S // 60} min with all others handed in; "
                    f"stopping job {pid} so kimi_x3.sh resumes it")
                os.kill(pid, signal.SIGTERM)
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
