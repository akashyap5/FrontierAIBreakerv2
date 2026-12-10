"""Port the density artwork and the two launch-to-core examples independently of the oracle."""

import math
from pathlib import Path
import re
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import board_gen
import geometry
import build

LEFT, RIGHT = 2.55, 3.05
PLANES = geometry.DEGAS_LAYERS
SUBMISSION = "substrate.kicad_pcb"


def slot_polygons():
    """Alternate the vents between reference planes. Register a double opening to the existing clock."""
    webs = [(0.24 + i * 0.16 - 0.019, 0.24 + i * 0.16 + 0.019) for i in range(23) if i not in (18, 19)]
    webs.append((3.1475, 3.2525))
    webs.sort()
    for index, (lo, hi) in enumerate(zip([0.06] + [b for _, b in webs], [a for a, _ in webs] + [3.94])):
        radius, mid = (hi - lo) / 2, (hi + lo) / 2
        pts = []
        for x, start in [(RIGHT, -90), (LEFT, 90)]:
            for step in range(9):
                angle = math.radians(start + step * 22.5)
                pts.append((x + radius * math.cos(angle), mid + radius * math.sin(angle)))
        yield f"DEGAS_SLOT_{index:02}", PLANES[index % 2], pts


def apply_artwork(text):
    """Transplant the same artwork into an untouched raw or KiCad-saved board."""
    removed = {
        f'DEGAS_{layer.split(".")[0]}_{i:03d}'
        for layer in PLANES
        for i, (x, _) in enumerate(board_gen.degas_hole_centres([]))
        if LEFT <= x <= RIGHT
    }

    def keep_zone(match):
        return "" if any(f'(name "{name}")' in match[0] for name in removed) else match[0]

    # Each top-level zone's closing parenthesis has the same indent as its opening.
    text = re.sub(r"^(?P<indent>[ \t]+)\(zone\b[\s\S]*?^(?P=indent)\)\s*$", keep_zone, text, flags=re.M)
    additions = []
    for name, layer, points in slot_polygons():
        additions.extend(board_gen.keepout_lines(name, layer, points))
    marker = "\n".join(
        board_gen.keepout_lines("VENT_FIELD", "F.Cu", [(LEFT, 0), (RIGHT, 0), (RIGHT, 4), (LEFT, 4)])
    )
    layers = " ".join(f'"{name}"' for name in board_gen.COPPER_LAYERS)
    additions.append(
        marker.replace('(layer "F.Cu")', f"(layers {layers})").replace(
            "copperpour not_allowed", "copperpour allowed"
        )
    )
    return text.rstrip()[:-1] + "\n" + "\n".join(additions) + "\n)\n"


def example(alternate=False, fault=None):
    """Build a fully connected reference or alternate, optionally introducing one control defect."""
    trunk_width, pitch = (0.017, 0.064) if alternate else (0.019, 0.066)
    if fault == "constant_width":
        trunk_width = 0.021
    center = 1.92 if alternate else 2.40
    board = board_gen.starter_board()
    # Only the new escape changes. The starter clock keeps its original fanout geometry.
    with patch.object(geometry, "MICROVIA_MIN_STAGGER", 0.125):
        paths = board_gen.add_pair(
            board,
            **{**board_gen.TARGET, "channel_y": center},
            width=trunk_width,
            spacing=pitch - trunk_width,
            cutout_shape="rect" if alternate else "circle",
        )
    layer = geometry.SIGNAL_ROUTING_LAYER
    board.tracks = [t for t in board.tracks if t[0] not in geometry.TARGET_NETS or t[1] != layer]
    for index, (net, path) in enumerate(zip(geometry.TARGET_NETS, paths)):
        side = 2 * index - 1
        y = center + side * pitch / 2
        web = center + side * 0.08
        if fault == "stay_coupled":
            web = y
        if alternate:
            # Escape between the first lattice column's round holes, then take the northern two webs.
            start_y = 2.40 + side * pitch / 2
            join_x = path[0][0] + 0.05 + abs(start_y - path[0][1])
            miter = (math.sqrt(2) - 1) * side * pitch / 2
            lead = [
                path[0],
                (path[0][0] + 0.05, path[0][1]),
                (join_x, start_y),
                (1.76 + miter, start_y),
                (2.24 + miter, y),
            ]
            entrance = [(2.29, y), (2.44, web)]
            exit_ramp = [(3.15, web), (3.29, y)]
        else:
            lead = path[:3]
            entrance = [(2.24, y), (2.37, web)]
            exit_ramp = [(3.25, web), (3.39, y)]
        # A straight section just outside the patterned plane lets both arms change width symmetrically.
        spine = lead + entrance + [(2.46, web), (3.14, web)] + exit_ramp + path[3:]
        if fault == "pinch":
            narrow_y = center + side * (trunk_width + 0.018) / 2
            spine = spine[: -len(path[3:])] + [(3.47, y), (3.53, narrow_y), (4.08, narrow_y), (4.16, y)] + path[3:]
        if fault == "stay_split":
            spine = lead + [(1.94, web), (2.46, web), (3.14, web), (3.95, web), (4.12, y)] + path[3:]
        points = board_gen.soften(board_gen.dedupe(spine))
        for a, b in zip(points, points[1:]):
            middle = (a[0] + b[0]) / 2
            flat = abs(a[1] - web) < 1e-8 and abs(b[1] - web) < 1e-8
            width = (
                0.025
                if flat and 2.445 < middle < 3.146 and fault not in ("stay_coupled", "constant_width")
                else trunk_width
            )
            if fault == "model_bound" and width == 0.025:
                width = 0.035
            if fault == "wide_arm" and index == 0 and abs(a[1] - path[-1][1]) < 1e-8 and abs(b[1] - a[1]) < 1e-8:
                width = 0.050
            if fault == "layer_hop" and index == 0 and a[0] < 2.68 < 2.84 < b[0] and flat:
                left, right = (2.68, web), (2.84, web)
                board.track(net, layer, width, a, left)
                board.via(net, left, "In1.Cu", layer)
                board.track(net, "In1.Cu", width, left, right)
                board.via(net, right, "In1.Cu", layer)
                board.track(net, layer, width, right, b)
                continue
            board.track(net, layer, width, a, b)
    return board


TARGET_CONDITION = "(A.NetName == 'TX0_P' || A.NetName == 'TX0_N') && A.intersectsArea('VENT_FIELD')"
VENT_RULES = f"""
(rule "TX0 vent field is via-free"
  (condition "{TARGET_CONDITION}")
  (constraint disallow via))
(rule "TX0 vent crossing uses L3"
  (condition "{TARGET_CONDITION} && A.Layer != 'In2.Cu'")
  (constraint disallow track via))
"""


def candidate_text(name):
    starter = (HERE.parent / "bundle/oracle/starter.kicad_pcb").read_text()
    board = example(name == "alternate", None if name in ("reference", "alternate") else name)
    if name == "split_segments":
        board = build.split_routing_tracks(board)
    return apply_artwork(build.raw_edit_of_starter(starter, board, board_gen.starter_board()))
