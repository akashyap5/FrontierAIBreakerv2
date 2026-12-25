"""One run's summary document for R2: everything the run list shows, and where the rest of the run's files are.

  {"run_id", "info": run.json, "bundle_dir", "tasks": [{"task_id", "status", "summary", "meta", "board_render",
   "attempts": [{"file_name", "summary"}], "files": {path in the task folder: {"sha256", "size_bytes"}}}]}

"files" lists the transcripts, gate reports, bundle files and board images the detail view opens, by the hash their
content is stored under, so opening a run needs no other lookup. A summary is written after everything it points to.
"""
import glob
import os

from orchestrator import run_files

SUMMARY_PREFIX = "summaries/"
SUMMARY_SUFFIX = ".json"
DETAIL_FOLDERS = (run_files.ROLLOUTS_DIR, run_files.GATES_DIR, run_files.BUNDLE_DIR, run_files.BOARD_RENDER_DIR)
SUMMARIZED_FILES = (run_files.TASK_STATUS_FILE, run_files.TASK_SUMMARY_FILE, "bundle/meta.json", "board_render/render.json")


def summary_key(run_id):
    """The object key of one run's summary."""
    return SUMMARY_PREFIX + run_id + SUMMARY_SUFFIX


def build_summary(run_id, run_dir, manifest_files, bundle_dir):
    """The summary of a run from its folder (or a copy with only the files is_summarized names) and its manifest."""
    task_ids = sorted({path.split("/")[1] for path in manifest_files if path.startswith(run_files.TASKS_DIR + "/")})
    return {"run_id": run_id, "info": run_files.read_json(os.path.join(run_dir, run_files.RUN_INFO_FILE)),
            "bundle_dir": bundle_dir,
            "tasks": [summarize_task(os.path.join(run_dir, run_files.TASKS_DIR, task_id), task_id, manifest_files)
                      for task_id in task_ids]}


def summarize_task(task_dir, task_id, manifest_files):
    """One task's part of the summary."""
    return {"task_id": task_id,
            "status": run_files.read_json(os.path.join(task_dir, run_files.TASK_STATUS_FILE)),
            "summary": run_files.read_json(os.path.join(task_dir, run_files.TASK_SUMMARY_FILE)),
            "meta": run_files.read_json(os.path.join(task_dir, run_files.BUNDLE_META_FILE)),
            "board_render": run_files.read_json(os.path.join(task_dir, run_files.BOARD_RENDER_DIR, run_files.BOARD_RENDER_INFO_FILE)),
            "attempts": summarize_attempts(task_dir), "files": detail_files(task_id, manifest_files)}


def summarize_attempts(task_dir):
    """[{"file_name", "summary"}] for every file in the rollouts folder; only attempts have a summary."""
    attempt_paths = set(glob.glob(os.path.join(glob.escape(task_dir), run_files.ROLLOUT_FILE_GLOB)))
    rollouts_dir = os.path.join(task_dir, run_files.ROLLOUTS_DIR)
    paths = [os.path.join(rollouts_dir, name) for name in sorted(os.listdir(rollouts_dir))] if os.path.isdir(rollouts_dir) else []
    return [{"file_name": os.path.basename(path), "summary": run_files.summarize_attempt(path) if path in attempt_paths else None}
            for path in paths]


def detail_files(task_id, manifest_files):
    """The task's files that the detail view opens, by their path in the task folder."""
    prefix = f"{run_files.TASKS_DIR}/{task_id}/"
    return {path[len(prefix):]: {"sha256": entry["sha256"], "size_bytes": entry["size_bytes"]}
            for path, entry in manifest_files.items()
            if path.startswith(prefix) and path[len(prefix):].split("/")[0] in DETAIL_FOLDERS and "sha256" in entry}


def is_summarized(path):
    """Whether build_summary reads this file of the run folder."""
    parts = path.split("/", 2)
    if len(parts) < 3 or parts[0] != run_files.TASKS_DIR:
        return path == run_files.RUN_INFO_FILE
    return parts[2] in SUMMARIZED_FILES or parts[2].startswith(run_files.ROLLOUTS_DIR + "/")
