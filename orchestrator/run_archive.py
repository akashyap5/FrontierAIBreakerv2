"""Finished runs kept in R2, as the dashboard and the history scripts read them.

The run summaries (orchestrator/run_summary.py) are copied to this machine, so listing every run needs no network. A
run's transcripts, reports, bundle files and board images are downloaded when first asked for and then kept in the
local cache; keep_recent_ready does that ahead of time for the newest runs, so those open at once.
"""
import io
import json

from orchestrator import run_files
from orchestrator.r2_cache import R2Cache
from orchestrator.run_summary import SUMMARY_PREFIX

TASK_FIELDS = ("status", "summary", "meta", "board_render")
PROMPT_PATH = run_files.BUNDLE_DIR + "/task_prompt.md"


class RunArchive:
    """The archived runs, by run id."""

    def __init__(self, cache=None):
        self.cache = cache or R2Cache()
        self.runs = {}
        self.load()

    def load(self):
        """Read the local copies of the run summaries."""
        self.runs = {run_id: indexed_run(summary) for run_id, summary in self.cache.documents(SUMMARY_PREFIX).items() if summary}

    def refresh(self):
        """Bring in summaries that were added or changed in R2; returns whether there were any."""
        is_changed = self.cache.refresh_documents(SUMMARY_PREFIX)
        if is_changed:
            self.load()
            self.cache.refresh_archived_folders()
        return is_changed

    def keep_recent_ready(self, run_count):
        """Download what the newest runs' detail views open; returns how many files were new."""
        newest_ids = sorted(self.runs, reverse=True)[:run_count]
        return self.cache.download_blobs(entry["sha256"] for run_id in newest_ids for task in self.runs[run_id]["tasks"].values()
                                         for entry in task["files"].values())

    # ---- what the run list needs (no network) --------------------------------------------------------------
    def run_ids(self):
        """Every archived run id."""
        return list(self.runs)

    def run_info(self, run_id):
        """The run's run.json (None if it is not archived or had none), with the task bundle folder an outside run was
        given as "bundle_dir" when that is known."""
        info = json.loads(self.runs[run_id]["info"]) if run_id in self.runs else None
        return info | {"bundle_dir": self.runs[run_id]["bundle_dir"]} if info and self.runs[run_id]["bundle_dir"] else info

    def task_ids(self, run_id):
        """The run's task ids, sorted."""
        return sorted(self.runs[run_id]["tasks"]) if run_id in self.runs else []

    def task_record(self, run_id, task_id):
        """{"status", "summary", "meta", "board_render"} (each None when the file was missing)."""
        return {field: json.loads(self.task(run_id, task_id)[field]) for field in TASK_FIELDS}

    def attempt_summaries(self, run_id, task_id):
        """The task's attempt summaries, in rollout file-name order."""
        return [json.loads(summary) for summary in self.task(run_id, task_id)["attempts"]]

    def detail_sizes(self, run_id):
        """{(task id, path in the task folder): size in bytes} of the files the detail view opens."""
        return {(task_id, path): entry["size_bytes"] for task_id, task in self.runs[run_id]["tasks"].items()
                for path, entry in task["files"].items()} if run_id in self.runs else {}

    # ---- what the detail view opens (downloaded on first use) ----------------------------------------------
    def rollouts(self, run_id, task_id):
        """[(rollout file name, parsed rollout)] in file-name order; an unreadable file parses as {}."""
        return [(name, parse_json_bytes(content)) for name, content in self.folder_contents(run_id, task_id, run_files.ROLLOUTS_DIR)]

    def bundle_files(self, run_id, task_id):
        """{path relative to the bundle: text as the dashboard shows it}."""
        return {path: run_files.shown_text(io.BytesIO(content))
                for path, content in self.folder_contents(run_id, task_id, run_files.BUNDLE_DIR)}

    def bundle_file(self, run_id, task_id, path):
        """The text of one bundle file as the dashboard shows it, or None."""
        entry = self.task(run_id, task_id)["files"].get(f"{run_files.BUNDLE_DIR}/{path}")
        return run_files.shown_text(io.BytesIO(self.cache.blob(entry["sha256"]))) if entry else None

    def gate_reports(self, run_id, task_id):
        """[(report file name, parsed report)] in file-name order."""
        return [(name, parse_json_bytes(content)) for name, content in self.folder_contents(run_id, task_id, run_files.GATES_DIR)]

    def render_file(self, run_id, task_id, file_name):
        """The bytes of one board image, or None."""
        entry = self.task(run_id, task_id)["files"].get(f"{run_files.BOARD_RENDER_DIR}/{file_name}")
        return self.cache.blob(entry["sha256"]) if entry else None

    def folder_contents(self, run_id, task_id, folder):
        """[(path in the folder, bytes)] of one of the task's folders, by path."""
        prefix = folder + "/"
        hashes = {path[len(prefix):]: entry["sha256"] for path, entry in self.task(run_id, task_id)["files"].items()
                  if path.startswith(prefix)}
        self.cache.download_blobs(hashes.values())
        return [(path, self.cache.blob(hashes[path])) for path in sorted(hashes)]

    def download_rollouts(self, run_ids):
        """Bring these runs' transcripts and prompts onto this machine in one go (the history scripts read them all)."""
        self.cache.download_blobs(entry["sha256"] for run_id in run_ids if run_id in self.runs
                                  for task in self.runs[run_id]["tasks"].values() for path, entry in task["files"].items()
                                  if path.startswith(run_files.ROLLOUTS_DIR + "/") or path == PROMPT_PATH)

    def task(self, run_id, task_id):
        """One task as indexed_task leaves it; an unknown one reads as empty."""
        return (self.runs.get(run_id) or {"tasks": {}})["tasks"].get(task_id) or indexed_task({})


def indexed_run(summary):
    """A summary with its tasks by id. The parts callers may change are kept as JSON text, so each gets its own copy."""
    return {"info": json.dumps(summary["info"]), "bundle_dir": summary.get("bundle_dir"),
            "tasks": {task["task_id"]: indexed_task(task) for task in summary["tasks"]}}


def indexed_task(task):
    """One task of a summary, ready to be read."""
    return {**{field: json.dumps(task.get(field)) for field in TASK_FIELDS}, "files": task.get("files", {}),
            "attempts": [json.dumps(attempt["summary"]) for attempt in task.get("attempts", []) if attempt["summary"] is not None]}


def parse_json_bytes(content):
    """The value of a JSON file's bytes, or {} when they do not parse."""
    try:
        return json.loads(content)
    except ValueError:
        return {}
