"""Render the board an outside attempt handed in, for review in the dashboard.

  python scripts/render_board.py OUT_DIR DEST_DIR [GRADE_JSON] [--gold GOLD_BOARD]
  python scripts/render_board.py --add-input OUT_DIR DEST_DIR

OUT_DIR is an outside run's out/ folder. The render runs only for a valid hand-in: a graded attempt whose grade is
not void, with the deliverable board present. It plots each copper layer the solver added tracks to with KiCad
(scripts/board_render_in_container.py, run in the worker image) and writes the SVGs and render.json to DEST_DIR.
The failing checks of the grade (out/grade.json, or GRADE_JSON for a hand-grade) are marked in cyan on each layer.
A render is redone only when the board or the grade changes (render.json records both SHA-256s).
With --gold, the task's original routing is drawn too, in the same frame and on the same layers as the hand-in
(files gold_<layer>.svg, render.json "gold"), so the dashboard can show the two side by side.
--add-input adds the starter board the solver was given to a render that already has the original routing (files
input_<layer>.svg, render.json "input"), so the dashboard shows input, submitted and gold side by side.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RENDER_IMAGE = os.environ.get("EE_RENDER_IMAGE", "ee-worker:build")   # any image with pcbnew + kicad-cli; `make image` builds this one
IN_CONTAINER_SCRIPT = "board_render_in_container.py"
DELIVERABLE_DIR, GRADE_FILE, BUNDLE_DIR_FILE = "deliverable", "grade.json", "bundle_dir.txt"
STARTER_DIR = os.path.join("workspace", "starter")
REFERENCE_DIR = "reference_solution"   # the bundle's copy of the original routing (gold)
BOARD_SUFFIX = ".kicad_pcb"
RENDER_INFO_FILE = "render.json"
GRADER_INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"      # as in scripts/outside_run_to_dashboard.py
RENDER_TIMEOUT_S = 300
GOLD_FLAG = "--gold"
GOLD_INFO_KEY = "gold"
GOLD_SETTINGS = {"RENDER_PREFIX": "gold_", "RENDER_LABEL": "original routing, target copper yellow"}
ADD_INPUT_FLAG = "--add-input"
INPUT_INFO_KEY = "input"
INPUT_SETTINGS = {"RENDER_PREFIX": "input_", "RENDER_LABEL": "starter board, pads to connect yellow"}
MEASURE_SETTINGS = {"RENDER_MEASURE_ONLY": "1"}
OUTER_LAYER_ORDER = {"F.Cu": 0, "B.Cu": 1000}       # inner layers In<n>.Cu sort by n between these
HASH_CHUNK_BYTES = 1 << 20


def render_attempt(out_dir, dest_dir, grade_path=None):
    """Render the hand-in into dest_dir if it is valid and changed; returns a short note on what happened."""
    grade_path = grade_path or os.path.join(out_dir, GRADE_FILE)
    board_path, reason = valid_board(out_dir, grade_path)
    if board_path is None:
        return "not rendered: " + reason
    starter_path = starter_board(out_dir, os.path.basename(board_path))
    if starter_path is None:
        return "not rendered: no starter board found (out/bundle_dir.txt missing or wrong)"
    hashes = {"board_sha256": file_sha256(board_path), "grade_sha256": file_sha256(grade_path)}
    previous = read_json(os.path.join(dest_dir, RENDER_INFO_FILE)) or {}
    if all(previous.get(key) == value for key, value in hashes.items()):
        return "render up to date"
    run_renderer(board_path, starter_path, grade_path, dest_dir)
    record_hashes(dest_dir, hashes)
    return "rendered"


def render_attempt_with_gold(out_dir, dest_dir, gold_path, grade_path=None):
    """The hand-in and the original routing (gold), each layer drawn in one shared frame; returns a short note."""
    grade_path = grade_path or os.path.join(out_dir, GRADE_FILE)
    board_path, reason = valid_board(out_dir, grade_path)
    if board_path is None:
        return "not rendered: " + reason
    starter_path = starter_board(out_dir, os.path.basename(board_path))
    if starter_path is None:
        return "not rendered: no starter board found (out/bundle_dir.txt missing or wrong)"
    hashes = {"board_sha256": file_sha256(board_path), "grade_sha256": file_sha256(grade_path),
              "gold_sha256": file_sha256(gold_path)}
    previous = read_json(os.path.join(dest_dir, RENDER_INFO_FILE)) or {}
    if all(previous.get(key) == value for key, value in hashes.items()) and previous.get(GOLD_INFO_KEY):
        return "render up to date"
    frame = shared_frame(measure(board_path, starter_path), measure(gold_path, starter_path))
    run_renderer(board_path, starter_path, grade_path, dest_dir, frame)
    attach_gold_render(gold_path, starter_path, dest_dir, frame)
    record_hashes(dest_dir, hashes)
    return "rendered with gold"


def measure(board_path, starter_path):
    """The view box and layers of a board's added copper, without plotting."""
    with tempfile.TemporaryDirectory() as scratch:
        run_renderer(board_path, starter_path, None, scratch, MEASURE_SETTINGS)
        return read_json(os.path.join(scratch, RENDER_INFO_FILE))


def shared_frame(first, second):
    """Renderer settings for one view box around both boards' copper and every layer either one uses."""
    boxes = [info["natural_box_mm"] for info in (first, second) if info.get("natural_box_mm")]
    box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
    layers = sorted(set(first["natural_layers"]) | set(second["natural_layers"]), key=layer_order)
    return {"RENDER_BOX": ",".join(f"{value:.3f}" for value in box), "RENDER_LAYERS": ",".join(layers)}


def layer_order(layer):
    """Stack position of a copper layer name: F.Cu first, In1.Cu, In2.Cu, ..., B.Cu last."""
    if layer in OUTER_LAYER_ORDER:
        return OUTER_LAYER_ORDER[layer]
    return int("".join(character for character in layer if character.isdigit()) or 0)


def attach_gold_render(gold_path, starter_path, dest_dir, frame):
    """Draw the gold board in the frame beside the hand-in."""
    attach_board_render(gold_path, starter_path, dest_dir, dict(frame, **GOLD_SETTINGS), GOLD_INFO_KEY)


def add_input_render(out_dir, dest_dir):
    """Draw the starter board beside an existing hand-in and gold render; returns a short note on what happened."""
    info = read_json(os.path.join(dest_dir, RENDER_INFO_FILE)) or {}
    if not info.get("images") or GOLD_INFO_KEY not in info:
        return "input not rendered: the hand-in and gold are not rendered yet"
    board_path, reason = valid_board(out_dir, os.path.join(out_dir, GRADE_FILE))
    starter_path = starter_board(out_dir, os.path.basename(board_path)) if board_path else None
    if starter_path is None:
        return "input not rendered: " + (reason or "no starter board found (out/bundle_dir.txt missing or wrong)")
    settings = dict(frame_of_render(info), **INPUT_SETTINGS, RENDER_PAD_NETS=",".join(routed_nets(info[GOLD_INFO_KEY])))
    attach_board_render(starter_path, starter_path, dest_dir, settings, INPUT_INFO_KEY)
    return "input rendered"


def frame_of_render(info):
    """Renderer settings for the view box and layers an existing render used."""
    box = info["images"][0]["box_mm"]
    return {"RENDER_BOX": ",".join(f"{value:.3f}" for value in box),
            "RENDER_LAYERS": ",".join(image["layer"] for image in info["images"])}


def routed_nets(render):
    """Nets a render shows tracks on. Leaves out ground, which only gains vias."""
    return sorted({net for image in render["images"] for net in image["nets"]})


def attach_board_render(board_path, starter_path, dest_dir, settings, info_key):
    """Draw another board, move its SVGs next to the hand-in's and record it in render.json under info_key."""
    with tempfile.TemporaryDirectory() as scratch:
        run_renderer(board_path, starter_path, None, scratch, settings)
        board_info = read_json(os.path.join(scratch, RENDER_INFO_FILE))
        for image in board_info["images"]:
            shutil.move(os.path.join(scratch, image["file"]), os.path.join(dest_dir, image["file"]))
    info_path = os.path.join(dest_dir, RENDER_INFO_FILE)
    info = read_json(info_path) or {}
    info[info_key] = {key: board_info[key] for key in ("images", "nets", "added_tracks", "added_vias")}
    with open(info_path, "w") as handle:
        json.dump(info, handle, indent=1, sort_keys=True)


def valid_board(out_dir, grade_path):
    """(path of the handed-in board, None), or (None, why it is not a valid hand-in)."""
    grade_file = read_json(grade_path) or {}
    grade = grade_file.get("attempt") or (grade_file if "checks" in grade_file else None)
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


def reference_board(out_dir, board_name):
    """The task's original routing (gold), from the bundle path the bridge recorded; None when the bundle has none."""
    bundle_dir = (read_text(os.path.join(out_dir, BUNDLE_DIR_FILE)) or "").strip()
    path = os.path.join(bundle_dir, REFERENCE_DIR, board_name)
    return path if bundle_dir and os.path.exists(path) else None


def run_renderer(board_path, starter_path, grade_path, dest_dir, settings=None):
    """Run the in-container renderer with the two boards (and the grade, if any) mounted read-only; settings are
    the renderer's optional environment settings (view box, layers, file prefix, caption, measure only)."""
    os.makedirs(dest_dir, exist_ok=True)
    board_path, starter_path = os.path.abspath(board_path), os.path.abspath(starter_path)
    grade_mount = ["-v", f"{os.path.abspath(grade_path)}:/grade/{GRADE_FILE}:ro"] if grade_path else []
    grade_argument = [f"/grade/{GRADE_FILE}"] if grade_path else []
    environment = [flag for key, value in (settings or {}).items() for flag in ("-e", f"{key}={value}")]
    command = ["docker", "run", "--rm", *environment,
               "-v", f"{os.path.dirname(board_path)}:/submitted:ro", "-v", f"{os.path.dirname(starter_path)}:/starter:ro",
               *grade_mount,
               "-v", f"{os.path.join(PROJECT_ROOT, 'scripts')}:/scripts:ro", "-v", f"{os.path.abspath(dest_dir)}:/out",
               "--entrypoint", "python3", RENDER_IMAGE, f"/scripts/{IN_CONTAINER_SCRIPT}",
               f"/submitted/{os.path.basename(board_path)}", f"/starter/{os.path.basename(starter_path)}", "/out",
               *grade_argument]
    subprocess.run(command, check=True, capture_output=True, timeout=RENDER_TIMEOUT_S)


def record_hashes(dest_dir, hashes):
    """Add the board's and the grade's hashes to render.json, so an unchanged pair is not rendered again."""
    path = os.path.join(dest_dir, RENDER_INFO_FILE)
    info = read_json(path) or {}
    info.update(hashes)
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


def main(arguments):
    """CLI: OUT_DIR DEST_DIR [GRADE_JSON] [--gold GOLD_BOARD], or --add-input OUT_DIR DEST_DIR."""
    if ADD_INPUT_FLAG in arguments:
        out_dir, dest_dir = [argument for argument in arguments if argument != ADD_INPUT_FLAG]
        return add_input_render(out_dir, dest_dir)
    gold_path = None
    if GOLD_FLAG in arguments:
        index = arguments.index(GOLD_FLAG)
        gold_path = arguments[index + 1]
        arguments = arguments[:index] + arguments[index + 2:]
    out_dir, dest_dir = arguments[0], arguments[1]
    grade_path = arguments[2] if len(arguments) > 2 else None
    if gold_path:
        return render_attempt_with_gold(out_dir, dest_dir, gold_path, grade_path)
    return render_attempt(out_dir, dest_dir, grade_path)


if __name__ == "__main__":
    print(main(sys.argv[1:]))
