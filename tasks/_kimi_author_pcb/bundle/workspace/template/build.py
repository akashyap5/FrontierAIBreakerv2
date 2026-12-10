"""Build the pkg_substrate_route bundle and its calibration controls.

  .venv/bin/python tasks/pkg_substrate_route_v3/build.py

1. Generate the starter, golden and control boards as KiCad text (board_gen.py).
2. In a fresh worker pod: load each board with the locked project rules, refill zones and save with KiCad 9, so the
   shipped files are exactly what KiCad writes.
3. Write bundle/ (workspace, oracle, reference solution, prompt, meta) and controls/<name>/substrate.kicad_pcb.
Grade the controls afterwards with scripts/grade_controls.py.
"""
import json
import math
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import board_gen as B  # noqa: E402
import geometry as G  # noqa: E402

BUNDLE_DIR = os.path.join(HERE, "bundle")
CONTROLS_DIR = os.path.join(HERE, "controls")
STAGING_DIR = os.path.join(HERE, "build_staging")
SUBMISSION_FILE = "substrate.kicad_pcb"
PYTHON = os.path.join(REPO_ROOT, ".venv", "bin", "python")
SBX = os.path.join(REPO_ROOT, "scripts", "sbx.py")
REFILL_TIMEOUT_S = 900

REFILL_SCRIPT = '''"""In the pod: refill and re-save every <name>.kicad_pcb here into out/<name>.kicad_pcb."""
import glob, os, shutil, sys
import pcbnew
os.makedirs("out", exist_ok=True)
for path in sorted(glob.glob("*.kicad_pcb")):
    name = path[:-len(".kicad_pcb")]
    shutil.copy("substrate.kicad_pro", name + ".kicad_pro")
    shutil.copy("substrate.kicad_dru", name + ".kicad_dru")
    board = pcbnew.LoadBoard(path)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard("out/" + path, board)
    print("refilled", name, flush=True)
sys.stdout.flush(); os._exit(0)
'''


def split_routing_tracks(board, pieces=200):
    """Control: every TX0_P track on L3 cut into many collinear pieces (identical copper)."""
    tracks = []
    for net, layer, width, start, end in board.tracks:
        if net == "TX0_P" and layer == G.SIGNAL_ROUTING_LAYER and math.dist(start, end) > 0.3:
            points = [(start[0] + (end[0] - start[0]) * k / pieces, start[1] + (end[1] - start[1]) * k / pieces)
                      for k in range(pieces + 1)]
            tracks += [(net, layer, width, a, b) for a, b in zip(points, points[1:])]
        else:
            tracks.append((net, layer, width, start, end))
    board.tracks = tracks
    return board


def add_stub(board):
    """Control: a 0.1 mm dangling stub off the P route on L3."""
    path = board.target_paths[0]
    start = path[3]
    board.track("TX0_P", G.SIGNAL_ROUTING_LAYER, B.REFERENCE_TRUNK["width"], start, (start[0], start[1] - 0.10))
    return board


def control_boards():
    """name -> (board, expected outcome): pass, or the hidden rule it is built to break (v3: Astra's set)."""
    return {
        "golden": (B.golden_board(), "pass"),
        "alternate_northern_webs": (B.golden_board(alternate=True), "pass"),
        "constant_width_21um": (B.golden_board(fault="constant_width"), "pass"),
        "wide_web_arms_35um": (B.golden_board(fault="wide_web_arm"), "pass (slotted-field arm bound)"),
        "golden_split_into_pieces": (split_routing_tracks(B.golden_board()), "pass"),
        "golden_without_return_vias": (B.golden_board(with_return_vias=False), "pass (return vias are informational)"),
        "starter": (B.starter_board(), "fail: unconnected"),
        "neg_stay_coupled": (B.golden_board(fault="stay_coupled"), "fail: trace_metal_without_plane"),
        "neg_stay_split": (B.golden_board(fault="stay_split"), "fail: coupled_fraction"),
        "neg_pinch": (B.golden_board(fault="pinch"), "fail: coupled_z_diff_out_of_band"),
        "neg_wide_core_arm": (B.golden_board(fault="wide_core_arm"), "fail: uncoupled_arm_mismatch"),
        "neg_layer_hop": (B.golden_board(fault="layer_hop"), "fail: drc (TX0 vent crossing uses L3)"),
        "neg_no_ball_cutout": (B.golden_board(with_cutout=False), "fail: ball_pad_plane_cutout"),
        "neg_split_at_first_ball": (B.golden_board(split_x=4.0 + B.REFERENCE_TRUNK["pitch"] / 2),
                                    "fail: intra_pair_skew"),
        "neg_square_corners": (B.golden_board(chamfer=0.0, soften_corners=False), "fail: sharpest_corner"),
        "neg_stub": (add_stub(B.golden_board()), "fail: single_chain"),
    }


def raw_edit_of_starter(starter_text, golden, starter):
    """The KiCad-saved starter with golden's extra vias, tracks and cutouts appended as plain text, the way a solver
    editing the file by hand (without KiCad) would hand it in: zones not refilled."""
    added_vias = [v for v in golden.vias if v not in starter.vias]
    added_tracks = [t for t in golden.tracks if t not in starter.tracks]
    added_cutouts = [c for c in golden.cutouts if c not in starter.cutouts]
    lines = [B.via_line(*v) for v in added_vias] + [B.track_line(*t) for t in added_tracks]
    for name, layer, points in added_cutouts:
        lines += B.keepout_lines(name, layer, points)
    body = starter_text.rstrip()
    assert body.endswith(")")
    return body[:-1] + "\n".join(lines) + "\n)\n"


def layer_heights():
    """Centre z of every copper layer below the top surface, mm."""
    heights, z = {}, 0.0
    for index, (layer, _, _) in enumerate(G.LAYERS):
        heights[layer] = round(z + G.COPPER_THICKNESS / 2, 6)
        z += G.COPPER_THICKNESS
        if index < len(G.LAYERS) - 1:
            z += G.CORE_THICKNESS if layer == G.CORE_TOP_LAYER else G.BUILDUP_DIELECTRIC_THICKNESS
    return heights


def grader_constants():
    return {
        "layer_heights_mm": layer_heights(),
        "delay_ps_per_mm": G.ABF_DELAY_PS_PER_MM,
        "max_skew_ps": G.MAX_SKEW_PS,
        "z_diff_band_ohm": list(G.DIFF_IMPEDANCE_BAND_OHM),
        "max_coupling_gap_mm": 0.10,             # edge gap beyond ~3 dielectric heights: the pair is uncoupled there
        "max_mismatch_length_per_window_mm": G.MAX_MISMATCH_LENGTH_PER_WINDOW,   # ~1.5 ps of flight per 0.5 mm
        "uncoupled_arm_z0_ohm": G.UNCOUPLED_ARM_Z0_OHM,
        "uncoupled_arm_max_reflection": G.UNCOUPLED_ARM_MAX_REFLECTION,
        "max_unsupported_length_per_window_mm": G.MAX_UNSUPPORTED_LENGTH_PER_WINDOW,
        "min_coupled_fraction": 0.60,
        "own_via_exclusion_mm": 0.15,            # plane antipads of the route's own transition vias are expected
        "copper_layer_order": [layer for layer, _, _ in G.LAYERS],
        "microvia": {"pad": G.MICROVIA_PAD, "drill": G.MICROVIA_DRILL},
        "min_via_centre_distance_mm": round(G.MICROVIA_DRILL + 0.045, 4),
        "forbidden_new_via_spans": [[G.CORE_TOP_LAYER, G.CORE_BOTTOM_LAYER]],
        "stripline": {"copper_thickness": G.COPPER_THICKNESS, "dielectric_below": G.BUILDUP_DIELECTRIC_THICKNESS,
                      "dielectric_above": G.BUILDUP_DIELECTRIC_THICKNESS, "dk": G.BUILDUP_DK,
                      "vent_extent_x_mm": vent_extent_x(), "l3_to_l5_face_mm": G.L3_TO_L5_FACE},
        "return_via_hops": [list(hop) for hop in G.RETURN_VIA_HOPS],
        "return_via_radius_mm": G.RETURN_VIA_RADIUS,
        "target_ball_pads": [[list(B.ball_position(*ball)), G.BALL_PAD / 2] for ball in G.TARGET_BALLS],
        "ball_cutout_min_coverage": G.BALL_CUTOUT_MIN_COVERAGE,
    }


def vent_extent_x():
    """Outermost x of the vent slots (the slot ends round out beyond VENT_FIELD_X)."""
    xs = [x for _, _, points in B.vent_slot_polygons() for x, _ in points]
    return [round(min(xs), 4), round(max(xs), 4)]


def refill_in_pod(boards):
    """Write raw boards to staging, refill + save them in a pod, return {name: KiCad-saved text}."""
    shutil.rmtree(STAGING_DIR, ignore_errors=True)
    os.makedirs(STAGING_DIR)
    for name, board in boards.items():
        write(os.path.join(STAGING_DIR, name + ".kicad_pcb"), B.board_text(board))
    write(os.path.join(STAGING_DIR, "substrate.kicad_pro"), B.project_json())
    write(os.path.join(STAGING_DIR, "substrate.kicad_dru"), B.RULES_TEXT)
    write(os.path.join(STAGING_DIR, "refill.py"), REFILL_SCRIPT)
    pulled = os.path.join(STAGING_DIR, "pulled")
    subprocess.run([PYTHON, SBX, STAGING_DIR, "python3 refill.py", "--timeout", str(REFILL_TIMEOUT_S), "--pull", pulled],
                   check=True)
    return {name: read(os.path.join(pulled, name + ".kicad_pcb")) for name in boards}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as output:
        output.write(text)


def read(path):
    with open(path) as source:
        return source.read()


def write_bundle(starter_text, golden_text):
    shutil.rmtree(BUNDLE_DIR, ignore_errors=True)
    project, rules = B.project_json(), B.RULES_TEXT
    for folder in ("workspace", "oracle"):
        write(os.path.join(BUNDLE_DIR, folder, "substrate.kicad_pro"), project)
        write(os.path.join(BUNDLE_DIR, folder, "substrate.kicad_dru"), rules)
    write(os.path.join(BUNDLE_DIR, "workspace", SUBMISSION_FILE), starter_text)
    write(os.path.join(BUNDLE_DIR, "oracle", "starter.kicad_pcb"), starter_text)
    write(os.path.join(BUNDLE_DIR, "reference_solution", SUBMISSION_FILE), golden_text)
    write(os.path.join(BUNDLE_DIR, "oracle", "constants.json"), json.dumps(grader_constants(), indent=1))
    shutil.copy(os.path.join(HERE, "oracle_src", "substrate_checks.py"), os.path.join(BUNDLE_DIR, "oracle"))
    shutil.copy(os.path.join(HERE, "zdiff2d.py"), os.path.join(BUNDLE_DIR, "oracle"))
    shutil.copy(os.path.join(HERE, "oracle_src", "oracle_grade.py"), os.path.join(BUNDLE_DIR, "oracle_grade.py"))
    shutil.copy(os.path.join(HERE, "task_prompt.md"), os.path.join(BUNDLE_DIR, "task_prompt.md"))
    meta = {"title": "Bump-to-ball differential routing on an FCBGA substrate (v3)", "domain": "package_si",
            "lever_ids": [], "fairness": "hidden_review", "submission_files": [SUBMISSION_FILE],
            "sanity_cmd": f"kicad-cli pcb drc --output /tmp/drc.json {SUBMISSION_FILE}",
            "summary": "Route TX0_P/N bump to ball on a 4-2-4 ABF substrate; hidden package-SI review."}
    write(os.path.join(BUNDLE_DIR, "meta.json"), json.dumps(meta, indent=1))


def main():
    controls = control_boards()
    saved = refill_in_pod({name: board for name, (board, _) in controls.items()})
    write_bundle(saved["starter"], saved["golden"])
    shutil.rmtree(CONTROLS_DIR, ignore_errors=True)
    expectations = {}
    for name, (_, expected) in controls.items():
        write(os.path.join(CONTROLS_DIR, name, SUBMISSION_FILE), saved[name])
        expectations[name] = expected
    write(os.path.join(CONTROLS_DIR, "golden_raw_edit", SUBMISSION_FILE),
          raw_edit_of_starter(saved["starter"], controls["golden"][0], controls["starter"][0]))
    expectations["golden_raw_edit"] = "pass (golden copper typed into the KiCad-saved starter, not refilled)"
    write(os.path.join(HERE, "controls_expected.json"), json.dumps(expectations, indent=1))
    print("bundle and", len(expectations), "controls written")


if __name__ == "__main__":
    main()
