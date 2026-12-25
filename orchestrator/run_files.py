"""What a run folder (runs/<run id>/) holds and how its files read: names, JSON reading and attempt summaries.

Used on the folder itself by the dashboard, and when a finished run is summarized for R2 (orchestrator/run_summary.py).
"""
import io
import json
import os
import re

TASKS_DIR = "tasks"
RUN_INFO_FILE = "run.json"
TASK_STATUS_FILE = "status.json"
TASK_SUMMARY_FILE = "summary.json"
ROLLOUTS_DIR = "rollouts"
GATES_DIR = "gates"
BUNDLE_DIR = "bundle"
BUNDLE_META_FILE = os.path.join(BUNDLE_DIR, "meta.json")
BOARD_RENDER_DIR = "board_render"           # KiCad renders of a handed-in board (scripts/render_board.py)
BOARD_RENDER_INFO_FILE = "render.json"
BOARD_RENDER_FILE_PATTERN = re.compile(r"^[A-Za-z0-9_]+\.svg$")
ROLLOUT_FILE_GLOB = os.path.join(ROLLOUTS_DIR, "*_[0-9]*.json")  # <ladder step>_<attempt index>.json
JSON_SUFFIX = ".json"
INFRA_ERROR_LABEL = "infra_error"
BUNDLE_FILE_MAX_CHARS = 200_000             # the most of one bundle file that is sent to the browser


def read_json(path, default=None):
    """The parsed JSON file at `path`, or `default` when it is missing or unreadable."""
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def strip_json_suffix(file_name):
    """'pilot_0.json' -> 'pilot_0'."""
    return file_name[:-len(JSON_SUFFIX)]


def summarize_attempt(rollout_path):
    """{"model", "harness", "passed", "void", "done", "turns", "cost_usd", "stop", "name"} for one rollout file.
    harness is set only on attempts made in a model's own agent CLI (imported outside runs)."""
    rollout = read_json(rollout_path, {}) or {}
    is_finished = rollout.get("stop_reason") is not None and not rollout.get("live")   # live: still being graded
    return {"model": rollout.get("model"), "harness": rollout.get("harness"), "passed": bool(rollout.get("passed")),
            "void": bool(rollout.get("error")) or rollout.get("label") == INFRA_ERROR_LABEL, "done": bool(is_finished),
            "turns": rollout.get("turns"), "cost_usd": rollout.get("cost_usd"), "stop": rollout.get("stop_reason"),
            "name": strip_json_suffix(os.path.basename(rollout_path))}


def shown_text(binary_file):
    """The start of a bundle file as the text the dashboard shows."""
    return io.TextIOWrapper(binary_file, encoding="utf-8", errors="replace").read(BUNDLE_FILE_MAX_CHARS)
