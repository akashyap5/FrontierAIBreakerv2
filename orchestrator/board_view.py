"""The board viewer's data for one handed-in board: its problems and the copper to draw, for the hand-in and the original.

Building it reads three boards and measures every failing check again, so the result is kept in data/board_views.
"""
import json
import os
import shutil
import threading

from orchestrator import board_files
from orchestrator.board_checks import GradeChecks
from orchestrator.board_copper import ALL_COPPER, BoardCopper, layer_rank
from orchestrator.board_problems import ProblemFinder, box_around, rounded

VIEW_FORMAT = 5                     # raise when the view's contents change, so kept views are built again
VIEW_FILE = "view.json"
BOARD_MARGIN_MM = 1.0
ROUTE_MARGIN_MM = 3.0
GROUND_NET = "GND"

_build_locks = {}                   # run id -> lock, so two requests do not build one view twice
_locks_guard = threading.Lock()


def load_view(run_id, run_info):
    """The board's view, built on first use; raises RunBundleError when its files cannot be found."""
    with _locks_guard:
        lock = _build_locks.setdefault(run_id, threading.Lock())
    with lock:
        drop_outdated_view(run_id)
        kept = read_kept_view(run_id)
        if kept:
            return kept
        files = board_files.open_files(run_id, run_info)
        try:
            view = build_view(files)
        finally:
            files.drop_fetched_boards()
        os.makedirs(board_files.view_dir(run_id), exist_ok=True)
        with open(os.path.join(board_files.view_dir(run_id), VIEW_FILE), "w") as handle:
            json.dump(view, handle, separators=(",", ":"))
        return view


def drop_outdated_view(run_id):
    """Forget the view and explanations of a board that was graded again after they were made."""
    path = os.path.join(board_files.view_dir(run_id), VIEW_FILE)
    if os.path.isfile(path) and os.path.getmtime(path) < board_files.regraded_at(run_id):
        shutil.rmtree(board_files.view_dir(run_id))


def read_kept_view(run_id):
    """The view built earlier, or None when there is none in the current format."""
    try:
        with open(os.path.join(board_files.view_dir(run_id), VIEW_FILE)) as handle:
            view = json.load(handle)
    except (OSError, ValueError):
        return None
    return view if view.get("format") == VIEW_FORMAT else None


def build_view(files):
    """Measure the boards and collect everything the page draws."""
    submitted = BoardCopper(files.submitted)
    original = BoardCopper(files.original) if files.original else None
    routed = routed_nets(submitted, BoardCopper(files.starter) if files.starter else original)
    checks = GradeChecks(read_checks(files.grade), routed, submitted.all_nets)
    problems = ProblemFinder(checks, submitted, original, read_grader(files.grader)).find()
    nets = sorted(set(routed) | {net for problem in problems for net in problem["nets"] if problem["kind"] == "connection"})
    layers = {problem["layer"] for problem in problems} - {None}
    return {"format": VIEW_FORMAT, "failed_count": len(checks.failed), "problems": problems,
            "layers": sorted(layers, key=layer_rank), "all_layers": submitted.layers, "fill_nets": submitted.fill_nets(),
            "board_box": whole_board_box(submitted), "route_box": route_box(submitted, original, nets),
            "outline": path_text(submitted.outline), "routes": {net: route_facts(net, submitted, original) for net in nets},
            "boards": {"submitted": drawing(submitted, nets, submitted.layers), "original": drawing(original, nets, original.layers) if original else None}}


def read_checks(grade_path):
    """The checks of a grade file (outside runs keep them under "attempt")."""
    with open(grade_path) as handle:
        grade = json.load(handle)
    return (grade.get("attempt") or grade).get("checks") or []


def read_grader(paths):
    """The grader's source files as one text."""
    texts = []
    for path in paths:
        with open(path, errors="replace") as handle:
            texts.append(handle.read())
    return "\n".join(texts)


def routed_nets(submitted, starter):
    """The nets the solver added tracks to (every signal net when there is no starter to compare with)."""
    def identity(track):
        return (track["net"], track["layer"], tuple(track["points"]))
    given = {identity(track) for track in starter.tracks} if starter else set()
    return sorted({track["net"] for track in submitted.tracks if identity(track) not in given} - {"", GROUND_NET})


def route_facts(net, submitted, original):
    """How a net is routed on both boards: {board: {length_mm_by_layer, vias}}."""
    facts = {}
    for name, board in (("submitted", submitted), ("original", original)):
        if board:
            facts[name] = {"length_mm_by_layer": board.length_by_layer(net), "vias": sum(via["net"] == net for via in board.vias)}
    return facts


# ---- drawing -----------------------------------------------------------------------------------------------
def drawing(board, nets, layers):
    """One board's copper: per layer the target nets' tracks and everything else as thick lines; and the vias."""
    return {"layers": {layer: layer_drawing(board, set(nets), layer) for layer in layers},
            "vias": [{"net": via["net"], "centre": rounded([via["centre"]])[0], "diameter_mm": via["diameter_mm"]} for via in board.vias if via["net"] in nets]}


def layer_drawing(board, nets, layer):
    """{nets: [{net, width_mm, points}], lines: {width: path}, pads: path} of one layer."""
    points_by_width = {}
    for track in board.tracks_on(layer):
        if track["net"] not in nets:
            points_by_width.setdefault(track["width_mm"], []).append(track["points"])
    for via in board.vias:
        points_by_width.setdefault(via["diameter_mm"], []).append([via["centre"], via["centre"]])
    rectangles = []
    for pad in board.pad_shapes:
        if layer in pad["layers"] or ALL_COPPER in pad["layers"]:
            if pad["is_round"]:
                points_by_width.setdefault(pad["width_mm"], []).append(pad["corners"])
            else:
                rectangles.append(pad["corners"])
    return {"nets": [{"net": track["net"], "width_mm": track["width_mm"], "points": rounded(track["points"])} for track in board.tracks_on(layer, nets)],
            "lines": {f"{width:g}": path_text(lines) for width, lines in points_by_width.items()}, "pads": path_text(rectangles, "Z")}


def path_text(lines, ending=""):
    """Lists of points as one SVG path."""
    return "".join("M" + "L".join(f"{x:.3f} {y:.3f}" for x, y in line) + ending for line in lines)


def whole_board_box(board):
    """The box around the board's edge (around its tracks when the file draws no edge)."""
    edge = [place for line in board.outline for place in line]
    return box_around(edge or [place for track in board.tracks for place in track["points"]], BOARD_MARGIN_MM)


def route_box(submitted, original, nets):
    """The box around the target nets on both boards."""
    boards = [board for board in (submitted, original) if board]
    places = [place for board in boards for track in board.tracks if track["net"] in nets for place in track["points"]]
    return box_around(places, ROUTE_MARGIN_MM) or whole_board_box(submitted)
