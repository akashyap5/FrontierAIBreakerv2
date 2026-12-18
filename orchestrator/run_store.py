"""SQLite store of finished runs, so the dashboard can show a run after its folder under runs/ is gone.

One file holds, per run: run.json, each task's status/summary/bundle meta, attempt summaries, the raw rollout
files (zlib-compressed JSON), the bundle files as the dashboard shows them (truncated), gate reports and board
renders. Large artifacts (full boards, transcripts, checkpoints) are not stored here; they go to object storage.
scripts/index_runs.py fills it; orchestrator/dashboard.py reads it for runs that have no folder.
"""
import json
import os
import sqlite3
import threading
import time
import zlib

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_PATH_ENV = "RUN_STORE_PATH"
DEFAULT_STORE_PATH = os.path.join(PROJECT_ROOT, "data", "runs.db")
COMPRESSION_LEVEL = 6                       # zlib: good ratio on JSON without slowing indexing much
BUSY_TIMEOUT_S = 30                         # wait this long for a writer instead of failing a dashboard read

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, info TEXT, fingerprint TEXT, indexed_at REAL);
CREATE TABLE IF NOT EXISTS tasks (
    run_id TEXT, task_id TEXT, status TEXT, summary TEXT, meta TEXT, board_render TEXT,
    PRIMARY KEY (run_id, task_id));
CREATE TABLE IF NOT EXISTS attempts (
    run_id TEXT, task_id TEXT, file_name TEXT, summary TEXT, rollout BLOB,
    PRIMARY KEY (run_id, task_id, file_name));
CREATE TABLE IF NOT EXISTS bundle_files (
    run_id TEXT, task_id TEXT, path TEXT, text TEXT, PRIMARY KEY (run_id, task_id, path));
CREATE TABLE IF NOT EXISTS gate_reports (
    run_id TEXT, task_id TEXT, file_name TEXT, report TEXT, PRIMARY KEY (run_id, task_id, file_name));
CREATE TABLE IF NOT EXISTS render_files (
    run_id TEXT, task_id TEXT, file_name TEXT, content BLOB, PRIMARY KEY (run_id, task_id, file_name));
"""
TASK_TABLES = ("tasks", "attempts", "bundle_files", "gate_reports", "render_files")


def store_path():
    """Where the store lives: $RUN_STORE_PATH, else data/runs.db under the project."""
    return os.environ.get(STORE_PATH_ENV) or DEFAULT_STORE_PATH


def to_json(value):
    """JSON text for a value, or None for None."""
    return None if value is None else json.dumps(value)


def from_json(text):
    """The value of JSON text, or None for None."""
    return None if text is None else json.loads(text)


def parse_json_bytes(raw):
    """The value of a JSON file's bytes, or {} when they do not parse (as the dashboard's read_json default)."""
    try:
        return json.loads(raw)
    except ValueError:
        return {}


class RunStore:
    """Read and write access to the SQLite run store."""

    def __init__(self, path=None, is_writer=False):
        self.path = path or store_path()
        if is_writer:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.exists = is_writer or os.path.isfile(self.path)
        self.lock = threading.Lock()            # the dashboard reads from several request threads
        self.connection = None
        if self.exists:
            self.connection = sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_S, check_same_thread=False)
            if is_writer:
                self.connection.executescript(SCHEMA)

    def rows(self, query, parameters=()):
        """All rows of a query, or [] when there is no store."""
        if self.connection is None:
            return []
        with self.lock:
            return self.connection.execute(query, parameters).fetchall()

    # ---- reading -------------------------------------------------------------------------------------------
    def run_ids(self):
        """Every stored run id."""
        return [row[0] for row in self.rows("SELECT run_id FROM runs")]

    def run_info(self, run_id):
        """The stored run.json (None if the run is not stored or had no run.json)."""
        found = self.rows("SELECT info FROM runs WHERE run_id = ?", (run_id,))
        return from_json(found[0][0]) if found else None

    def fingerprint(self, run_id):
        """The folder fingerprint recorded when the run was indexed, or None."""
        found = self.rows("SELECT fingerprint FROM runs WHERE run_id = ?", (run_id,))
        return found[0][0] if found else None

    def task_ids(self, run_id):
        """The run's task ids, sorted."""
        return [row[0] for row in self.rows("SELECT task_id FROM tasks WHERE run_id = ? ORDER BY task_id", (run_id,))]

    def task_record(self, run_id, task_id):
        """{"status", "summary", "meta", "board_render"} as stored (each None when the file was missing)."""
        found = self.rows("SELECT status, summary, meta, board_render FROM tasks WHERE run_id = ? AND task_id = ?",
                          (run_id, task_id))
        status, summary, meta, board_render = found[0] if found else (None, None, None, None)
        return {"status": from_json(status), "summary": from_json(summary), "meta": from_json(meta),
                "board_render": from_json(board_render)}

    def attempt_summaries(self, run_id, task_id):
        """The task's attempt summaries, in rollout file-name order (files that are not attempts have none)."""
        return [from_json(row[0]) for row in self.rows(
            "SELECT summary FROM attempts WHERE run_id = ? AND task_id = ? AND summary IS NOT NULL ORDER BY file_name",
            (run_id, task_id))]

    def rollouts(self, run_id, task_id):
        """[(rollout file name, parsed rollout)] in file-name order; an unreadable file parses as {}."""
        return [(file_name, parse_json_bytes(zlib.decompress(blob))) for file_name, blob in self.rows(
            "SELECT file_name, rollout FROM attempts WHERE run_id = ? AND task_id = ? ORDER BY file_name",
            (run_id, task_id))]

    def bundle_files(self, run_id, task_id):
        """{path relative to the bundle: text as the dashboard shows it}."""
        return dict(self.rows("SELECT path, text FROM bundle_files WHERE run_id = ? AND task_id = ? ORDER BY path",
                              (run_id, task_id)))

    def gate_reports(self, run_id, task_id):
        """[(report file name, parsed report)] in file-name order."""
        return [(file_name, from_json(report)) for file_name, report in self.rows(
            "SELECT file_name, report FROM gate_reports WHERE run_id = ? AND task_id = ? ORDER BY file_name",
            (run_id, task_id))]

    def render_file(self, run_id, task_id, file_name):
        """The bytes of one board render, or None."""
        found = self.rows("SELECT content FROM render_files WHERE run_id = ? AND task_id = ? AND file_name = ?",
                          (run_id, task_id, file_name))
        return found[0][0] if found else None

    # ---- writing -------------------------------------------------------------------------------------------
    def replace_run(self, run_id, info, fingerprint, tasks):
        """Store one run, replacing whatever was stored for it, in a single transaction.
        tasks: [{"task_id", "status", "summary", "meta", "board_render",
                 "attempts": [(file name, summary or None, raw bytes)], "bundle_files": {path: text},
                 "gate_reports": [(file name, report)], "render_files": {file name: bytes}}]"""
        with self.connection:
            self.delete_run(run_id)
            self.connection.execute("INSERT INTO runs VALUES (?, ?, ?, ?)",
                                    (run_id, to_json(info), fingerprint, time.time()))
            for task in tasks:
                self.insert_task(run_id, task)

    def delete_run(self, run_id):
        """Remove every row of one run (call inside a transaction)."""
        self.connection.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        for table in TASK_TABLES:
            self.connection.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))

    def insert_task(self, run_id, task):
        """Insert one task's rows (call inside a transaction)."""
        task_id = task["task_id"]
        self.connection.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?)", (
            run_id, task_id, to_json(task["status"]), to_json(task["summary"]), to_json(task["meta"]),
            to_json(task["board_render"])))
        self.connection.executemany("INSERT INTO attempts VALUES (?, ?, ?, ?, ?)", [
            (run_id, task_id, file_name, to_json(summary), zlib.compress(raw, COMPRESSION_LEVEL))
            for file_name, summary, raw in task["attempts"]])
        self.connection.executemany("INSERT INTO bundle_files VALUES (?, ?, ?, ?)", [
            (run_id, task_id, path, text) for path, text in task["bundle_files"].items()])
        self.connection.executemany("INSERT INTO gate_reports VALUES (?, ?, ?, ?)", [
            (run_id, task_id, file_name, to_json(report)) for file_name, report in task["gate_reports"]])
        self.connection.executemany("INSERT INTO render_files VALUES (?, ?, ?, ?)", [
            (run_id, task_id, name, content) for name, content in task["render_files"].items()])
