"""Hidden grader of JETSON-PCIE-1: python3 oracle_grade.py <submission dir containing the board>.

Order: the board exists and loads -> nothing locked changed (footprints, other nets, zones, stackup) -> zone refill
+ KiCad DRC under the locked project rules, only violations not in the starter's baseline count -> each of the four
nets is one unbroken pad-to-pad chain (J15 -> AC cap -> J2) -> the hidden SI review: differential impedance of the
coupled route and its uncoupled length, reference planes under the trace, GND return vias at layer changes,
intra-pair skew, spacing to other nets' tracks, total length. Prints the eelib grading JSON as its last line.
All limits come from oracle/constants.json (written by build.py); see oracle/REVIEW_RULES.md.
"""
import json
import math
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ORACLE_DIR = os.path.join(HERE, "oracle")
sys.path.insert(0, ORACLE_DIR)

import eelib  # noqa: E402
import pcbnew  # noqa: E402
import board_checks as checks  # noqa: E402

CONSTANTS = json.load(open(os.path.join(ORACLE_DIR, "constants.json")))
SNAPSHOT = json.load(open(os.path.join(ORACLE_DIR, "starter_snapshot.json")))
DRC_BASELINE = json.load(open(os.path.join(ORACLE_DIR, "drc_baseline.json")))
SUBMISSION_FILE = CONSTANTS["board_file"]
PROJECT_FILE = os.path.join(ORACLE_DIR, "locked.kicad_pro")
RULES_FILE = os.path.join(ORACLE_DIR, "locked.kicad_dru")
LENGTH_TOLERANCE = 1e-4          # mm: compare lengths at 0.1 um resolution, never raw floats at a limit


STARTED = time.time()


def log(stage):
    """Stage timing on stderr (the harness reads only stdout)."""
    print(f"[{time.time() - STARTED:7.1f} s] {stage}", file=sys.stderr, flush=True)


def main(grader):
    submission_path = os.path.join(os.path.abspath(sys.argv[1]), SUBMISSION_FILE)
    if not grader.require("file_exists", os.path.isfile(submission_path), f"{SUBMISSION_FILE} missing"):
        return
    board, board_copy = checks.load_with_project(submission_path, PROJECT_FILE, RULES_FILE, tempfile.mkdtemp())
    if not grader.require("board_loads", board is not None, "KiCad could not load the board file"):
        return
    log("loaded")
    if not check_integrity(grader, board, submission_path):
        return
    log("integrity done")
    chains = check_connectivity(grader, board)
    log("connectivity done")
    if not check_drc(grader, board, board_copy):
        return
    if chains is None:
        return
    log("drc done")
    review(grader, board, chains)


def check_integrity(grader, board, submission_path):
    with open(submission_path, errors="replace") as board_file:
        text = board_file.read()
    problems = checks.integrity_problems(SNAPSHOT, checks.snapshot(board, text, CONSTANTS["target_nets"]))
    added = added_object_problems(board)
    return grader.require("locked_design_unchanged", not (problems + added), "; ".join((problems + added)[:4]))


def added_object_problems(board):
    """Target-net copper only as tracks / arcs / vias on copper layers (no zones on the target nets)."""
    return [f"a zone on target net {zone.GetNetname()}" for zone in board.Zones()
            if zone.GetNetname() in CONSTANTS["target_nets"]]


def check_connectivity(grader, board):
    """Each target net one unbranched chain between its two pads. Returns {net: report} or None."""
    reports = {}
    for net, pads in CONSTANTS["net_pads"].items():
        graph, terminals = checks.build_net_graph(board, net, CONSTANTS["layer_heights_mm"])
        report = checks.simple_path_report(graph, terminals, pads)
        report["graph"] = graph
        reports[net] = report
    problems = [f"{net}: {report['detail']}" for net, report in reports.items() if not report["ok"]]
    if not grader.require("connected_pad_to_pad", not problems, "; ".join(problems)[:400]):
        return None
    return reports


def check_drc(grader, board, board_copy):
    """Refill and DRC; count only error violations the starter does not already have, and unconnected items."""
    report = checks.refill_and_drc(board, board_copy)
    if report is None:
        raise RuntimeError("DRC did not finish (infrastructure, not a design result)")
    new_errors, unconnected = checks.new_drc_errors(report, DRC_BASELINE["error_keys"])
    grader.count("new_drc_errors", len(new_errors), max=0)
    grader.count("unconnected_items", len(unconnected), max=0)
    if new_errors or unconnected:
        first = (new_errors + unconnected)[0]
        grader.error(f"DRC: {first.get('type')} {first.get('description', '')[:160]}")
        return False
    return True


def review(grader, board, chains):
    """The hidden SI review on a connected, DRC-clean, untouched-elsewhere board."""
    layers_used = sorted({piece[0] for report in chains.values() for piece in report["ordered_pieces"]})
    off_layer = [layer for layer in layers_used if layer not in CONSTANTS["reference_layers"]]
    if not grader.require("routed_on_signal_layers", not off_layer, f"target copper on plane layers {off_layer}"):
        return
    other_vias = [f"{v.GetNetname()} {checks.layer_name(board, v.TopLayer())}-{checks.layer_name(board, v.BottomLayer())}"
                  for v in board.GetTracks() if v.GetClass() == "PCB_VIA" and
                  (v.GetNetname() in CONSTANTS["target_nets"] or v.GetNetname() == checks.GND_NET) and
                  (checks.layer_name(board, v.TopLayer()), checks.layer_name(board, v.BottomLayer())) != ("F.Cu", "B.Cu")]
    if not grader.require("vias_are_through_vias", not other_vias, "; ".join(other_vias[:3])):
        return
    samples = {net: checks.route_samples(report["ordered_pieces"], CONSTANTS["sample_step_mm"])
               for net, report in chains.items()}
    check_impedance(grader, chains, samples)
    log("check_impedance")
    check_reference(grader, board, chains, samples)
    log("check_reference")
    check_return_vias(grader, board, chains)
    log("check_return_vias")
    check_skew_and_length(grader, chains)
    log("check_skew_and_length")
    check_spacing(grader, board, chains)
    log("check_spacing")
    add_information(grader, "info_sharpest_corner_deg",
                    round(max(checks.sharpest_corner_deg(r["graph"]) for r in chains.values()), 1), "informational")
    add_information(grader, "info_via_stub_length_mm",
                    round(max(r["via_stub_length"] for r in chains.values()), 3), "unused through-via barrel")


def check_impedance(grader, chains, samples):
    """Per net: the length whose local 2D differential impedance is outside the band or whose partner is farther
    than the coupling gap (pad and via breakouts). Gold has only its breakouts there."""
    table = checks.ImpedanceTable(CONSTANTS["stack_by_layer"], CONSTANTS["z_diff_band_ohm"])
    worst, where, typical = 0.0, "", {}
    for net, partner in CONSTANTS["partners"].items():
        report = checks.impedance_report(samples[net], chains[partner]["ordered_pieces"], table,
                                         CONSTANTS["max_coupled_gap_mm"])
        if report["out_of_band_length"] >= worst:
            worst, where = report["out_of_band_length"], f"{net} {report['worst']}"
        for layer, width, gap in report["gaps"]:
            typical[(layer, width, gap)] = typical.get((layer, width, gap), 0) + 1
    band = CONSTANTS["z_diff_band_ohm"]
    grader.check("length_off_z_band_or_uncoupled_mm", round(worst, 4), hi=CONSTANTS["max_off_band_mm"], unit="mm")
    if worst > CONSTANTS["max_off_band_mm"]:
        grader.error(f"differential impedance outside {band[0]}-{band[1]} ohm over {worst:.2f} mm: {where}"[:300])
    common = sorted(typical, key=typical.get, reverse=True)[:3]
    add_information(grader, "info_common_geometry_z_diff_ohm",
                    [[layer, width, gap, round(table.solve(layer, width, max(gap, 0.01)), 1)] for layer, width, gap in common],
                    "layer, width, gap, 2D Z_diff")


def check_reference(grader, board, chains, samples):
    """Trace metal over GND on every reference layer of its layer: no other net's copper (split plane / power
    island) and no void beyond antipad size under it, away from the route's own vias and pads."""
    margin = CONSTANTS["void_enclosure_radius_mm"] + 1.0
    points = [sample[1] for net_samples in samples.values() for sample in net_samples]
    region = (min(p[0] for p in points) - margin, min(p[1] for p in points) - margin,
              max(p[0] for p in points) + margin, max(p[1] for p in points) + margin)
    plane_map = checks.PlaneMap(board, CONSTANTS["plane_layers"], region)
    reference_samples = {net: checks.route_samples(report["ordered_pieces"], CONSTANTS["reference_step_mm"])
                         for net, report in chains.items()}
    other_vias = checks.other_net_via_points(board, region, CONSTANTS["target_nets"])
    worst, one_plane, antipad, places, gap_places = 0.0, 0.0, 0.0, [], []
    for net, report in chains.items():
        result = checks.reference_report(reference_samples[net], CONSTANTS["reference_layers"], plane_map,
                                         checks.transition_vias(report), CONSTANTS["own_via_radius_mm"],
                                         CONSTANTS["terminal_pad_boxes"][net], CONSTANTS["own_pad_margin_mm"],
                                         CONSTANTS["void_enclosure_radius_mm"], other_vias,
                                         CONSTANTS["antipad_radius_mm"])
        if result["unreferenced"] > worst:
            worst, places = result["unreferenced"], result["places"]
        if result["one_plane_gap"] > one_plane:
            one_plane, gap_places = result["one_plane_gap"], result["gap_places"]
        antipad = max(antipad, result["over_antipad"])
    grader.check("length_without_gnd_reference_mm", round(worst, 4), hi=CONSTANTS["max_unreferenced_mm"], unit="mm")
    if worst > CONSTANTS["max_unreferenced_mm"]:
        grader.error(f"trace over a split / void in its reference plane(s): {places}"[:300])
    add_information(grader, "info_stripline_one_plane_gap_mm", round(one_plane, 3), f"other plane intact: {gap_places}")
    add_information(grader, "info_length_over_other_vias_antipads_mm", round(antipad, 3), "informational")


def check_return_vias(grader, board, chains):
    """Every via where the route changes layer (and so reference plane) has a GND via within the radius."""
    gnd = checks.gnd_via_points(board)
    worst, where = 0.0, ""
    for net, report in chains.items():
        for via in checks.transition_vias(report):
            distance = min((math.dist(via, g) for g in gnd), default=math.inf)
            if distance > worst:
                worst, where = distance, f"{net} via at ({via[0]:.3f},{via[1]:.3f})"
    grader.check("farthest_gnd_return_via_mm", round(worst, 4), hi=CONSTANTS["return_via_radius_mm"], unit="mm")
    if worst > CONSTANTS["return_via_radius_mm"]:
        grader.error(f"no GND via within {CONSTANTS['return_via_radius_mm']} mm of {where}")


def leg_delay_ps(chains, leg):
    """Flight time of one side (P or N) from J15 to J2: tracks by layer velocity, via barrels at the inner Dk."""
    delay = 0.0
    for net in leg:
        report = chains[net]
        for layer, start, end, _ in report["ordered_pieces"]:
            delay += math.dist(start, end) * CONSTANTS["delay_ps_per_mm"][layer]
        for upper, lower, _ in report["barrels"]:
            delay += abs(CONSTANTS["layer_heights_mm"][lower] - CONSTANTS["layer_heights_mm"][upper]) * \
                CONSTANTS["via_delay_ps_per_mm"]
    return delay


def check_skew_and_length(grader, chains):
    legs = CONSTANTS["legs"]
    delays = {side: leg_delay_ps(chains, nets) for side, nets in legs.items()}
    skew = abs(delays["P"] - delays["N"])
    grader.check("intra_pair_skew_ps", round(skew, 3), hi=CONSTANTS["max_skew_ps"], unit="ps")
    lengths = {side: sum(chains[net]["length"] for net in nets) for side, nets in legs.items()}
    longest = max(lengths.values())
    grader.check("routed_length_mm", round(longest, 3), hi=CONSTANTS["max_routed_length_mm"], unit="mm")
    add_information(grader, "info_length_p_n_mm", [round(lengths["P"], 3), round(lengths["N"], 3)], "pad centre to pad centre")


def check_spacing(grader, board, chains):
    """Edge-to-edge distance from the route's tracks to other nets' tracks on the same layer."""
    nearest = []
    for net, report in chains.items():
        own = {net, CONSTANTS["partners"][net]}
        nearest += checks.track_spacing(board, report["ordered_pieces"], own)
    gap, layer, other, x, y = min(nearest) if nearest else (math.inf, "", "", 0, 0)
    grader.check("min_spacing_to_other_tracks_mm", round(gap, 4) if math.isfinite(gap) else 99.0,
                 lo=CONSTANTS["min_track_spacing_mm"] - LENGTH_TOLERANCE, unit="mm")
    if gap < CONSTANTS["min_track_spacing_mm"] - LENGTH_TOLERANCE:
        grader.error(f"{gap:.3f} mm to {other} on {layer} near ({x},{y})")


def add_information(grader, name, value, detail):
    """A check that never fails: recorded for reviewers, not graded."""
    grader.checks.append({"name": name, "passed": True, "value": value, "detail": detail, "margin": None})


if __name__ == "__main__":
    started = STARTED
    result_grader = eelib.Grader()
    try:
        main(result_grader)
        log("graded")              # timing on stderr only: checks must be identical on a regrade
        result_grader.finish()
    except SystemExit:
        pass
    except Exception:
        import traceback
        print(json.dumps({"passed": False, "reward": 0.0, "checks": result_grader.checks, "margins": {},
                          "errors": result_grader.errors + [traceback.format_exc()[-1500:]],
                          "oracle_exception": True}))
    sys.stdout.flush()
    os._exit(0)
