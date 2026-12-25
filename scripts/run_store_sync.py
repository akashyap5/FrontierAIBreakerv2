"""Move finished run data to Cloudflare R2, check it there, restore it, and free the local copies.

Which folders are archived: orchestrator/archive_layout.py. Round state, ledgers, notes and logs stay on disk and in git.
Pushing a run folder also writes the run's summary, and with it the run shows up in the dashboard of every machine.

Commands (run from any folder; credentials come from the R2_* variables in ~/.zshrc):
  push   [FOLDER ...]          upload new file contents, each folder's manifest, then run summaries (default: every
                               archive folder). Leaves out files that hold an API key. Refuses a folder that another machine pushed with other contents.
  verify [FOLDER ...]          download the pushed folders back and check every file (default: those not yet checked)
  clean  [FOLDER ...] --yes    delete checked folders whose files are the same as in R2 (default: every checked one)
  fetch  FOLDER ... [--into DIR]  restore folders from R2 (into DIR instead of their own place)
  summarize [RUN_ID ...]       write run summaries again from what is in R2 (default: runs that have none)
  backup FILE NAME             upload one whole file to backups/NAME
  status                       how much is stored and checked
"""
import argparse
import concurrent.futures
import os
import shutil
import stat
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
from orchestrator import archive_layout, run_bundle, run_files, run_summary  # noqa: E402  (needs the repo root on the path)
from orchestrator.errors import RunBundleError, RunStoreSyncError  # noqa: E402
from orchestrator.key_check import holds_key  # noqa: E402
from orchestrator.machine_id import machine_id  # noqa: E402
from orchestrator.r2_store import BLOB_PREFIX, R2Store, files_digest, hash_file, verified_key  # noqa: E402

HASH_WORKERS = 8                                # one per CPU core
TRANSFER_WORKERS = 16                           # uploads and downloads wait on the network, not the CPU
PROGRESS_EVERY_ITEMS = 1000
BYTES_PER_GB = 1e9


def main():
    """Run one command."""
    os.chdir(REPO_ROOT)
    arguments = parse_arguments()
    store = R2Store()
    if arguments.command == "push":
        push_folders(arguments.folders or archive_layout.list_archive_folders(), store, arguments.keep_others)
    elif arguments.command == "verify":
        verify_folders(arguments.folders or unverified_folders(store), store)
    elif arguments.command == "clean":
        clean_folders(arguments.folders or cleanable_folders(store), store, arguments.yes)
    elif arguments.command == "fetch":
        fetch_folders(arguments.folders, store, arguments.into)
    elif arguments.command == "summarize":
        summarize_runs(arguments.run_ids or runs_without_summary(store), store)
    elif arguments.command == "backup":
        print("uploaded", store.put_backup(arguments.file, arguments.name))
    else:
        print_status(store)


def parse_arguments():
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("push", "verify", "clean"):
        command = commands.add_parser(name)
        command.add_argument("folders", nargs="*", help="repo-relative folders (default: all that apply)")
        if name == "push":
            command.add_argument("--keep-others", action="store_true", help="skip folders that another machine pushed")
        if name == "clean":
            command.add_argument("--yes", action="store_true", help="really delete (otherwise only list)")
    fetch = commands.add_parser("fetch")
    fetch.add_argument("folders", nargs="+", help="repo-relative folders")
    fetch.add_argument("--into", help="restore under this folder instead")
    summarize = commands.add_parser("summarize")
    summarize.add_argument("run_ids", nargs="*", help="run ids (default: archived runs without a summary)")
    backup = commands.add_parser("backup")
    backup.add_argument("file")
    backup.add_argument("name")
    commands.add_parser("status")
    return parser.parse_args()


# --- push ------------------------------------------------------------------------------------------------

def push_folders(folders, store, should_keep_others=False):
    """Hash every file, upload the contents R2 lacks, then write each folder's manifest and each run's summary."""
    folders = [os.path.normpath(folder) for folder in folders]
    if should_keep_others:
        folders = [folder for folder in folders if folder_owner(folder, store) in (None, machine_id())]
    scans = {folder: scan_folder(folder) for folder in folders}
    print(f"scanned {len(scans)} folders, {sum(len(entries) for entries in scans.values())} entries", flush=True)
    fill_hashes(scans)
    missing_paths = find_missing_blobs(scans, store)
    leave_out_keys(scans, missing_paths)
    manifests = {folder: make_manifest(folder, entries) for folder, entries in scans.items()}
    is_changed = dict(zip(manifests, run_in_threads(lambda manifest: check_ownership(manifest, store), list(manifests.values()),
                                                    TRANSFER_WORKERS, "folders compared")))
    run_in_threads(lambda sha256: upload_blob(store, sha256, missing_paths[sha256]), sorted(missing_paths), TRANSFER_WORKERS, "uploads")
    changed = [manifest for folder, manifest in manifests.items() if is_changed[folder]]
    run_in_threads(lambda manifest: put_changed_manifest(manifest, store), changed, TRANSFER_WORKERS, "manifests")
    for folder, manifest in manifests.items():
        if archive_layout.run_id_of(folder):
            put_local_summary(archive_layout.run_id_of(folder), folder, manifest, store)
    print(f"pushed {len(folders)} folders, {len(changed)} of them new or changed", flush=True)


def check_ownership(manifest, store):
    """Whether R2 lacks this version of the folder; raises when another machine's different version is there."""
    stored = store.get_manifest(manifest["folder"])
    if stored is not None and files_digest(stored) == files_digest(manifest):
        return False
    if stored is not None and folder_owner(manifest["folder"], store) not in (None, machine_id()):
        raise RunStoreSyncError(f"{manifest['folder']}: another machine pushed a different folder with this name; "
                                "rename this one (or its loop) and push again")
    return True


def folder_owner(folder, store):
    """The id of the machine that pushed a folder, or None when it is not in R2 (folders pushed before machines had
    ids name theirs in the verified mark)."""
    manifest = store.get_manifest(folder) or {}
    return manifest.get("machine") or (store.get_verified_mark(folder) or {}).get("machine")


def put_changed_manifest(manifest, store):
    """Write a new version of a folder's manifest; an earlier check no longer counts."""
    store.delete_key(verified_key(manifest["folder"]))
    store.put_manifest(manifest)


def put_local_summary(run_id, folder, manifest, store):
    """Write the summary of a run that was just pushed from this machine."""
    info = run_files.read_json(os.path.join(folder, run_files.RUN_INFO_FILE)) or {}
    summary = run_summary.build_summary(run_id, folder, manifest["files"], find_bundle_dir(run_id, info))
    store.put_json(run_summary.summary_key(run_id), summary)


def find_bundle_dir(run_id, info):
    """The task bundle an outside run was given, or None (our own runs hold theirs; some early runs named none)."""
    if not info.get("source"):
        return None
    try:
        return run_bundle.known_bundle_dir(run_id, info) or run_bundle.read_bundle_dir_from_r2(run_id, info)
    except RunBundleError:
        return None


def scan_folder(folder):
    """{path in the folder: entry} for every file and symlink, without following links."""
    entries = {}
    for directory, directory_names, file_names in os.walk(folder):
        links = [name for name in directory_names if os.path.islink(os.path.join(directory, name))]
        for name in file_names + links:
            absolute_path = os.path.join(directory, name)
            entries[os.path.relpath(absolute_path, folder)] = scan_entry(absolute_path)
    return entries


def scan_entry(absolute_path):
    """A symlink's target, or a file's size and executable bit (hash filled in later)."""
    file_stat = os.lstat(absolute_path)
    if stat.S_ISLNK(file_stat.st_mode):
        return {"symlink": os.readlink(absolute_path)}
    return {"size_bytes": file_stat.st_size, "is_executable": bool(file_stat.st_mode & stat.S_IXUSR), "sha256": None}


def fill_hashes(scans):
    """Set every file entry's hash."""
    unhashed = [(os.path.join(folder, path), entry) for folder, entries in scans.items()
                for path, entry in entries.items() if "symlink" not in entry]
    hashes = run_in_threads(lambda item: hash_file(item[0]), unhashed, HASH_WORKERS, "hashes")
    for (_, entry), sha256 in zip(unhashed, hashes):
        entry["sha256"] = sha256


def find_missing_blobs(scans, store):
    """{hash: one path with that content} of every distinct file content R2 does not have yet."""
    path_by_hash = {}
    for folder, entries in scans.items():
        for path, entry in entries.items():
            if "sha256" in entry:
                path_by_hash.setdefault(entry["sha256"], os.path.join(folder, path))
    missing_hashes = set(path_by_hash) - store.list_blob_hashes()
    print(f"{len(path_by_hash)} distinct files, {len(missing_hashes)} not in R2 yet", flush=True)
    return {sha256: path_by_hash[sha256] for sha256 in missing_hashes}


def leave_out_keys(scans, missing_paths):
    """Drop files that hold an API key from the upload and from the folder's manifest; they stay on this machine, and
    clean then keeps their folder."""
    hashes = list(missing_paths)
    held = run_in_threads(lambda sha256: file_holds_key(missing_paths[sha256]), hashes, HASH_WORKERS, "key checks")
    key_hashes = {sha256 for sha256, is_held in zip(hashes, held) if is_held}
    for sha256 in key_hashes:
        del missing_paths[sha256]
    for folder, entries in scans.items():
        for path in [path for path, entry in entries.items() if entry.get("sha256") in key_hashes]:
            print(f"  left out, holds an API key: {os.path.join(folder, path)}", flush=True)
            del entries[path]


def file_holds_key(absolute_path):
    """Whether a file's content holds an API key."""
    with open(absolute_path, "rb") as handle:
        return holds_key(handle.read())


def upload_blob(store, sha256, absolute_path):
    """Upload one file under its hash, refusing if it changed since it was hashed."""
    with open(absolute_path, "rb") as handle:
        content = handle.read()
    if hash_file(absolute_path) != sha256:
        raise RunStoreSyncError(f"{absolute_path} changed while it was being pushed")
    store.put_blob(sha256, content)


def make_manifest(folder, entries):
    """The manifest R2 keeps for one folder."""
    return {"folder": folder, "pushed_at": time.time(), "machine": machine_id(), "files": entries}


# --- summaries -------------------------------------------------------------------------------------------

def runs_without_summary(store):
    """Archived runs that have no summary yet."""
    summarized = {key[len(run_summary.SUMMARY_PREFIX):-len(run_summary.SUMMARY_SUFFIX)]
                  for key in store.list_keys(run_summary.SUMMARY_PREFIX)}
    archived = {archive_layout.run_id_of(folder) for folder in store.list_manifest_folders()} - {None}
    return sorted(archived - summarized)


def summarize_runs(run_ids, store):
    """Write each run's summary from its files in R2."""
    print(f"{len(run_ids)} runs to summarize", flush=True)
    run_in_threads(lambda run_id: summarize_archived_run(run_id, store), run_ids, TRANSFER_WORKERS, "summaries")


def summarize_archived_run(run_id, store):
    """One archived run's summary, from a temporary copy of the few files it is built from."""
    manifest = store.get_manifest(os.path.join(archive_layout.RUNS_DIR, run_id))
    if manifest is None:
        raise RunStoreSyncError(f"{run_id}: not in R2")
    with tempfile.TemporaryDirectory() as run_dir:
        for path, entry in manifest["files"].items():
            if run_summary.is_summarized(path) and "sha256" in entry:
                write_copies(run_dir, [(path, entry)], store.get_blob(entry["sha256"]))
        info = run_files.read_json(os.path.join(run_dir, run_files.RUN_INFO_FILE)) or {}
        summary = run_summary.build_summary(run_id, run_dir, manifest["files"], find_bundle_dir(run_id, info))
    store.put_json(run_summary.summary_key(run_id), summary)


# --- verify ----------------------------------------------------------------------------------------------

def unverified_folders(store):
    """Folders pushed but not checked since."""
    return sorted(set(store.list_manifest_folders()) - set(store.list_verified_folders()))


def verify_folders(folders, store):
    """Download every file of the folders and check its hash, then mark each folder as verified."""
    manifests = [stored_manifest(folder, store) for folder in folders]
    needed = sorted({entry["sha256"] for manifest in manifests for entry in manifest["files"].values() if "sha256" in entry})
    print(f"{len(folders)} folders, {len(needed)} files to download and check", flush=True)
    run_in_threads(lambda sha256: bool(store.get_compressed_blob(sha256)), needed, TRANSFER_WORKERS, "checks")
    for manifest in manifests:
        store.put_verified_mark(manifest["folder"], {"machine": manifest.get("machine"), "verified_at": time.time(),
                                                     "files_digest": files_digest(manifest)})
    print(f"verified {len(folders)} folders", flush=True)


def stored_manifest(folder, store):
    """The folder's manifest; raises when it was never pushed."""
    manifest = store.get_manifest(os.path.normpath(folder))
    if manifest is None:
        raise RunStoreSyncError(f"{folder}: no manifest in R2")
    return manifest


# --- clean -----------------------------------------------------------------------------------------------

def cleanable_folders(store):
    """Verified folders that are on this machine."""
    return [folder for folder in store.list_verified_folders()
            if folder not in archive_layout.CODE_FOLDERS and os.path.isdir(folder)]


def clean_folders(folders, store, should_delete):
    """Delete checked folders whose files are exactly as in R2; report the rest and the space freed."""
    freed_bytes, deleted_count, kept = 0, 0, []
    for folder in folders:
        reason = keep_reason(folder, store)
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


def keep_reason(folder, store):
    """Why the folder may not be deleted, or None when a checked copy with the same files is in R2."""
    if not os.path.isdir(folder):
        return "already gone"
    manifest, mark = store.get_manifest(folder), store.get_verified_mark(folder)
    if manifest is None or mark is None or mark["files_digest"] != files_digest(manifest):
        return "not verified"
    entries = scan_folder(folder)
    fill_hashes({folder: entries})
    if files_digest({"files": entries}) != files_digest(manifest):
        return "files differ from the copy in R2"
    if archive_layout.run_id_of(folder) and store.get_json(run_summary.summary_key(archive_layout.run_id_of(folder))) is None:
        return "the run has no summary in R2 (push it again)"
    return None


def folder_size_bytes(folder):
    """Bytes of the regular files in a folder."""
    return sum(os.lstat(os.path.join(directory, name)).st_size
               for directory, _, names in os.walk(folder) for name in names
               if not os.path.islink(os.path.join(directory, name)))


# --- fetch -----------------------------------------------------------------------------------------------

def fetch_folders(folders, store, into_dir):
    """Restore folders from their manifests, downloading each distinct file once."""
    for folder in folders:
        manifest = stored_manifest(folder, store)
        destination = os.path.join(into_dir, folder) if into_dir else folder
        paths_by_hash = {}
        for path, entry in manifest["files"].items():
            if "symlink" in entry:
                restore_symlink(os.path.join(destination, path), portable_target(os.path.join(folder, path), entry["symlink"]))
            else:
                paths_by_hash.setdefault(entry["sha256"], []).append((path, entry))
        run_in_threads(store.get_blob, sorted(paths_by_hash), TRANSFER_WORKERS, "downloads",
                       on_result=lambda sha256, content: write_copies(destination, paths_by_hash[sha256], content))
        print(f"restored {folder} -> {destination} ({len(manifest['files'])} entries)", flush=True)


def portable_target(link_path, target):
    """The link's target, made relative when it is another machine's full path to a file of this repo."""
    repo_path = run_bundle.repo_relative_path(target) if os.path.isabs(target) else None
    if repo_path is None or os.path.exists(target):
        return target
    return os.path.relpath(repo_path, os.path.dirname(link_path))


def restore_symlink(link_path, target):
    """Recreate one symlink (replacing a stale one)."""
    os.makedirs(os.path.dirname(link_path), exist_ok=True)
    if os.path.lexists(link_path):
        os.remove(link_path)
    os.symlink(target, link_path)


def write_copies(destination, path_entries, content):
    """Write one file's content to every path that holds it, with its executable bit."""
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


def print_status(store):
    """Folders pushed, checked and not yet pushed, and the space used."""
    archived = store.list_manifest_folders()
    not_pushed = [folder for folder in archive_layout.list_archive_folders() if folder not in set(archived)]
    print(f"folders in R2: {len(archived)}, {len(unverified_folders(store))} of them not checked; "
          f"{store.stored_bytes(BLOB_PREFIX) / BYTES_PER_GB:.2f} GB stored")
    print(f"on this machine but not in R2: {len(not_pushed)}")
    for folder in not_pushed:
        print(f"  {folder}")


if __name__ == "__main__":
    main()
