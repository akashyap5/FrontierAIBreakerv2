"""Fetch from R2 the folders a breaker-loop config starts from: its board, starting grader and example task.

  python scripts/fetch_task_data.py CONFIG [CONFIG ...]        CONFIG: a file name in breaker_loop/tasks/, without .json

Folders that are already here are left alone. Needs the R2_* keys (see the README).
"""
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO_ROOT, os.path.join(REPO_ROOT, "scripts")]
from orchestrator import archive_layout  # noqa: E402  (needs the repo root on the path)
from orchestrator.errors import RunStoreSyncError  # noqa: E402
from orchestrator.r2_store import R2Store  # noqa: E402
from run_store_sync import fetch_folders  # noqa: E402

CONFIG_PATH_FORMAT = "breaker_loop/tasks/{name}.json"
TASK_DATA_PREFIX = "tasks/"
HISTORY_KEYS = ("history_prompt", "history_attempts")      # read only with --with-history


def main():
    """Fetch what each named config lacks on this machine."""
    os.chdir(REPO_ROOT)
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    missing = sorted({path for name in sys.argv[1:] for path in missing_paths(name)})
    if not missing:
        print("nothing to fetch: every folder is here")
        return
    try:
        store = R2Store()
        archived = store.list_manifest_folders()
        folders = {path: archive_layout.folder_holding(path, archived) for path in missing}
        fetch_folders(sorted({folder for folder in folders.values() if folder}), store, None)
    except RunStoreSyncError as e:
        sys.exit(str(e))
    not_archived = [path for path, folder in folders.items() if not folder]
    if not_archived:
        sys.exit("not in R2 either: " + ", ".join(not_archived))


def missing_paths(config_name):
    """The task paths a config names that do not exist on this machine."""
    config_path = CONFIG_PATH_FORMAT.format(name=config_name)
    if not os.path.isfile(config_path):
        sys.exit(f"no such config: {config_path}")
    with open(config_path) as handle:
        config = json.load(handle)
    needed = {key: value for key, value in config.items() if key not in HISTORY_KEYS}
    return [text for text in texts_in(needed) if text.startswith(TASK_DATA_PREFIX) and " " not in text and not os.path.exists(text)]


def texts_in(value):
    """Every string inside nested lists and dictionaries."""
    if isinstance(value, str):
        return [value]
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return [text for child in children for text in texts_in(child)]


if __name__ == "__main__":
    main()
