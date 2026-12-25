"""Expert-review jobs started from the dashboard, and where each one stands.

Kinds (each runs scripts/review_job.py in its own process, so it outlives a dashboard restart):
  analysis        Claude reads the task, grader, gold and hand-ins and writes the verdict and fairness notes
  reauthor        Ergo re-authors the task from the expert's improvement notes (dollar cap), then gold, the starter
                  and the earlier hand-ins are regraded with the new grader
  reauthor_rerun  the same, then the rerun rung (Opus 5.6 xhigh) attempts the re-authored task
A job folder holds context.json (what the job is about), job.json (its status) and job.log.
"""
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time

from botocore.exceptions import BotoCoreError, ClientError

from orchestrator import expert_review, review_context
from orchestrator.config import Cfg
from orchestrator.errors import ExpertReviewError, RunStoreSyncError
from orchestrator.r2_cache import R2Cache

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOB_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "review_job.py")
JOB_KINDS = ("analysis", "reauthor", "reauthor_rerun")
REAUTHOR_KINDS = ("reauthor", "reauthor_rerun")
CONTEXT_FILE, STATUS_FILE, LOG_FILE = "context.json", "job.json", "job.log"
ANALYSIS_JOBS_DIR = os.path.join("data", "review_jobs")              # not in git: the result lands in expert_review.json
ROUNDS_DIR = os.path.join("breaker_loop", "rounds")
REAUTHOR_LOOP_FORMAT = "{loop}_rfix{number}"                         # the re-authored task's own breaker loop
JOB_STAMP_FORMAT = "%Y%m%d-%H%M%S"
LIVE_STATES = ("starting", "running")
UNSAFE_NAME_CHARACTERS = re.compile(r"[^A-Za-z0-9._-]+")
FOLDER_SLUG_MAX_CHARS = 60


def start_job(kind, context):
    """Create the job folder, record the job on the review entry and start it; returns the repo-relative job dir."""
    if kind not in JOB_KINDS:
        raise ExpertReviewError(f"unknown job kind {kind!r}")
    if kind in REAUTHOR_KINDS and not (context.get("improvement_notes") or "").strip():
        raise ExpertReviewError("write the improvement notes first: Ergo re-authors from them")
    if kind in REAUTHOR_KINDS and not context.get("chosen_run_id"):
        raise ExpertReviewError("no run of this task has a task bundle on record to re-author")
    if any(is_live(job) for job in jobs_of(context["key"]) if job["kind"] == kind or kind in REAUTHOR_KINDS and job["kind"] in REAUTHOR_KINDS):
        raise ExpertReviewError("a job of this kind is already running on this task")
    job_dir = new_job_dir(kind, context["key"])
    write_job_files(job_dir, kind, context)
    expert_review.add_job(context["key"], job_dir, kind)
    launch(job_dir)
    return job_dir


def new_job_dir(kind, key):
    """data/review_jobs/<time>-<loop>-<code> for an analysis; breaker_loop/rounds/<loop>_rfix<n> for a re-author."""
    loop, code = review_context.split_key(key)
    if kind not in REAUTHOR_KINDS:
        return os.path.join(ANALYSIS_JOBS_DIR, f"{time.strftime(JOB_STAMP_FORMAT)}-{folder_slug(key)}")
    archived = archived_folders_now()
    for number in itertools.count(1):
        round_dir = os.path.join(ROUNDS_DIR, REAUTHOR_LOOP_FORMAT.format(loop=loop, number=number))
        if round_dir not in archived and not os.path.exists(os.path.join(PROJECT_ROOT, round_dir)):
            return round_dir


def archived_folders_now():
    """The folders any machine has archived in R2, listed now so that a new round never reuses a name."""
    try:
        return set(R2Cache().refresh_archived_folders())
    except RunStoreSyncError:                # without the R2 keys only this machine's rounds can clash
        return set()
    except (BotoCoreError, ClientError) as e:
        raise ExpertReviewError(f"R2 did not answer, so the new version cannot be named safely: {e}") from e


def folder_slug(key):
    """A review key as a short folder name (keys of tasks outside the breaker loop are whole titles)."""
    return UNSAFE_NAME_CHARACTERS.sub("_", key).strip("_")[:FOLDER_SLUG_MAX_CHARS]


def write_job_files(job_dir, kind, context):
    """context.json and a first job.json in a new job folder."""
    absolute_dir = os.path.join(PROJECT_ROOT, job_dir)
    os.makedirs(absolute_dir)
    with open(os.path.join(absolute_dir, CONTEXT_FILE), "w") as handle:
        json.dump({**context, "kind": kind}, handle, indent=1)
    write_status(job_dir, {"kind": kind, "key": context["key"], "state": "starting", "step": "starting",
                           "started_at": time.strftime("%Y-%m-%d %H:%M")})


def launch(job_dir):
    """Run scripts/review_job.py on the folder in its own session, logging to job.log."""
    log_path = os.path.join(PROJECT_ROOT, job_dir, LOG_FILE)
    with open(log_path, "a") as log:
        process = subprocess.Popen([sys.executable, JOB_SCRIPT, job_dir], cwd=PROJECT_ROOT, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
    threading.Thread(target=process.wait, daemon=True).start()   # collect its exit, so a killed job reads as stopped
    update_status(job_dir, {"pid": process.pid})


# ---- status ------------------------------------------------------------------------------------------------
def read_status(job_dir):
    """The job's job.json; a job whose process is gone while it says running is reported as stopped."""
    try:
        with open(os.path.join(PROJECT_ROOT, job_dir, STATUS_FILE)) as handle:
            status = json.load(handle)
    except (OSError, ValueError):
        return {"state": "missing", "message": f"no {STATUS_FILE} in {job_dir}"}
    if status.get("state") in LIVE_STATES and status.get("pid") and not is_process_alive(status["pid"]):
        status["state"], status["message"] = "stopped", "the job process ended without finishing (see job.log)"
    return status


def write_status(job_dir, status):
    """Replace job.json."""
    with open(os.path.join(PROJECT_ROOT, job_dir, STATUS_FILE), "w") as handle:
        json.dump(status, handle, indent=1)


def update_status(job_dir, changes):
    """Merge changes into job.json."""
    write_status(job_dir, {**read_status(job_dir), **changes})


def is_process_alive(pid):
    """Whether a process with this id exists."""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def jobs_of(key):
    """The review entry's jobs, each with its live status."""
    entry = expert_review.find_entry(expert_review.load_review(), key) or {}
    return [{**job, "status": read_status(job["job_dir"])} for job in entry.get("jobs", [])]


def is_live(job):
    """Whether the job is still starting or running."""
    return job["status"].get("state") in LIVE_STATES


def attach_job_status(review):
    """The review list with each job's status filled in, and the re-author dollar cap, for the page."""
    for entry in review["tasks"]:
        for job in entry.get("jobs", []):
            status = read_status(job["job_dir"])
            if status["state"] != "missing" or "status" not in job:     # a job that ran elsewhere came with its status
                job["status"] = status
    review["reauthor_cap_usd"] = Cfg.load().REVIEW_REAUTHOR_CAP_USD
    return review
