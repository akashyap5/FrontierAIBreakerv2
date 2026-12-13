"""Render the board an outside attempt handed in, for review in the dashboard.

  python scripts/render_board.py OUT_DIR DEST_DIR

OUT_DIR is an outside run's out/ folder. The render runs only for a valid hand-in: a graded attempt whose grade is
not void, with the deliverable board present. It plots each copper layer the solver added tracks to with KiCad
(scripts/board_render_in_container.py, run in the worker image) and writes the SVGs and render.json to DEST_DIR.
A render is redone only when the board changes (render.json records the board's SHA-256).
"""
import hashlib
import json
import os
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RENDER_IMAGE = os.environ.get("EE_RENDER_IMAGE", "ee-worker:local-adb46")   # any image with pcbnew + kicad-cli
IN_CONTAINER_SCRIPT = "board_render_in_container.py"
DELIVERABLE_DIR, GRADE_FILE, BUNDLE_DIR_FILE = "deliverable", "grade.json", "bundle_dir.txt"
STARTER_DIR = os.path.join("workspace", "starter")
BOARD_SUFFIX = ".kicad_pcb"
RENDER_INFO_FILE = "render.json"
GRADER_INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"      # as in scripts/outside_run_to_dashboard.py
RENDER_TIMEOUT_S = 300
HASH_CHUNK_BYTES = 1 << 20


def render_attempt(out_dir, dest_dir):
    """Render the hand-in into dest_dir if it is valid and changed; returns a short note on what happened."""
    board_path, reason = valid_board(out_dir)
    if board_path is None:
        return "not rendered: " + reason
    starter_path = starter_board(out_dir, os.path.basename(board_path))
    if starter_path is None:
        return "not rendered: no starter board found (out/bundle_dir.txt missing or wrong)"
    board_hash = file_sha256(board_path)
    if (read_json(os.path.join(dest_dir, RENDER_INFO_FILE)) or {}).get("board_sha256") == board_hash:
        return "render up to date"
    run_renderer(board_path, starter_path, dest_dir)
    record_hash(dest_dir, board_hash)
    return "rendered"


def valid_board(out_dir):
    """(path of the handed-in board, None), or (None, why it is not a valid hand-in)."""
    grade = (read_json(os.path.join(out_dir, GRADE_FILE)) or {}).get("attempt")
    if not grade:
        return None, "not graded"
    if any(GRADER_INFRASTRUCTURE_MARK in str(error) for error in grade.get("errors", [])):
        return None, "void grade"
    deliverable = os.path.join(out_dir, DELIVERABLE_DIR)
    boards = sorted(name for name in os.listdir(deliverable) if name.endswith(BOARD_SUFFIX)) \
        if os.path.isdir(deliverable) else []
    if len(boards) != 1:
        return None, f"expected one board in {DELIVERABLE_DIR}/, found {len(boards)}"
    return os.path.join(deliverable, boards[0]), None


def starter_board(out_dir, board_name):
    """The task's starter board, from the bundle path the bridge recorded."""
    bundle_dir = (read_text(os.path.join(out_dir, BUNDLE_DIR_FILE)) or "").strip()
    path = os.path.join(bundle_dir, STARTER_DIR, board_name)
    return path if bundle_dir and os.path.exists(path) else None


def run_renderer(board_path, starter_path, dest_dir):
    """Run the in-container renderer with the two boards mounted read-only."""
    os.makedirs(dest_dir, exist_ok=True)
    command = ["docker", "run", "--rm",
               "-v", f"{os.path.dirname(board_path)}:/submitted:ro", "-v", f"{os.path.dirname(starter_path)}:/starter:ro",
               "-v", f"{os.path.join(PROJECT_ROOT, 'scripts')}:/scripts:ro", "-v", f"{os.path.abspath(dest_dir)}:/out",
               "--entrypoint", "python3", RENDER_IMAGE, f"/scripts/{IN_CONTAINER_SCRIPT}",
               f"/submitted/{os.path.basename(board_path)}", f"/starter/{os.path.basename(starter_path)}", "/out"]
    subprocess.run(command, check=True, capture_output=True, timeout=RENDER_TIMEOUT_S)


def record_hash(dest_dir, board_hash):
    """Add the board's hash to render.json, so an unchanged board is not rendered again."""
    path = os.path.join(dest_dir, RENDER_INFO_FILE)
    info = read_json(path) or {}
    info["board_sha256"] = board_hash
    with open(path, "w") as handle:
        json.dump(info, handle, indent=1, sort_keys=True)


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path):
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def read_text(path):
    try:
        with open(path) as handle:
            return handle.read()
    except OSError:
        return None


if __name__ == "__main__":
    print(render_attempt(sys.argv[1], sys.argv[2]))
