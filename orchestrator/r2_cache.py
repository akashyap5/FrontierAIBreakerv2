"""This machine's copy of what it has read from R2: file contents and small JSON documents (data/r2_cache).

Nothing here is the only copy, so the folder can be deleted at any time; it fills again from R2. File contents are kept
under their hash and never go stale. Documents (one run summary each, say) are refreshed by comparing R2's listing with
the version tags of the local copies, so an unchanged set costs one request.
"""
import concurrent.futures
import json
import os
import threading

import zstandard

from orchestrator.r2_store import R2Store

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(PROJECT_ROOT, "data", "r2_cache")
BLOBS_FOLDER = "blobs"
VERSIONS_FILE = "_versions.json"            # {document name: R2's version tag of the local copy}
FOLDERS_FILE = "folders.json"               # the names of every folder archived in R2
JSON_SUFFIX = ".json"
DOWNLOAD_THREADS = 24                       # downloads wait on the network, about 0.2 s each


class R2Cache:
    """Reads through to R2 and remembers the answers on disk."""

    def __init__(self, cache_dir=CACHE_DIR, store=None):
        self.cache_dir, self._store = cache_dir, store
        self._store_lock = threading.Lock()

    @property
    def store(self):
        """The bucket, connected on first use; raises RunStoreSyncError when the R2 keys are not set."""
        with self._store_lock:
            if self._store is None:
                self._store = R2Store()
            return self._store

    # ---- file contents -------------------------------------------------------------------------------------
    def blob_path(self, sha256):
        """Where one file's compressed content is kept."""
        return os.path.join(self.cache_dir, BLOBS_FOLDER, sha256[:2], sha256)

    def blob(self, sha256):
        """One file's bytes, from disk or else from R2."""
        path = self.blob_path(sha256)
        try:
            with open(path, "rb") as handle:
                compressed = handle.read()
            os.utime(path)                  # trimming removes what was read longest ago
        except FileNotFoundError:
            compressed = self.store.get_compressed_blob(sha256)
            write_whole(path, compressed)
        return zstandard.ZstdDecompressor().decompress(compressed)

    def download_blobs(self, hashes):
        """Bring the missing ones of these files onto the disk, many at a time; returns how many there were."""
        missing = [sha256 for sha256 in dict.fromkeys(hashes) if not os.path.isfile(self.blob_path(sha256))]
        if missing:
            store = self.store
            run_downloads(lambda sha256: write_whole(self.blob_path(sha256), store.get_compressed_blob(sha256)), missing)
        return len(missing)

    def trim_blobs(self, max_bytes):
        """Delete the contents read longest ago until the rest fit in max_bytes; returns the bytes freed."""
        entries = sorted((os.stat(os.path.join(folder, name)).st_mtime, os.path.join(folder, name))
                         for folder, _, names in os.walk(os.path.join(self.cache_dir, BLOBS_FOLDER)) for name in names)
        excess_bytes = sum(os.path.getsize(path) for _, path in entries) - max_bytes
        freed_bytes = 0
        for _, path in entries:
            if freed_bytes >= excess_bytes:
                break
            freed_bytes += os.path.getsize(path)
            os.remove(path)
        return freed_bytes

    # ---- documents -----------------------------------------------------------------------------------------
    def documents(self, prefix):
        """{name: value} of the local copies of the JSON documents under an R2 prefix."""
        folder = os.path.join(self.cache_dir, prefix)
        names = os.listdir(folder) if os.path.isdir(folder) else []
        return {name[:-len(JSON_SUFFIX)]: read_json(os.path.join(folder, name)) for name in sorted(names)
                if name.endswith(JSON_SUFFIX) and name != VERSIONS_FILE}

    def refresh_documents(self, prefix):
        """Make the local copies match the documents under an R2 prefix; returns whether anything changed."""
        folder = os.path.join(self.cache_dir, prefix)
        versions_path = os.path.join(folder, VERSIONS_FILE)
        known = read_json(versions_path) or {}
        current = {key[len(prefix):-len(JSON_SUFFIX)]: version for key, version in self.store.list_versions(prefix).items()}
        changed = [name for name in current if known.get(name) != current[name]]
        gone = [name for name in known if name not in current]
        run_downloads(lambda name: write_whole(os.path.join(folder, name + JSON_SUFFIX),
                                               self.store.get_bytes(prefix + name + JSON_SUFFIX)), changed)
        for name in gone:
            if os.path.exists(os.path.join(folder, name + JSON_SUFFIX)):
                os.remove(os.path.join(folder, name + JSON_SUFFIX))
        if changed or gone:
            write_whole(versions_path, json.dumps(current).encode())
        return bool(changed or gone)

    # ---- archived folders ----------------------------------------------------------------------------------
    def archived_folders(self):
        """The names of every folder archived in R2, as last listed (listing now if never)."""
        folders = read_json(os.path.join(self.cache_dir, FOLDERS_FILE))
        return folders if folders is not None else self.refresh_archived_folders()

    def refresh_archived_folders(self):
        """List the archived folders again."""
        folders = self.store.list_manifest_folders()
        write_whole(os.path.join(self.cache_dir, FOLDERS_FILE), json.dumps(folders).encode())
        return folders


def run_downloads(download, items):
    """download(item) for every item on a thread pool; the first failure is raised."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_THREADS) as pool:
        for _ in pool.map(download, items):
            pass


def read_json(path):
    """The parsed file, or None when it is missing or unreadable."""
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_whole(path, content):
    """Write bytes to a file in one step, so another thread or process never sees half of it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary_path = f"{path}.{os.getpid()}.{threading.get_ident()}.part"
    with open(temporary_path, "wb") as handle:
        handle.write(content)
    os.replace(temporary_path, path)
