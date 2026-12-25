"""Keeps the expert review in step between machines, with R2 in the middle.

One machine owns the review list: the one that last started the website. It keeps R2's copy of the list current, and
every other machine shows that copy without editing it. Until a website has been started, each machine edits its own
list, and the first one's is kept in R2 for the website's machine to start from.

A task that is in review gets its files uploaded from whichever machine has them: task bundle, solver outputs, regraded
boards and, last, the runs with their summaries. "Move to expert review" on a machine that only shows the copy uploads
the task and then leaves a request, which the owner picks up. One background thread does all of this.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from orchestrator import archive_layout, expert_review, review_context, review_jobs, run_files
from orchestrator.errors import ExpertReviewError, RunStoreSyncError
from orchestrator.machine_id import machine_id
from orchestrator.run_summary import DETAIL_FOLDERS

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYNC_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "run_store_sync.py")
LIST_PREFIX, LIST_NAME = "reviews/list/", "current"
REQUESTS_PREFIX = "reviews/requests/"
JSON_SUFFIX = ".json"
PENDING_PATH = os.path.join(PROJECT_ROOT, "data", "review_requests.json")     # {key: label} moved to review here, not sent yet
REPLACED_LIST_FORMAT = os.path.join(PROJECT_ROOT, "data", "expert_review.replaced_%Y%m%d-%H%M%S.json")
LIVE_RUN_SILENCE_S = 6 * 3600       # a "live" run whose files have not changed for this long has died
UPLOAD_TIMEOUT_S = 3600             # a large task takes a few minutes; this only stops a hung upload
MESSAGE_MAX_CHARS = 400
REQUEST_NAME_LENGTH = 16
BYTES_PER_GB = 1e9


class ReviewSync:
    """The background work of one dashboard. load_runs() gives the dashboard's run records; start_analysis(key) has
    Claude analyse a task that was added by a request; site_hostname is set when this dashboard serves the website."""

    def __init__(self, cfg, archive, load_runs, start_analysis, site_hostname=None):
        self.cfg, self.archive, self.cache = cfg, archive, archive.cache
        self.load_runs, self.start_analysis, self.site_hostname = load_runs, start_analysis, site_hostname
        self.is_list_settled = False        # whether this website has taken over the list kept in R2 yet
        self.upload_states = {}             # review key -> {"state": "uploading" | "failed", "message"}
        self.last_problem = None
        self.wake = threading.Event()

    # ---- the loop ------------------------------------------------------------------------------------------
    def start(self):
        """Settle who owns the list, then keep going in the background."""
        self.settle_from_last_copy()
        threading.Thread(target=self.run_forever, daemon=True).start()

    def run_forever(self):
        """One round every R2_REFRESH_S, or at once when something was just moved to review."""
        while True:
            self.wake.clear()
            try:
                self.run_once()
                self.report(None)
            except Exception as e:          # no network, no keys, a bad document: say so once and try again later
                self.report(f"{type(e).__name__}: {e}")
            self.wake.wait(self.cfg.R2_REFRESH_S)

    def run_once(self):
        """Bring in new runs and the review list, take or send requests, upload, and get the newest runs ready."""
        self.archive.refresh()
        self.cache.refresh_documents(LIST_PREFIX)
        self.sync_list()
        if self.site_hostname and not expert_review.is_copy():
            self.take_requests()
        self.upload_review_tasks()
        self.archive.keep_recent_ready(self.cfg.RECENT_RUNS)
        self.cache.trim_blobs(self.cfg.R2_CACHE_MAX_GB * BYTES_PER_GB)

    def report(self, problem):
        """Print a problem when it first appears and when it is gone."""
        if problem != self.last_problem:
            print(f"R2 sync: {problem}" if problem else "R2 sync: working again", flush=True)
        self.last_problem = problem

    # ---- the review list -----------------------------------------------------------------------------------
    def settle_from_last_copy(self):
        """Before the first round: show the other machine's list if that is what this machine did last time."""
        stored = self.stored_list()
        if not self.site_hostname and is_elsewhere(stored) and stored["site_hostname"]:
            expert_review.show_copy(stored["review"], stored["site_hostname"])

    def stored_list(self):
        """{"machine", "site_hostname", "review"} as last read from R2, or None when there is none."""
        return self.cache.documents(LIST_PREFIX).get(LIST_NAME)

    def sync_list(self):
        """Take over, show or store the list, depending on which machine owns it."""
        stored = self.stored_list()
        if self.site_hostname and not self.is_list_settled:
            if is_elsewhere(stored):
                replace_own_list(stored["review"])
            self.is_list_settled = True
        elif is_elsewhere(stored):
            if stored["site_hostname"]:     # the website runs there (or moved there since)
                expert_review.show_copy(stored["review"], stored["site_hostname"])
            return
        expert_review.show_own_list()
        self.store_own_list(stored)

    def store_own_list(self, stored):
        """Update R2's copy when this machine's list differs from it."""
        hostname = self.site_hostname or (stored or {}).get("site_hostname")
        current = {"machine": machine_id(), "site_hostname": hostname,
                   "review": review_jobs.attach_job_status(expert_review.load_review())}
        if current != stored:
            self.cache.store.put_json(LIST_PREFIX + LIST_NAME + JSON_SUFFIX, current)
            self.cache.refresh_documents(LIST_PREFIX)

    # ---- requests ------------------------------------------------------------------------------------------
    def request_review(self, key, label):
        """Remember a task moved to review on a machine that does not own the list; the next round sends it."""
        write_pending({**read_pending(), expert_review.checked_key(key): label})
        self.wake.set()

    def send_request(self, key, label):
        """Leave a request for the owner, now that the task's files are in R2."""
        name = hashlib.sha256(key.encode()).hexdigest()[:REQUEST_NAME_LENGTH]
        self.cache.store.put_json(REQUESTS_PREFIX + name + JSON_SUFFIX, {"key": key, "label": label})
        write_pending({other: text for other, text in read_pending().items() if other != key})

    def take_requests(self):
        """Add the tasks that other machines moved to review."""
        for request_key in self.cache.store.list_keys(REQUESTS_PREFIX):
            request = self.cache.store.get_json(request_key) or {}
            try:
                expert_review.add_task(request.get("key"), request.get("label"))
                self.start_analysis(request["key"])
            except ExpertReviewError as e:
                print(f"R2 sync: a review request was refused: {e}", flush=True)
            self.cache.store.delete_key(request_key)

    # ---- uploads -------------------------------------------------------------------------------------------
    def upload_review_tasks(self):
        """Upload what R2 lacks of every task in review here or on the way there."""
        runs = self.load_runs()
        for entry in expert_review.load_review()["tasks"]:
            self.upload_task(entry, runs)
        for key, label in read_pending().items():
            if self.upload_task({"key": key}, runs):
                self.send_request(key, label)

    def upload_task(self, entry, runs):
        """Upload one task's missing folders; returns whether everything there is to upload is now in R2."""
        bundles, results = self.missing_folders(entry, runs)
        if not bundles and not results:
            self.upload_states.pop(entry["key"], None)
            return True
        self.upload_states[entry["key"]] = {"state": "uploading", "message": f"{len(bundles + results)} folders"}
        try:
            push(bundles, "--keep-others")  # a bundle fetched from another machine may have gained cache files here
            push(results)
        except (RunStoreSyncError, subprocess.SubprocessError, OSError) as e:
            self.upload_states[entry["key"]] = {"state": "failed", "message": str(e)[-MESSAGE_MAX_CHARS:]}
            return False
        self.upload_states.pop(entry["key"], None)
        self.archive.refresh()
        self.cache.refresh_archived_folders()
        return True

    def missing_folders(self, entry, runs):
        """(task bundle folders, result folders with the runs last) of a review entry that R2 lacks."""
        local_folders = archive_layout.list_archive_folders()
        bundles, outputs, run_folders = [], [], []
        for attempt in review_context.build_context(entry, runs)["runs"]:
            run_folder = os.path.join(archive_layout.RUNS_DIR, attempt["run_id"])
            if archive_layout.is_folder(run_folder) and self.is_run_missing(run_folder) and not is_still_writing(run_folder):
                bundles.append(archive_layout.folder_holding(attempt["bundle_dir"] or "", local_folders))
                outputs.append(archive_layout.folder_holding(attempt["output_dir"] or "", local_folders))
                run_folders.append(run_folder)
        for job in entry.get("jobs", []):
            if job["job_dir"] in local_folders and job["job_dir"] not in self.cache.archived_folders():
                bundles.append(archive_layout.folder_holding(review_jobs.read_status(job["job_dir"]).get("new_bundle") or "", local_folders))
                outputs.append(job["job_dir"])
        return distinct(bundles), distinct(outputs + run_folders)

    def is_run_missing(self, run_folder):
        """Whether R2 lacks this run, or some of the files its detail view opens were added or changed since."""
        run_id = os.path.basename(run_folder)
        return run_id not in self.archive.runs or self.archive.detail_sizes(run_id) != local_detail_sizes(run_folder)


def is_elsewhere(stored):
    """Whether the stored review list belongs to another machine."""
    return bool(stored) and stored["machine"] != machine_id()


def replace_own_list(review):
    """Make another machine's review list this machine's own, keeping the replaced file under data/."""
    if os.path.isfile(expert_review.REVIEW_PATH):
        os.makedirs(os.path.dirname(PENDING_PATH), exist_ok=True)
        shutil.copy(expert_review.REVIEW_PATH, time.strftime(REPLACED_LIST_FORMAT))
    expert_review.replace_list(review)


def push(folders, *options):
    """Upload folders with the sync script; raises RunStoreSyncError with its last line when it fails."""
    if not folders:
        return
    completed = subprocess.run([sys.executable, SYNC_SCRIPT, "push", *options, *folders], cwd=PROJECT_ROOT,
                               capture_output=True, text=True, timeout=UPLOAD_TIMEOUT_S)
    if completed.returncode != 0:
        raise RunStoreSyncError(((completed.stderr or completed.stdout).strip().splitlines() or ["the upload failed"])[-1])


def local_detail_sizes(run_folder):
    """{(task id, path in the task folder): size in bytes} of the files a run's detail view opens, on this machine."""
    sizes = {}
    tasks_dir = os.path.join(PROJECT_ROOT, run_folder, run_files.TASKS_DIR)
    for task_id in os.listdir(tasks_dir):
        for detail_folder in DETAIL_FOLDERS:
            for folder, _, names in os.walk(os.path.join(tasks_dir, task_id, detail_folder)):
                for path in (os.path.join(folder, name) for name in names):
                    if not os.path.islink(path):
                        sizes[(task_id, os.path.relpath(path, os.path.join(tasks_dir, task_id)))] = os.path.getsize(path)
    return sizes


def is_still_writing(run_folder):
    """Whether the run is going on: not finished, its process alive, and its files changed not too long ago."""
    root = os.path.join(PROJECT_ROOT, run_folder)
    info = run_files.read_json(os.path.join(root, run_files.RUN_INFO_FILE), {})
    if info.get("finished") is not None or not info.get("pid") or not review_jobs.is_process_alive(int(info["pid"])):
        return False
    newest_change = max(os.path.getmtime(os.path.join(folder, name)) for folder, _, names in os.walk(root) for name in names)
    return time.time() - newest_change < LIVE_RUN_SILENCE_S


def read_pending():
    """{key: label} of the tasks moved to review here that the owner has not been told about."""
    return run_files.read_json(PENDING_PATH, {})


def write_pending(pending):
    """Replace the pending requests."""
    with open(PENDING_PATH + ".tmp", "w") as handle:
        json.dump(pending, handle, indent=1)
    os.replace(PENDING_PATH + ".tmp", PENDING_PATH)


def distinct(folders):
    """The folders without repeats and gaps, in their first order."""
    return [folder for folder in dict.fromkeys(folders) if folder]
