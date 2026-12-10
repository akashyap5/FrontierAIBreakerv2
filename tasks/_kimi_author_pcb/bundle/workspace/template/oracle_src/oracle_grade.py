"""Hidden grader of pkg_substrate_route: python3 oracle_grade.py <submission dir containing substrate.kicad_pcb>.

Order: the file exists and loads -> locked objects unchanged -> refill + KiCad DRC under the locked rules -> the
target pair is one unbranched chain per net -> stated routing rules -> the hidden review (impedance of the coupled
sections, skew, reference-plane voids under the route, GND return vias, ball-pad cutout, corners)
-> optional 3D transition check. Prints the eelib grading JSON as its last line.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ORACLE_DIR = os.path.join(HERE, "oracle")
sys.path.insert(0, ORACLE_DIR)

import eelib  # noqa: E402
import pcbnew  # noqa: E402
import substrate_checks as checks  # noqa: E402

SUBMISSION_FILE = "substrate.kicad_pcb"
STARTER_BOARD = os.path.join(ORACLE_DIR, "starter.kicad_pcb")
PROJECT_FILE = os.path.join(ORACLE_DIR, "substrate.kicad_pro")
RULES_FILE = os.path.join(ORACLE_DIR, "substrate.kicad_dru")
CONSTANTS = json.load(open(os.path.join(ORACLE_DIR, "constants.json")))


def main(grader):
    submission_path = os.path.join(os.path.abspath(sys.argv[1]), SUBMISSION_FILE)
    if not grader.require("file_exists", os.path.isfile(submission_path), f"{SUBMISSION_FILE} missing"):
        return
    work_dir, starter_dir = tempfile.mkdtemp(prefix="sub_"), tempfile.mkdtemp(prefix="ref_")
    board, board_copy = checks.load_with_project(submission_path, PROJECT_FILE, RULES_FILE, work_dir)
    if not grader.require("board_loads", board is not None, "KiCad could not load the board file"):
        return
    starter, _ = checks.load_with_project(STARTER_BOARD, PROJECT_FILE, RULES_FILE, starter_dir)
    starter_snapshot = checks.snapshot(starter, open(STARTER_BOARD).read())
    if not check_integrity(grader, board, starter_snapshot, submission_path):
        return
    drc = checks.refill_and_drc(board, board_copy)
    grader.count("drc_errors", len(drc["errors"]), max=0)
    grader.count("unconnected_items", len(drc["unconnected"]), max=0)
    if drc["errors"] or drc["unconnected"]:
        first = (drc["errors"] + drc["unconnected"])[0]
        grader.error(f"DRC: {first.get('type')} {first.get('description', '')[:160]}")
        return
    check_route(grader, board, starter_snapshot)


def check_integrity(grader, board, starter_snapshot, submission_path):
    with open(submission_path, errors="replace") as board_file:
        submission_text = board_file.read()
    problems = checks.integrity_problems(starter_snapshot, checks.snapshot(board, submission_text))
    return grader.require("locked_design_unchanged", not problems, "; ".join(problems[:4]))


def check_route(grader, board, starter_snapshot):
    heights = CONSTANTS["layer_heights_mm"]
    reports, graphs = {}, {}
    for net in checks.TARGET_NETS:
        graph, terminals = checks.build_net_graph(board, net, heights)
        graphs[net], reports[net] = graph, checks.simple_path_report(graph, terminals)
        grader.require(f"{net}_single_chain_bump_to_ball", reports[net]["ok"], reports[net]["detail"])
    if not all(report["ok"] for report in reports.values()):
        return
    check_stated_construction(grader, board, graphs, starter_snapshot)
    samples = {net: checks.route_samples(reports[net]["ordered_pieces"], checks.ROUTING_LAYER) for net in checks.TARGET_NETS}
    check_coupling(grader, reports, samples)
    skew_ps = abs(reports["TX0_P"]["length"] - reports["TX0_N"]["length"]) * CONSTANTS["delay_ps_per_mm"]
    grader.check("intra_pair_skew_ps", round(skew_ps, 3), hi=CONSTANTS["max_skew_ps"], unit="ps")
    check_reference_planes(grader, board, graphs, samples)
    missing = checks.missing_return_vias(board, checks.TARGET_NETS, [tuple(h) for h in CONSTANTS["return_via_hops"]],
                                         CONSTANTS["return_via_radius_mm"])
    add_information(grader, "info_signal_vias_without_same_span_gnd_via_within_0p30mm", len(missing),
                    "; ".join(missing[:4]))   # v2: diagnostic only (openEMS showed no measurable effect here)
    coverage = checks.ball_cutout_coverage(board, [(tuple(c), r) for c, r in CONSTANTS["target_ball_pads"]],
                                           checks.BALL_CUTOUT_LAYER)
    grader.check("ball_pad_plane_cutout_coverage", round(coverage, 3), lo=CONSTANTS["ball_cutout_min_coverage"])
    corner = max(checks.sharpest_corner_deg(graphs[net]) for net in checks.TARGET_NETS)
    grader.check("sharpest_corner_deg", round(corner, 2), hi=checks.MAX_CORNER_DEVIATION_DEG, unit="deg")


def check_stated_construction(grader, board, graphs, starter_snapshot):
    """The prompt's construction rules: long routing only on L3, laser microvias of the stated size, staggered,
    GND additions limited to vias and short via-to-via jogs."""
    long_runs = [f"{net} {layer} run {length:.3f} mm" for net, graph in graphs.items()
                 for (layer, _), length in checks.jog_run_lengths(graph, checks.ROUTING_LAYER).items()
                 if length > checks.MAX_JOG_SEGMENT_LENGTH + 0.001]
    grader.require("long_routing_only_on_l3", not long_runs, "; ".join(long_runs[:4]))
    via_problems = checks.new_via_problems(board, starter_snapshot["vias"], CONSTANTS["copper_layer_order"],
                                           CONSTANTS["microvia"], CONSTANTS["min_via_centre_distance_mm"],
                                           CONSTANTS["forbidden_new_via_spans"])
    grader.require("microvias_sized_and_staggered", not via_problems, "; ".join(via_problems[:4]))
    gnd_problems = checks.gnd_jog_problems(board, starter_snapshot["tracks"], checks.MAX_GND_TRACK_LENGTH)
    grader.require("gnd_additions_are_vias_and_short_jogs", not gnd_problems, "; ".join(gnd_problems[:4]))


def check_coupling(grader, reports, samples):
    """Coupled fraction, and one length budget per impedance regime: coupled sections against the differential band,
    uncoupled arms against 50 ohm single-ended."""
    stack, band = CONSTANTS["stripline"], CONSTANTS["z_diff_band_ohm"]
    pieces = {net: [p for p in reports[net]["ordered_pieces"] if p[0] == checks.ROUTING_LAYER] for net in checks.TARGET_NETS}
    coupling = {net: checks.coupling_report(samples[net], pieces[partner], stack, band, CONSTANTS["max_coupling_gap_mm"],
                                            CONSTANTS["uncoupled_arm_z0_ohm"], CONSTANTS["uncoupled_arm_max_reflection"])
                for net, partner in (("TX0_P", "TX0_N"), ("TX0_N", "TX0_P"))}
    fraction = min(c["coupled_length"] / c["route_length"] if c["route_length"] else 0.0 for c in coupling.values())
    grader.check("coupled_fraction_of_l3_route", round(fraction, 4), lo=CONSTANTS["min_coupled_fraction"])
    budget = CONSTANTS["max_mismatch_length_per_window_mm"]
    coupled_bad = max(c["coupled_out_of_band_in_window"] for c in coupling.values())
    grader.check("coupled_z_diff_out_of_band_length_in_any_0p5mm_window_mm", round(coupled_bad, 4), hi=budget, unit="mm")
    arm_bad = max(c["arm_mismatch_in_window"] for c in coupling.values())
    grader.check("uncoupled_arm_mismatch_length_in_any_0p5mm_window_mm", round(arm_bad, 4), hi=budget, unit="mm")
    medians = [c["median_z"] for c in coupling.values() if c["median_z"] is not None]
    if medians:
        add_information(grader, "info_median_coupled_z_diff_ohm", round(medians[0], 2), "informational")


def check_reference_planes(grader, board, graphs, samples):
    """Trace metal over filled GND copper on L2 and L4: per leg and plane, the unsupported length in any 0.5 mm
    window (fringe grazing up to one dielectric height is tolerated; locked degassing holes are never exempt)."""
    own_vias = [extra[2] for graph in graphs.values() for _, _, _, kind, extra in graph.edges if kind == "via"]
    worst, worst_where, halo_samples = 0.0, "", 0
    for net in checks.TARGET_NETS:
        support = checks.reference_plane_support(board, samples[net], checks.DEGAS_PLANE_LAYERS, own_vias,
                                                 CONSTANTS["own_via_exclusion_mm"])
        halo_samples += support["halo_samples"]
        for layer, intervals in support["unsupported"].items():
            length = checks.worst_window_length(intervals, checks.OUT_OF_BAND_WINDOW)
            if length > worst:
                worst, worst_where = length, f"{net} on {layer} near {intervals[0][0]:.3f} mm along the route"
    grader.check("trace_metal_without_plane_in_any_0p5mm_window_mm", round(worst, 4),
                 hi=CONSTANTS["max_unsupported_length_per_window_mm"], unit="mm")
    if worst > CONSTANTS["max_unsupported_length_per_window_mm"]:
        grader.error(f"trace metal without GND copper under it: {worst_where}")
    add_information(grader, "info_samples_with_void_within_one_width_of_edge", halo_samples, "informational")


def add_information(grader, name, value, detail):
    """A check that never fails: recorded for reviewers, not graded."""
    grader.checks.append({"name": name, "passed": True, "value": value, "detail": detail, "margin": None})


if __name__ == "__main__":
    result_grader = eelib.Grader()
    try:
        main(result_grader)
        result_grader.finish()
    except SystemExit:
        pass
    except Exception:
        import traceback
        print(json.dumps({"passed": False, "reward": 0.0, "checks": result_grader.checks, "margins": {},
                          "errors": result_grader.errors + [traceback.format_exc()[-1500:]],
                          "oracle_exception": True}))
    sys.stdout.flush()
    os._exit(0)          # pcbnew can crash while the interpreter shuts down; the result is already printed
