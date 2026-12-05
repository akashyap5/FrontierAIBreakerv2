"""Keep claimed worker pods under their disk limits so a full /tmp or /sandbox never evicts a running attempt.

Kubernetes evicts a pod whose emptyDir volume passes its sizeLimit (/tmp 1 GiB, /sandbox 2 GiB), and eviction wipes
every file of the attempt. This watchdog runs on the host: every few seconds it measures both volumes in each claimed
pod and, when one is near its limit, deletes the oldest temporary files (all of /tmp; only /sandbox/scratch under
/sandbox) until the volume is back under a target. The workspace is never touched. Deletions go to a log file.

    .venv/bin/python scripts/sandbox_disk_reaper.py            (runs until killed)
    .venv/bin/python scripts/sandbox_disk_reaper.py --once     (one pass, then exit)
"""
import argparse
import json
import subprocess
import sys
import time

NAMESPACE = "ee-rlvr"
CLAIMED_POD_SELECTOR = "run"           # claimed pods carry run=<run id>
CONTAINER = "worker"
POLL_S = 20
EXEC_TIMEOUT_S = 60
LOG_PATH = "runs/sandbox_disk_reaper.log"
MIB = 1024 * 1024

# Per volume: the folder that is measured, the folder whose files may be deleted, when to start, and where to stop.
# Start at 70 % of the limit (a KiCad refill of a 60 MB board writes a few hundred MB within one poll) and stop at 45 %.
VOLUMES = [
    {"name": "tmp", "measured_dir": "/tmp", "reap_dir": "/tmp", "limit_mib": 1024, "start_mib": 720, "target_mib": 460},
    {"name": "sandbox", "measured_dir": "/sandbox", "reap_dir": "/sandbox/scratch", "limit_mib": 2048,
     "start_mib": 1430, "target_mib": 920},
]
# Files written in the last 2 minutes are probably in use by a running grade; they go last, only if still over target.
RECENT_FILE_AGE_S = 120

# Runs inside the pod: measures the volumes and deletes files as the settings (passed as argv[1]) say. Prints JSON.
IN_POD_REAPER = r'''
import json, os, sys, time
volumes, recent_age_s = json.loads(sys.argv[1])
MIB = 1024 * 1024

def list_files(folder):
    found = []
    for root, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(root, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            found.append((path, info.st_blocks * 512, info.st_mtime))
    return found

def reap(volume):
    used = sum(size for _, size, _ in list_files(volume["measured_dir"]))
    report = {"volume": volume["name"], "used_mib": round(used / MIB), "deleted": []}
    if used < volume["start_mib"] * MIB:
        return report
    now = time.time()
    files = list_files(volume["reap_dir"])
    old_first = sorted([f for f in files if now - f[2] >= recent_age_s], key=lambda f: f[2])
    recent_largest_first = sorted([f for f in files if now - f[2] < recent_age_s], key=lambda f: -f[1])
    for path, size, _ in old_first + recent_largest_first:
        if used <= volume["target_mib"] * MIB:
            break
        try:
            os.remove(path)
        except OSError:
            continue
        used -= size
        report["deleted"].append([path, round(size / MIB, 1)])
    report["used_after_mib"] = round(used / MIB)
    return report

print(json.dumps([reap(volume) for volume in volumes]))
'''


def claimed_pods():
    """Names of worker pods currently claimed by a run."""
    output = subprocess.run(["kubectl", "get", "pods", "-n", NAMESPACE, "-l", CLAIMED_POD_SELECTOR,
                             "--field-selector=status.phase=Running", "-o", "name"],
                            capture_output=True, text=True, timeout=EXEC_TIMEOUT_S).stdout
    return [line.split("/", 1)[1] for line in output.split() if "/" in line]


def reap_pod(pod):
    """Run the in-pod reaper on one pod; returns its per-volume reports, or an error text."""
    settings = json.dumps([VOLUMES, RECENT_FILE_AGE_S])
    try:
        completed = subprocess.run(["kubectl", "exec", "-n", NAMESPACE, pod, "-c", CONTAINER, "--",
                                    "python3", "-c", IN_POD_REAPER, settings],
                                   capture_output=True, text=True, timeout=EXEC_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return f"exec timed out after {EXEC_TIMEOUT_S} s"
    if completed.returncode != 0:
        return completed.stderr.strip()[-300:]
    return json.loads(completed.stdout)


def log_line(text):
    """Append one timestamped line to the reaper log and echo it."""
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}"
    print(line, flush=True)
    with open(LOG_PATH, "a") as log:
        log.write(line + "\n")


def one_pass(is_verbose):
    """Check every claimed pod once and log what was deleted."""
    for pod in claimed_pods():
        reports = reap_pod(pod)
        if isinstance(reports, str):
            log_line(f"{pod} error: {reports}")
            continue
        for report in reports:
            if report["deleted"]:
                deleted_mib = round(sum(size for _, size in report["deleted"]))
                log_line(f"{pod} {report['volume']}: {report['used_mib']} MiB -> {report['used_after_mib']} MiB, "
                         f"deleted {len(report['deleted'])} files ({deleted_mib} MiB), largest: "
                         f"{sorted(report['deleted'], key=lambda item: -item[1])[:3]}")
            elif is_verbose:
                log_line(f"{pod} {report['volume']}: {report['used_mib']} MiB, nothing to do")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="one pass with per-pod usage, then exit")
    arguments = parser.parse_args()
    if arguments.once:
        one_pass(is_verbose=True)
        return
    log_line("reaper started")
    while True:
        try:
            one_pass(is_verbose=False)
        except Exception as e:      # a kubectl hiccup must not stop the watchdog
            log_line(f"pass failed: {e!r}")
        time.sleep(POLL_S)


if __name__ == "__main__":
    sys.exit(main())
