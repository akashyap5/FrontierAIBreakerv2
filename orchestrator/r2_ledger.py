"""The local ledger of what was pushed to R2 and checked there (data/r2_sync.db, not in git).

It remembers, per archived folder, each file's size, modification time and hash as pushed, and whether every blob
the folder needs was downloaded back and matched its hash. Cleaning a folder relies on both.
"""
import os
import sqlite3
import time

LEDGER_PATH = os.path.join("data", "r2_sync.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS files (folder TEXT, path TEXT, size_bytes INTEGER, mtime_ns INTEGER, sha256 TEXT,
                                  symlink TEXT, is_executable INTEGER, PRIMARY KEY (folder, path));
CREATE TABLE IF NOT EXISTS folders (folder TEXT PRIMARY KEY, pushed_at REAL, verified_at REAL);
CREATE TABLE IF NOT EXISTS blobs (sha256 TEXT PRIMARY KEY, raw_bytes INTEGER, stored_bytes INTEGER,
                                  is_verified INTEGER DEFAULT 0);
"""


class R2Ledger:
    """Reads and writes the ledger; use from one thread only."""

    def __init__(self, path=LEDGER_PATH):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.executescript(SCHEMA)

    def known_hash(self, folder, path, size_bytes, mtime_ns):
        """The hash recorded for a file when its size and modification time are unchanged, else None."""
        found = self.connection.execute(
            "SELECT sha256 FROM files WHERE folder = ? AND path = ? AND size_bytes = ? AND mtime_ns = ?",
            (folder, path, size_bytes, mtime_ns)).fetchone()
        return found[0] if found else None

    def record_blob(self, sha256, raw_bytes, stored_bytes):
        """Note one blob as uploaded (not yet checked)."""
        self.connection.execute("INSERT OR REPLACE INTO blobs (sha256, raw_bytes, stored_bytes, is_verified) "
                                "VALUES (?, ?, ?, 0)", (sha256, raw_bytes, stored_bytes))
        self.connection.commit()

    def mark_blob_verified(self, sha256):
        """Note one blob as downloaded back with a matching hash."""
        self.connection.execute("INSERT OR IGNORE INTO blobs (sha256) VALUES (?)", (sha256,))
        self.connection.execute("UPDATE blobs SET is_verified = 1 WHERE sha256 = ?", (sha256,))
        self.connection.commit()

    def verified_blob_hashes(self):
        """Hashes of every blob already checked."""
        return {row[0] for row in self.connection.execute("SELECT sha256 FROM blobs WHERE is_verified = 1")}

    def record_folder(self, folder, entries):
        """Replace one folder's file list as pushed; its earlier check no longer counts."""
        with self.connection:
            self.connection.execute("DELETE FROM files WHERE folder = ?", (folder,))
            self.connection.executemany("INSERT INTO files VALUES (?, ?, ?, ?, ?, ?, ?)", [
                (folder, path, entry.get("size_bytes"), entry.get("mtime_ns"), entry.get("sha256"),
                 entry.get("symlink"), int(bool(entry.get("is_executable")))) for path, entry in entries.items()])
            self.connection.execute("INSERT OR REPLACE INTO folders VALUES (?, ?, NULL)", (folder, time.time()))

    def folder_entries(self, folder):
        """{path: {"size_bytes", "mtime_ns", "sha256", "symlink", "is_executable"}} as pushed."""
        rows = self.connection.execute("SELECT path, size_bytes, mtime_ns, sha256, symlink, is_executable "
                                       "FROM files WHERE folder = ?", (folder,))
        return {path: {"size_bytes": size_bytes, "mtime_ns": mtime_ns, "sha256": sha256, "symlink": symlink,
                       "is_executable": bool(is_executable)}
                for path, size_bytes, mtime_ns, sha256, symlink, is_executable in rows}

    def mark_folder_verified(self, folder):
        """Note that every blob of the folder was checked."""
        self.connection.execute("UPDATE folders SET verified_at = ? WHERE folder = ?", (time.time(), folder))
        self.connection.commit()

    def pushed_folders(self, is_verified_only=False):
        """Folders pushed so far (only the checked ones when asked), sorted."""
        condition = " WHERE verified_at IS NOT NULL" if is_verified_only else ""
        return [row[0] for row in self.connection.execute(f"SELECT folder FROM folders{condition} ORDER BY folder")]

    def blob_totals(self):
        """(distinct blobs, their raw bytes, their stored bytes) over every uploaded blob."""
        return self.connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(raw_bytes), 0), COALESCE(SUM(stored_bytes), 0) FROM blobs "
            "WHERE stored_bytes IS NOT NULL").fetchone()
