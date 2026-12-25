"""Which folders of the repo are archived in R2, each as one unit with its own manifest.

Every run folder under runs/, the raw outputs of each breaker loop, each re-author round as a whole (its regraded boards
are shown in the dashboard), each task bundle folder under tasks/_ergo_night/, and the data folders named in
configs/r2_data_folders.txt. Paths are relative to the repo root.
"""
import glob
import os
import re

from orchestrator import review_jobs, run_files

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS_DIR = "runs"
ROUNDS_DIR = os.path.join("breaker_loop", "rounds")
TASK_BUNDLES_DIR = os.path.join("tasks", "_ergo_night")
CODE_FOLDERS = (os.path.join(TASK_BUNDLES_DIR, "learnable"),)   # loop code under the bundle folder: stays in git
RAW_ROUND_SUBDIRS = ("runs", "checkpoints", "bundles", "built", "pi_r1", "void_codex_config_flag")
REAUTHOR_ROUND = re.compile(r"_rfix\d+$")   # a re-author job's round: archived whole, once its job has ended
DATA_FOLDERS_LIST = os.path.join(PROJECT_ROOT, "configs", "r2_data_folders.txt")   # task bundles and authoring workspaces
COMMENT_PREFIX = "#"


def list_archive_folders():
    """Every folder on this machine that belongs in R2."""
    return list_run_folders() + list_round_folders() + list_bundle_folders() + list_data_folders()


def list_run_folders():
    """Run folders (logs/, .ids and empty train folders have no tasks and are left out)."""
    return [folder for folder in subfolders(RUNS_DIR) if is_folder(os.path.join(folder, run_files.TASKS_DIR))]


def list_round_folders():
    """The raw outputs of each breaker loop, and whole re-author rounds whose job has ended."""
    folders = []
    for round_folder in subfolders(ROUNDS_DIR):
        if not REAUTHOR_ROUND.search(round_folder):
            folders += [os.path.join(round_folder, name) for name in RAW_ROUND_SUBDIRS if is_folder(os.path.join(round_folder, name))]
        elif review_jobs.read_status(round_folder).get("state") not in review_jobs.LIVE_STATES:
            folders.append(round_folder)
    return folders


def list_bundle_folders():
    """Task bundle folders."""
    return [folder for folder in subfolders(TASK_BUNDLES_DIR) if folder not in CODE_FOLDERS]


def list_data_folders():
    """The folders named (by path or glob) in the data-folder list that exist on disk."""
    with open(DATA_FOLDERS_LIST, encoding="utf-8") as list_file:
        patterns = [line.strip() for line in list_file if line.strip() and not line.startswith(COMMENT_PREFIX)]
    return [os.path.relpath(path, PROJECT_ROOT) for pattern in patterns
            for path in sorted(glob.glob(os.path.join(PROJECT_ROOT, pattern))) if os.path.isdir(path)]


def folder_holding(path, folders):
    """The one of these folders that is or contains a repo path (the innermost), or None."""
    holders = [folder for folder in folders if path == folder or path.startswith(folder + "/")]
    return max(holders, key=len, default=None)


def run_id_of(folder):
    """The run id when this is a run folder, else None."""
    parent, name = os.path.split(folder)
    return name if parent == RUNS_DIR else None


def subfolders(folder):
    """The folders directly inside a repo folder, by name."""
    path = os.path.join(PROJECT_ROOT, folder)
    return [os.path.join(folder, name) for name in (sorted(os.listdir(path)) if os.path.isdir(path) else [])
            if os.path.isdir(os.path.join(path, name))]


def is_folder(folder):
    """Whether a repo folder is on this machine."""
    return os.path.isdir(os.path.join(PROJECT_ROOT, folder))
