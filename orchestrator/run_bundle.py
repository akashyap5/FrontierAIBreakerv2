"""The task bundle behind an outside run: where it is on disk, its files, and restoring it from R2 when it is gone.

An outside run (run.json "source") is the output folder of one solver attempt in the model's own harness; the
bundle_dir.txt in that folder names the task bundle the solver was given. Finished folders are kept in R2 and may be
deleted locally (scripts/run_store_sync.py); fetching runs that script's "fetch" in a background thread.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

from orchestrator.errors import RunBundleError, RunStoreSyncError
from orchestrator.r2_cache import R2Cache

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_FOLDER_NAMES = ("ee-rlvr-project", os.path.basename(PROJECT_ROOT))   # stored paths were written on the Mac
BUNDLE_DIR_FILE = "bundle_dir.txt"
BUNDLE_DIRS_CACHE_PATH = os.path.join(PROJECT_ROOT, "data", "run_bundle_dirs.json")   # run id -> bundle, read from R2
SYNC_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "run_store_sync.py")
FETCH_STAGING_DIR = os.path.join(PROJECT_ROOT, "data")   # downloads land here first, then move into place whole
SKIPPED_FOLDER_NAMES = ("__pycache__", ".git")
FETCH_TIMEOUT_S = 1800                 # a 140 MB bundle takes about a minute; this only stops a hung download
FETCH_MESSAGE_MAX_CHARS = 600
MISSING_KEYS_HINT = "start the dashboard from a shell where the R2_* variables are set (make dashboard)"

_fetch_lock = threading.Lock()
_fetch_states = {}                     # run id -> {"state": "running" | "done" | "failed", "message": text}


def bundle_status(run_id, run_info):
    """{bundle_dir (repo-relative or None), is_local, fetch} for an outside run, or None for other runs and for
    outside runs whose output folder was outside the repo (early scratch runs: their bundle is not recorded)."""
    bundle_dir = known_bundle_dir(run_id, run_info) if run_info.get("source") else None
    if not bundle_dir and not repo_relative_path(run_info.get("source")):
        return None
    is_local = bool(bundle_dir) and os.path.isdir(os.path.join(PROJECT_ROOT, bundle_dir))
    with _fetch_lock:
        fetch = dict(_fetch_states[run_id]) if run_id in _fetch_states else None
    return {"bundle_dir": bundle_dir, "is_local": is_local, "fetch": fetch}


def known_bundle_dir(run_id, run_info):
    """The bundle named by the run's bundle_dir.txt when its output folder is on disk, else the one its summary in R2
    names, else the one cached from R2."""
    output_dir = repo_relative_path(run_info.get("source"))
    if output_dir:
        bundle_dir_file = os.path.join(PROJECT_ROOT, output_dir, BUNDLE_DIR_FILE)
        if os.path.isfile(bundle_dir_file):
            with open(bundle_dir_file) as handle:
                return repo_relative_path(handle.read().strip())
    return run_info.get("bundle_dir") or read_bundle_dir_cache().get(run_id)


def repo_relative_path(path):
    """A stored absolute (or ~/) path as a path inside this repo, or None when it points outside it."""
    if not path:
        return None
    parts = path.replace("\\", "/").split("/")
    for i, part in enumerate(parts):
        if part in REPO_FOLDER_NAMES and i + 1 < len(parts):
            return "/".join(parts[i + 1:])
    return None


def read_bundle_dir_cache():
    """{run id: bundle dir} learned from R2 for runs whose output folder is not on disk."""
    try:
        with open(BUNDLE_DIRS_CACHE_PATH) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


# ---- bundle files ------------------------------------------------------------------------------------------
def list_bundle_files(bundle_dir):
    """[{path, size_bytes}] for every file in a local bundle, sorted by path."""
    root = os.path.join(PROJECT_ROOT, bundle_dir)
    files = []
    for folder, folder_names, file_names in os.walk(root):
        folder_names[:] = sorted(name for name in folder_names if name not in SKIPPED_FOLDER_NAMES)
        for file_name in file_names:
            path = os.path.join(folder, file_name)
            if os.path.isfile(path):
                files.append({"path": os.path.relpath(path, root).replace(os.sep, "/"), "size_bytes": os.path.getsize(path)})
    return sorted(files, key=lambda entry: entry["path"])


def read_bundle_file(bundle_dir, relative_path, max_chars):
    """The start of one bundle file as text; refuses paths that leave the bundle."""
    root = os.path.realpath(os.path.join(PROJECT_ROOT, bundle_dir))
    path = os.path.realpath(os.path.join(root, relative_path))
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        raise RunBundleError(f"no such file in the bundle: {relative_path}")
    with open(path, errors="replace") as handle:
        return handle.read(max_chars)


# ---- fetching from R2 --------------------------------------------------------------------------------------
def start_fetch(runs):
    """Restore the bundles of these runs ({run id: run info}) in one background thread; returns the run ids queued."""
    queued_ids = []
    with _fetch_lock:
        for run_id in runs:
            if (_fetch_states.get(run_id) or {}).get("state") != "running":
                _fetch_states[run_id] = {"state": "running", "message": "waiting to fetch"}
                queued_ids.append(run_id)
    if queued_ids:
        threading.Thread(target=fetch_runs, args=({run_id: runs[run_id] for run_id in queued_ids},), daemon=True).start()
    return queued_ids


def fetch_runs(runs):
    """Fetch each run's bundle in turn, recording done or failed per run."""
    for run_id, run_info in runs.items():
        try:
            message = fetch_bundle(run_id, run_info)
            set_fetch_state(run_id, "done", message)
        except (RunBundleError, RunStoreSyncError, OSError, subprocess.SubprocessError) as e:
            set_fetch_state(run_id, "failed", str(e)[-FETCH_MESSAGE_MAX_CHARS:])


def set_fetch_state(run_id, state, message):
    """Record where one run's fetch stands."""
    with _fetch_lock:
        _fetch_states[run_id] = {"state": state, "message": message}


def fetch_bundle(run_id, run_info):
    """Restore the run's bundle folder from R2 unless it is already on disk; returns a one-line result."""
    bundle_dir = known_bundle_dir(run_id, run_info) or read_bundle_dir_from_r2(run_id, run_info)
    if os.path.isdir(os.path.join(PROJECT_ROOT, bundle_dir)):
        return f"{bundle_dir} is on disk"
    set_fetch_state(run_id, "running", f"downloading {bundle_dir}")
    return ensure_local(bundle_dir)


def ensure_local(path):
    """Restore the archived folder holding this repo path from R2 unless the path is on disk; a one-line result."""
    if os.path.exists(os.path.join(PROJECT_ROOT, path)):
        return f"{path} is on disk"
    folder = pushed_folder_holding(path)
    with tempfile.TemporaryDirectory(dir=FETCH_STAGING_DIR, prefix="fetch_") as staging_dir:
        completed = subprocess.run([sys.executable, SYNC_SCRIPT, "fetch", folder, "--into", staging_dir], cwd=PROJECT_ROOT,
                                   capture_output=True, text=True, timeout=FETCH_TIMEOUT_S)
        if completed.returncode != 0:
            raise RunBundleError(fetch_failure_message(completed))
        move_into_place(os.path.join(staging_dir, folder), os.path.join(PROJECT_ROOT, folder))
    return f"restored {folder}"


def move_into_place(staged_folder, destination):
    """Move a completely downloaded folder to its own place, so a half-done fetch never looks like a bundle."""
    if os.path.exists(destination):
        raise RunBundleError(f"{os.path.relpath(destination, PROJECT_ROOT)} appeared on disk during the fetch; left as it is")
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    shutil.move(staged_folder, destination)


def fetch_failure_message(completed):
    """The fetch script's error, with a hint when the R2 keys are missing."""
    output = (completed.stderr or completed.stdout or "").strip()
    hint = f" ({MISSING_KEYS_HINT})" if "R2_" in output else ""
    return output.splitlines()[-1] + hint if output else f"fetch exited with code {completed.returncode}"


def read_bundle_dir_from_r2(run_id, run_info):
    """Read the run's bundle_dir.txt out of R2 (its output folder is not on disk) and cache the answer."""
    from orchestrator.r2_store import R2Store   # needs boto3 and the R2 keys: only loaded when fetching
    output_dir = repo_relative_path(run_info.get("source"))
    if not output_dir:
        raise RunBundleError("the run's output folder is outside this repo, so its bundle is unknown")
    folder = pushed_folder_holding(output_dir)
    try:
        store = R2Store()
    except RunStoreSyncError as e:
        raise RunBundleError(f"{e} ({MISSING_KEYS_HINT})") from e
    sha256 = stored_hashes(store.get_manifest(folder)).get(f"{output_dir}/{BUNDLE_DIR_FILE}"[len(folder) + 1:])
    if not sha256:
        raise RunBundleError(f"{output_dir} has no {BUNDLE_DIR_FILE} in R2")
    bundle_dir = repo_relative_path(store.get_blob(sha256).decode().strip())
    cache_bundle_dir(run_id, bundle_dir)
    return bundle_dir


def pushed_folder_holding(path):
    """The folder archived in R2 that contains this repo path (listed again when another machine may have added it)."""
    cache = R2Cache()
    try:
        for list_folders in (cache.archived_folders, cache.refresh_archived_folders):
            holders = [folder for folder in list_folders() if path == folder or path.startswith(folder + "/")]
            if holders:
                return max(holders, key=len)
    except RunStoreSyncError as e:
        raise RunBundleError(f"{e} ({MISSING_KEYS_HINT})") from e
    raise RunBundleError(f"{path} was never pushed to R2")


def stored_hashes(manifest):
    """{path in the folder: content hash} of an archived folder, with links to its own files and folders followed (a
    resumed run's merged output links to its parts)."""
    files = manifest["files"]
    hashes = {path: entry["sha256"] for path, entry in files.items() if "sha256" in entry}
    for link_path, entry in files.items():
        target = (repo_relative_path(entry.get("symlink")) or "") + "/"
        if target.startswith(manifest["folder"] + "/"):
            inner_target = target[len(manifest["folder"]) + 1:]
            hashes |= {(link_path + "/" + path[len(inner_target):]).rstrip("/"): entry["sha256"] for path, entry in files.items()
                       if (path + "/").startswith(inner_target) and "sha256" in entry}
    return hashes


def cache_bundle_dir(run_id, bundle_dir):
    """Remember a run's bundle dir read from R2, so the next status check needs no download."""
    cache = read_bundle_dir_cache()
    cache[run_id] = bundle_dir
    with open(BUNDLE_DIRS_CACHE_PATH, "w") as handle:
        json.dump(cache, handle, indent=1, sort_keys=True)
