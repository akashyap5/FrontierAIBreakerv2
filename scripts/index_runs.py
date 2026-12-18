"""Copy finished run folders under runs/ into the SQLite run store the dashboard reads.

  python scripts/index_runs.py [--force] [--run RUN_ID ...]

A run is skipped while it is live, and when its folder is unchanged since it was last indexed (unless --force).
Run folders are only read, never changed.
"""
import argparse
import glob
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator import dashboard                              # noqa: E402
from orchestrator.run_store import RunStore                     # noqa: E402

TASKS_DIR = "tasks"
ROLLOUTS_DIR = "rollouts"
GATES_DIR = "gates"
BUNDLE_DIR = "bundle"
PROGRESS_EVERY_RUNS = 25


def main():
    """Index every finished run (or the named ones) and print what was done."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="re-index runs whose folder is unchanged")
    parser.add_argument("--run", action="append", help="index only this run folder (repeatable)")
    args = parser.parse_args()
    store = RunStore(is_writer=True)
    run_names = args.run or [name for name in dashboard.list_run_names()
                             if os.path.isdir(os.path.join(dashboard.RUNS_DIR, name, TASKS_DIR))]
    counts = {"indexed": 0, "unchanged": 0, "live": 0}
    for i, run_name in enumerate(run_names):
        counts[index_run(store, run_name, args.force)] += 1
        if (i + 1) % PROGRESS_EVERY_RUNS == 0:
            print(f"{i + 1}/{len(run_names)} {counts}", flush=True)
    print(f"done: {counts}; store {store.path}")


def index_run(store, run_name, should_force):
    """Store one run folder; returns "indexed", "unchanged" or "live"."""
    run_dir = os.path.join(dashboard.RUNS_DIR, run_name)
    info = dashboard.read_json(os.path.join(run_dir, dashboard.RUN_INFO_FILE))
    if is_live(info):
        return "live"
    fingerprint = folder_fingerprint(run_dir)
    if not should_force and store.fingerprint(run_name) == fingerprint:
        return "unchanged"
    tasks = [read_task(os.path.join(run_dir, TASKS_DIR, task_id), task_id)
             for task_id in sorted(os.listdir(os.path.join(run_dir, TASKS_DIR)))]
    store.replace_run(run_name, info, fingerprint, tasks)
    return "indexed"


def is_live(info):
    """Whether the run is still going (as the dashboard decides it)."""
    info = info or {}
    return info.get("finished") is None and dashboard.is_process_alive(info.get("pid"))


def folder_fingerprint(run_dir):
    """A hash of the path, size and modification time of every file the store copies from the run."""
    digest = hashlib.sha256()
    for path in sorted(copied_paths(run_dir)):
        stat = os.stat(path)
        digest.update(f"{os.path.relpath(path, run_dir)}|{stat.st_size}|{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def copied_paths(run_dir):
    """Every file under the run folder whose content goes into the store."""
    paths = glob.glob(os.path.join(run_dir, dashboard.RUN_INFO_FILE))
    for task_dir in glob.glob(os.path.join(run_dir, TASKS_DIR, "*")):
        for file_name in (dashboard.TASK_STATUS_FILE, dashboard.TASK_SUMMARY_FILE):
            paths += glob.glob(os.path.join(task_dir, file_name))
        for folder in (ROLLOUTS_DIR, GATES_DIR, BUNDLE_DIR, dashboard.BOARD_RENDER_DIR):
            paths += [os.path.join(root, name) for root, _, names in os.walk(os.path.join(task_dir, folder))
                      for name in names]
    return [path for path in paths if os.path.isfile(path)]


def read_task(task_dir, task_id):
    """One task folder as the record RunStore.replace_run takes."""
    return {"task_id": task_id,
            "status": dashboard.read_json(os.path.join(task_dir, dashboard.TASK_STATUS_FILE)),
            "summary": dashboard.read_json(os.path.join(task_dir, dashboard.TASK_SUMMARY_FILE)),
            "meta": dashboard.read_json(os.path.join(task_dir, dashboard.BUNDLE_META_FILE)),
            "board_render": dashboard.read_json(os.path.join(task_dir, dashboard.BOARD_RENDER_DIR,
                                                             dashboard.BOARD_RENDER_INFO_FILE)),
            "attempts": read_rollout_files(task_dir),
            "bundle_files": dashboard.read_bundle_files(os.path.join(task_dir, BUNDLE_DIR)),
            "gate_reports": read_gate_files(os.path.join(task_dir, GATES_DIR)),
            "render_files": read_render_files(os.path.join(task_dir, dashboard.BOARD_RENDER_DIR))}


def read_rollout_files(task_dir):
    """[(file name, attempt summary or None, raw bytes)] for every file in the rollouts folder.
    Only files the dashboard counts as attempts (ROLLOUT_FILE_GLOB) get a summary."""
    rollouts_dir = os.path.join(task_dir, ROLLOUTS_DIR)
    attempt_paths = set(glob.glob(os.path.join(task_dir, dashboard.ROLLOUT_FILE_GLOB)))
    records = []
    for file_name in sorted(os.listdir(rollouts_dir)) if os.path.isdir(rollouts_dir) else []:
        path = os.path.join(rollouts_dir, file_name)
        summary = dashboard.summarize_attempt(path) if path in attempt_paths else None
        with open(path, "rb") as handle:
            records.append((file_name, summary, handle.read()))
    return records


def read_gate_files(gates_dir):
    """[(file name, parsed report or {})] for every file in the gates folder."""
    return [(file_name, dashboard.read_json(os.path.join(gates_dir, file_name), {}))
            for file_name in (sorted(os.listdir(gates_dir)) if os.path.isdir(gates_dir) else [])]


def read_render_files(render_dir):
    """{file name: bytes} for every board render the dashboard serves."""
    files = {}
    for file_name in sorted(os.listdir(render_dir)) if os.path.isdir(render_dir) else []:
        if dashboard.BOARD_RENDER_FILE_PATTERN.match(file_name):
            with open(os.path.join(render_dir, file_name), "rb") as handle:
                files[file_name] = handle.read()
    return files


if __name__ == "__main__":
    main()
