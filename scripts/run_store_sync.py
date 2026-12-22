"""Move finished run data to Cloudflare R2, check it there, restore it, and free the local copies.

Archived folders (see list_archive_folders): each run folder under runs/, the raw outputs of each breaker loop
(breaker_loop/rounds/<loop>/{runs,checkpoints,bundles,built,...}) and each task bundle folder under
tasks/_ergo_night/. Round state, ledgers, notes and logs stay on disk and in git; the dashboard and the history
scripts read finished runs from data/runs.db (scripts/index_runs.py) once their folders are gone.

Commands (run from any folder; credentials come from the R2_* variables in ~/.zshrc):
  push   [FOLDER ...]          upload new blobs and each folder's manifest (default: every archive folder)
  verify [FOLDER ...]          download every blob of the pushed folders back and check its hash
  clean  [FOLDER ...] --yes    delete checked folders whose files are unchanged since the push
  fetch  FOLDER ... [--into DIR]  restore folders from R2 (into DIR instead of their own place)
  backup FILE NAME             upload one whole file to backups/NAME
  status                       what has been pushed, checked and stored
"""
import argparse
import concurrent.futures
import os
import shutil
import glob
import stat
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
from orchestrator.errors import RunStoreSyncError  # noqa: E402  (needs the repo root on the path)
from orchestrator.r2_ledger import R2Ledger  # noqa: E402
from orchestrator.r2_store import R2Store, hash_file  # noqa: E402

RUNS_DIR = "runs"
ROUNDS_DIR = os.path.join("breaker_loop", "rounds")
TASK_BUNDLES_DIR = os.path.join("tasks", "_ergo_night")
CODE_FOLDERS = (os.path.join(TASK_BUNDLES_DIR, "learnable"),)   # loop code under the bundle folder: stays in git
RUN_TASKS_DIR_NAME = "tasks"                    # a run folder has one; logs/, .ids and empty train folders do not
RAW_ROUND_SUBDIRS = ("runs", "checkpoints", "bundles", "built", "pi_r1", "void_codex_config_flag")
DATA_FOLDERS_LIST = os.path.join("configs", "r2_data_folders.txt")   # task bundles and authoring workspaces
COMMENT_PREFIX = "#"
HASH_WORKERS = 8                                # one per CPU core
TRANSFER_WORKERS = 16                           # uploads and downloads wait on the network, not the CPU
PROGRESS_EVERY_ITEMS = 1000
BYTES_PER_GB = 1e9


def main():
    """Run one command."""
    os.chdir(REPO_ROOT)
    arguments = parse_arguments()
    ledger = R2Ledger()
    if arguments.command == "status":
        return print_status(ledger)
    store = R2Store()
    folders = getattr(arguments, "folders", None) or []
    if arguments.command != "backup" and not folders:
        folders = default_folders(arguments.command, ledger)
    if arguments.command == "push":
        push_folders(folders, store, ledger)
    elif arguments.command == "verify":
        verify_folders(folders, store, ledger)
    elif arguments.command == "clean":
        clean_folders(folders, ledger, arguments.yes)
    elif arguments.command == "fetch":
        fetch_folders(folders, store, arguments.into)
    elif arguments.command == "backup":
        print("uploaded", store.put_backup(arguments.file, arguments.name))


def parse_arguments():
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("push", "verify", "clean", "fetch"):
        command = commands.add_parser(name)
        command.add_argument("folders", nargs="*", help="repo-relative folders (default: all that apply)")
        if name == "clean":
            command.add_argument("--yes", action="store_true", help="really delete (otherwise only report)")
        if name == "fetch":
            command.add_argument("--into", help="restore under this folder instead of the repo")
    backup = commands.add_parser("backup")
    backup.add_argument("file")
    backup.add_argument("name")
    commands.add_parser("status")
    return parser.parse_args()


def default_folders(command, ledger):
    """The folders a command works on when none are named."""
    if command == "push":
        return list_archive_folders()
    if command == "verify":
        return ledger.pushed_folders()
    if command == "clean":
        return [folder for folder in ledger.pushed_folders(is_verified_only=True) if folder not in CODE_FOLDERS]
    raise RunStoreSyncError(f"{command} needs folder names")


def list_archive_folders():
    """Every folder this store holds: run folders, raw breaker-loop outputs, night task bundles and listed data folders."""
    run_folders = [os.path.join(RUNS_DIR, name) for name in sorted(os.listdir(RUNS_DIR))
                   if os.path.isdir(os.path.join(RUNS_DIR, name, RUN_TASKS_DIR_NAME))]
    round_folders = [os.path.join(ROUNDS_DIR, loop, subdir) for loop in sorted(os.listdir(ROUNDS_DIR))
                     for subdir in RAW_ROUND_SUBDIRS if os.path.isdir(os.path.join(ROUNDS_DIR, loop, subdir))]
    bundle_folders = [os.path.join(TASK_BUNDLES_DIR, name) for name in sorted(os.listdir(TASK_BUNDLES_DIR))
                      if os.path.isdir(os.path.join(TASK_BUNDLES_DIR, name))
                      and os.path.join(TASK_BUNDLES_DIR, name) not in CODE_FOLDERS]
    return run_folders + round_folders + bundle_folders + list_data_folders()


def list_data_folders():
    """The folders named (by path or glob) in the data-folder list that exist on disk."""
    with open(DATA_FOLDERS_LIST, encoding="utf-8") as list_file:
        patterns = [line.strip() for line in list_file if line.strip() and not line.startswith(COMMENT_PREFIX)]
    return [folder for pattern in patterns for folder in sorted(glob.glob(pattern)) if os.path.isdir(folder)]


# --- push ------------------------------------------------------------------------------------------------

def push_folders(folders, store, ledger):
    """Hash every file, upload the blobs R2 lacks, then write each folder's manifest."""
    scans = {folder: scan_folder(folder) for folder in folders}
    print(f"scanned {len(scans)} folders, {sum(len(entries) for entries in scans.values())} entries", flush=True)
    fill_hashes(scans, ledger)
    upload_missing_blobs(scans, store, ledger)
    run_in_threads(lambda folder: store.put_manifest(make_manifest(folder, scans[folder])), list(scans),
                   TRANSFER_WORKERS, "manifests")
    for folder, entries in scans.items():
        ledger.record_folder(folder, entries)
    print_status(ledger)


def scan_folder(folder):
    """{path in the folder: entry} for every file and symlink, without following links."""
    entries = {}
    for directory, _, file_names in os.walk(folder):
        for file_name in file_names:
            absolute_path = os.path.join(directory, file_name)
            entries[os.path.relpath(absolute_path, folder)] = scan_entry(absolute_path)
    for directory, directory_names, _ in os.walk(folder):
        for directory_name in directory_names:
            absolute_path = os.path.join(directory, directory_name)
            if os.path.islink(absolute_path):
                entries[os.path.relpath(absolute_path, folder)] = scan_entry(absolute_path)
    return entries


def scan_entry(absolute_path):
    """A symlink's target, or a file's size, modification time and executable bit (hash filled in later)."""
    file_stat = os.lstat(absolute_path)
    if stat.S_ISLNK(file_stat.st_mode):
        return {"symlink": os.readlink(absolute_path)}
    return {"size_bytes": file_stat.st_size, "mtime_ns": file_stat.st_mtime_ns,
            "is_executable": bool(file_stat.st_mode & stat.S_IXUSR), "sha256": None}


def fill_hashes(scans, ledger):
    """Set every file entry's hash, reusing the ledger's when the file is unchanged since the last push."""
    unhashed = []
    for folder, entries in scans.items():
        for path, entry in entries.items():
            if "symlink" not in entry:
                entry["sha256"] = ledger.known_hash(folder, path, entry["size_bytes"], entry["mtime_ns"])
                if entry["sha256"] is None:
                    unhashed.append(entry | {"absolute_path": os.path.join(folder, path), "target": entry})
    hashes = run_in_threads(lambda item: hash_file(item["absolute_path"]), unhashed, HASH_WORKERS, "hashes")
    for item, sha256 in zip(unhashed, hashes):
        item["target"]["sha256"] = sha256


def upload_missing_blobs(scans, store, ledger):
    """Upload each distinct file content R2 does not have yet, once."""
    path_by_hash = {}
    for folder, entries in scans.items():
        for path, entry in entries.items():
            if entry.get("sha256"):
                path_by_hash.setdefault(entry["sha256"], os.path.join(folder, path))
    missing_hashes = sorted(set(path_by_hash) - store.list_blob_hashes())
    print(f"{len(path_by_hash)} distinct files, {len(missing_hashes)} not in R2 yet", flush=True)
    results = run_in_threads(lambda sha256: upload_blob(store, sha256, path_by_hash[sha256]), missing_hashes,
                             TRANSFER_WORKERS, "uploads")
    for sha256, (raw_bytes, stored_bytes) in zip(missing_hashes, results):
        ledger.record_blob(sha256, raw_bytes, stored_bytes)


def upload_blob(store, sha256, absolute_path):
    """Upload one file under its hash, refusing if it changed since it was hashed; (raw bytes, stored bytes)."""
    with open(absolute_path, "rb") as handle:
        content = handle.read()
    if hash_file(absolute_path) != sha256:
        raise RunStoreSyncError(f"{absolute_path} changed while it was being pushed")
    return len(content), store.put_blob(sha256, content)


def make_manifest(folder, entries):
    """The manifest R2 keeps for one folder (no local modification times)."""
    files = {path: ({"symlink": entry["symlink"]} if "symlink" in entry else
                    {"sha256": entry["sha256"], "size_bytes": entry["size_bytes"],
                     "is_executable": entry["is_executable"]})
             for path, entry in entries.items()}
    return {"folder": folder, "pushed_at": time.time(), "files": files}


# --- verify ----------------------------------------------------------------------------------------------

def verify_folders(folders, store, ledger):
    """Check each folder's manifest in R2 against the ledger, then download and check every blob not yet checked."""
    for folder in folders:
        check_manifest_matches_ledger(folder, store.get_manifest(folder), ledger)
    needed = {entry["sha256"] for folder in folders for entry in ledger.folder_entries(folder).values()
              if entry["sha256"]}
    unchecked = sorted(needed - ledger.verified_blob_hashes())
    print(f"{len(needed)} blobs needed, {len(unchecked)} to download and check", flush=True)
    run_in_threads(lambda sha256: bool(store.get_blob(sha256)), unchecked, TRANSFER_WORKERS, "checks",
                   on_result=lambda sha256, _: ledger.mark_blob_verified(sha256))
    verified_hashes = ledger.verified_blob_hashes()
    for folder in folders:
        if all(entry["sha256"] in verified_hashes for entry in ledger.folder_entries(folder).values()
               if entry["sha256"]):
            ledger.mark_folder_verified(folder)
    print(f"verified {len(ledger.pushed_folders(is_verified_only=True))} of {len(ledger.pushed_folders())} "
          "pushed folders", flush=True)


def check_manifest_matches_ledger(folder, manifest, ledger):
    """Raise unless R2's manifest lists exactly the files and hashes the ledger recorded at push."""
    if manifest is None:
        raise RunStoreSyncError(f"{folder}: no manifest in R2")
    if folder not in ledger.pushed_folders():
        raise RunStoreSyncError(f"{folder}: not in the local ledger (push it from this machine first)")
    ledger_entries = ledger.folder_entries(folder)
    for path in set(manifest["files"]) | set(ledger_entries):
        stored = manifest["files"].get(path, {})
        recorded = ledger_entries.get(path, {})
        if stored.get("sha256") != recorded.get("sha256") or stored.get("symlink") != recorded.get("symlink"):
            raise RunStoreSyncError(f"{folder}/{path}: R2 manifest and ledger differ")


# --- clean -----------------------------------------------------------------------------------------------

def clean_folders(folders, ledger, should_delete):
    """Delete checked folders whose files are exactly as pushed; report the rest and the space freed."""
    verified_folders = set(ledger.pushed_folders(is_verified_only=True))
    freed_bytes, deleted_count, kept = 0, 0, []
    for folder in folders:
        reason = unchanged_since_push_problem(folder, ledger) if folder in verified_folders else "not verified"
        if reason:
            kept.append((folder, reason))
            continue
        freed_bytes += folder_size_bytes(folder)
        deleted_count += 1
        if should_delete:
            shutil.rmtree(folder)
    action = "deleted" if should_delete else "would delete"
    print(f"{action} {deleted_count} folders, {freed_bytes / BYTES_PER_GB:.2f} GB; kept {len(kept)}")
    for folder, reason in kept:
        print(f"  kept {folder}: {reason}")


def unchanged_since_push_problem(folder, ledger):
    """Why the folder may not be deleted (missing, added, removed or changed files), or None when it may."""
    if not os.path.isdir(folder):
        return "already gone"
    current = scan_folder(folder)
    recorded = ledger.folder_entries(folder)
    if set(current) != set(recorded):
        return f"{len(set(current) ^ set(recorded))} files added or removed since the push"
    for path, entry in current.items():
        if "symlink" in entry:
            if entry["symlink"] != recorded[path]["symlink"]:
                return f"{path}: symlink changed"
        elif (entry["size_bytes"], entry["mtime_ns"]) != (recorded[path]["size_bytes"], recorded[path]["mtime_ns"]):
            return f"{path}: changed since the push"
    return None


def folder_size_bytes(folder):
    """Bytes of the regular files in a folder."""
    return sum(os.lstat(os.path.join(directory, name)).st_size
               for directory, _, names in os.walk(folder) for name in names
               if not os.path.islink(os.path.join(directory, name)))


# --- fetch -----------------------------------------------------------------------------------------------

def fetch_folders(folders, store, into_dir):
    """Restore folders from their manifests, downloading each distinct blob once."""
    for folder in folders:
        manifest = store.get_manifest(folder)
        if manifest is None:
            raise RunStoreSyncError(f"{folder}: no manifest in R2")
        destination = os.path.join(into_dir, folder) if into_dir else folder
        paths_by_hash = {}
        for path, entry in manifest["files"].items():
            if "symlink" in entry:
                restore_symlink(os.path.join(destination, path), entry["symlink"])
            else:
                paths_by_hash.setdefault(entry["sha256"], []).append((path, entry))
        run_in_threads(lambda sha256: store.get_blob(sha256), sorted(paths_by_hash), TRANSFER_WORKERS, "downloads",
                       on_result=lambda sha256, content: write_copies(destination, paths_by_hash[sha256], content))
        print(f"restored {folder} -> {destination} ({len(manifest['files'])} entries)", flush=True)


def restore_symlink(link_path, target):
    """Recreate one symlink (replacing a stale one)."""
    os.makedirs(os.path.dirname(link_path), exist_ok=True)
    if os.path.lexists(link_path):
        os.remove(link_path)
    os.symlink(target, link_path)


def write_copies(destination, path_entries, content):
    """Write one blob's content to every path that holds it, with its executable bit."""
    for path, entry in path_entries:
        absolute_path = os.path.join(destination, path)
        os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
        with open(absolute_path, "wb") as handle:
            handle.write(content)
        if entry.get("is_executable"):
            os.chmod(absolute_path, os.stat(absolute_path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# --- shared ----------------------------------------------------------------------------------------------

def run_in_threads(work, items, worker_count, label, on_result=None):
    """work(item) for every item on a thread pool, results in item order; with on_result(item, result), which runs
    on this thread as each finishes, results are handed over and not kept (downloads would fill memory).
    Progress prints every PROGRESS_EVERY_ITEMS."""
    results = [None] * len(items)
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as pool:
        futures = {pool.submit(work, item): index for index, item in enumerate(items)}
        for done_count, future in enumerate(concurrent.futures.as_completed(futures), start=1):
            index = futures.pop(future)
            if on_result:
                on_result(items[index], future.result())
            else:
                results[index] = future.result()
            if done_count % PROGRESS_EVERY_ITEMS == 0 or done_count == len(items):
                print(f"  {label}: {done_count}/{len(items)}", flush=True)
    return results


def print_status(ledger):
    """Folders pushed and checked, and the bytes stored for the distinct files."""
    blob_count, raw_bytes, stored_bytes = ledger.blob_totals()
    print(f"folders pushed {len(ledger.pushed_folders())}, verified {len(ledger.pushed_folders(True))}; "
          f"blobs uploaded from here {blob_count}: {raw_bytes / BYTES_PER_GB:.2f} GB distinct content stored as "
          f"{stored_bytes / BYTES_PER_GB:.2f} GB", flush=True)


if __name__ == "__main__":
    main()
