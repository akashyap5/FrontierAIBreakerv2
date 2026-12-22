"""Per-task run records for the history scripts, from the run folder when it is on disk, else from the run store.

Run folders move to R2 once a run is finished and checked; the SQLite run store (data/runs.db) keeps what the
history scripts need: each task's status.json, its bundle's meta.json and task_prompt.md, and its rollouts.
"""
import fnmatch
import glob
import json
import os

from orchestrator.run_store import RunStore

TASKS_DIR_NAME = "tasks"
STATUS_FILE_NAME = "status.json"
ROLLOUTS_DIR_NAME = "rollouts"
BUNDLE_DIR_NAME = "bundle"
META_FILE_NAME = "meta.json"
PROMPT_FILE_NAME = "task_prompt.md"
JSON_SUFFIX = ".json"


def list_run_ids(runs_dir, name_pattern="*"):
    """Run ids matching name_pattern with a folder under runs_dir or a row in the run store, sorted."""
    folder_ids = {os.path.basename(path) for path in glob.glob(os.path.join(runs_dir, name_pattern))
                  if os.path.isdir(os.path.join(path, TASKS_DIR_NAME))}
    stored_ids = {run_id for run_id in open_store().run_ids()
                  if fnmatch.fnmatchcase(run_id, name_pattern)}
    return sorted(folder_ids | stored_ids)


def read_run_tasks(runs_dir, run_id):
    """[task record] of one run, by task id: {"task_id", "status", "meta", "prompt_text", "rollouts"}.
    rollouts is [(file name, parsed rollout)] in file-name order; missing files read as None."""
    run_dir = os.path.join(runs_dir, run_id)
    if os.path.isdir(run_dir):
        return [read_folder_task(os.path.join(run_dir, TASKS_DIR_NAME, task_id), task_id)
                for task_id in sorted(os.listdir(os.path.join(run_dir, TASKS_DIR_NAME)))]
    return [read_stored_task(run_id, task_id) for task_id in open_store().task_ids(run_id)]


def read_folder_task(task_dir, task_id):
    """One task's record read from its folder."""
    rollout_paths = sorted(glob.glob(os.path.join(task_dir, ROLLOUTS_DIR_NAME, "*" + JSON_SUFFIX)))
    return {"task_id": task_id,
            "status": read_json_file(os.path.join(task_dir, STATUS_FILE_NAME)),
            "meta": read_json_file(os.path.join(task_dir, BUNDLE_DIR_NAME, META_FILE_NAME)),
            "prompt_text": read_text_file(os.path.join(task_dir, BUNDLE_DIR_NAME, PROMPT_FILE_NAME)),
            "rollouts": [(os.path.basename(path), read_json_file(path)) for path in rollout_paths]}


def read_stored_task(run_id, task_id):
    """One task's record read from the run store (an unreadable stored rollout reads as None, as on disk)."""
    store = open_store()
    bundle_files = store.bundle_files(run_id, task_id)
    return {"task_id": task_id,
            "status": store.task_record(run_id, task_id)["status"],
            "meta": parse_json_text(bundle_files.get(META_FILE_NAME)),
            "prompt_text": bundle_files.get(PROMPT_FILE_NAME),
            "rollouts": [(file_name, rollout or None) for file_name, rollout in store.rollouts(run_id, task_id)]}


_store = {"store": None}


def open_store():
    """The shared read-only run store."""
    if _store["store"] is None:
        _store["store"] = RunStore()
    return _store["store"]


def read_json_file(path):
    """The parsed JSON file, or None when it is missing or unreadable."""
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def read_text_file(path):
    """The file's text, or None when it is missing."""
    try:
        with open(path) as handle:
            return handle.read()
    except OSError:
        return None


def parse_json_text(text):
    """Parsed JSON text, or None when it is missing or unreadable."""
    try:
        return json.loads(text) if text is not None else None
    except ValueError:
        return None
