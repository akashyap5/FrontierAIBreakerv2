"""Per-task run records for the history scripts, from the run folder when it is on disk, else from R2.

Run folders move to R2 once a run is finished and checked; the run archive reads what the history scripts need from
there: each task's status.json, its bundle's meta.json and task_prompt.md, and its rollouts.
"""
import fnmatch
import functools
import glob
import json
import os

from orchestrator.run_archive import RunArchive

TASKS_DIR_NAME = "tasks"
STATUS_FILE_NAME = "status.json"
ROLLOUTS_DIR_NAME = "rollouts"
BUNDLE_DIR_NAME = "bundle"
META_FILE_NAME = "meta.json"
PROMPT_FILE_NAME = "task_prompt.md"
JSON_SUFFIX = ".json"


def list_run_ids(runs_dir, name_pattern="*"):
    """Run ids matching name_pattern with a folder under runs_dir or a summary in R2, sorted.
    Brings this machine's copy of the archive up to date first, with the transcripts of the runs it lists."""
    folder_ids = {os.path.basename(path) for path in glob.glob(os.path.join(runs_dir, name_pattern))
                  if os.path.isdir(os.path.join(path, TASKS_DIR_NAME))}
    archive = open_archive()
    archive.refresh()
    stored_ids = {run_id for run_id in archive.run_ids() if fnmatch.fnmatchcase(run_id, name_pattern)}
    archive.download_rollouts(stored_ids - folder_ids)
    return sorted(folder_ids | stored_ids)


def read_run_tasks(runs_dir, run_id):
    """[task record] of one run, by task id: {"task_id", "status", "meta", "prompt_text", "rollouts"}.
    rollouts is [(file name, parsed rollout)] in file-name order; missing files read as None."""
    run_dir = os.path.join(runs_dir, run_id)
    if os.path.isdir(run_dir):
        return [read_folder_task(os.path.join(run_dir, TASKS_DIR_NAME, task_id), task_id)
                for task_id in sorted(os.listdir(os.path.join(run_dir, TASKS_DIR_NAME)))]
    return [read_stored_task(run_id, task_id) for task_id in open_archive().task_ids(run_id)]


def read_folder_task(task_dir, task_id):
    """One task's record read from its folder."""
    rollout_paths = sorted(glob.glob(os.path.join(task_dir, ROLLOUTS_DIR_NAME, "*" + JSON_SUFFIX)))
    return {"task_id": task_id,
            "status": read_json_file(os.path.join(task_dir, STATUS_FILE_NAME)),
            "meta": read_json_file(os.path.join(task_dir, BUNDLE_DIR_NAME, META_FILE_NAME)),
            "prompt_text": read_text_file(os.path.join(task_dir, BUNDLE_DIR_NAME, PROMPT_FILE_NAME)),
            "rollouts": [(os.path.basename(path), read_json_file(path)) for path in rollout_paths]}


def read_stored_task(run_id, task_id):
    """One task's record read from R2 (an unreadable stored rollout reads as None, as on disk)."""
    archive = open_archive()
    record = archive.task_record(run_id, task_id)
    return {"task_id": task_id,
            "status": record["status"],
            "meta": record["meta"],
            "prompt_text": archive.bundle_file(run_id, task_id, PROMPT_FILE_NAME),
            "rollouts": [(file_name, rollout or None) for file_name, rollout in archive.rollouts(run_id, task_id)]}


@functools.lru_cache(maxsize=1)
def open_archive():
    """The shared run archive."""
    return RunArchive()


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
