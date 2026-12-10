#!/usr/bin/env python3
"""Grade one submitted board for an open-boards routing task (the fixed JETSON-PCIE-X4 v2 grader, generalised).

Usage:
    python3 oracle_grade.py --board <submission.kicad_pcb> [--work <scratch dir>] [--json <out>]
    python3 oracle_grade.py --build-baselines <out dir>     # (re)write the starter DRC baseline and digest

The submission is copied next to the oracle's locked starter .kicad_pro / .kicad_dru (files next to the
submitted board are never used), loaded, refilled and saved once. That one refilled board is used for every
check: SI measurements, the reference-plane check, DRC (kicad-cli, run in parallel with the SI checks) and,
last, the board-integrity comparison. The starter's DRC baseline and integrity digest are precomputed in
oracle/ so a grade never has to load or DRC the starter.

The LAST stdout line is the JSON result line (eelib protocol).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # oracle/pcb_task
ORACLE_DIR = os.path.dirname(ROOT)                # oracle
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(ROOT))

import pcbnew  # noqa: E402
import eelib  # noqa: E402
import board_integrity  # noqa: E402
import drc_baseline  # noqa: E402
import si_checks as checks  # noqa: E402

STARTER_DIR = os.path.join(ROOT, "out", "starter")
STEM = checks.STEM
STARTER_BOARD = os.path.join(STARTER_DIR, STEM + ".kicad_pcb")
LOCKED_PROJECT = os.path.join(STARTER_DIR, STEM + ".kicad_pro")
LOCKED_RULES = os.path.join(STARTER_DIR, STEM + ".kicad_dru")
DRC_BASELINE_FILE = "starter_drc_baseline.json"
INTEGRITY_DIGEST_FILE = "starter_integrity_digest.json"
DETAIL_ROWS = 10
DIAGNOSTICS = {}                    # untruncated details, written only with --json (eelib truncates details)


def net_label(net):
    return net.split("/")[-1]


def round_floats(value, digits=4):
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, dict):
        return {key: round_floats(item, digits) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [round_floats(item, digits) for item in value]
    return value


# --- Starter baselines -----------------------------------------------------------------------------------------------

def build_baselines(out_dir):
    """Write the starter's DRC baseline and integrity digest, graded exactly like a submission."""
    os.makedirs(out_dir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="open_board_baseline_")
    staged = drc_baseline.stage_board(STARTER_BOARD, LOCKED_PROJECT, LOCKED_RULES, work)
    drc_baseline.load_and_refill(staged)
    report, log = drc_baseline.run_drc(staged)
    if report is None:
        raise RuntimeError("starter DRC failed: " + log)
    with open(os.path.join(out_dir, DRC_BASELINE_FILE), "w", encoding="utf-8") as handle:
        json.dump(drc_baseline.baseline_from_report(report), handle, indent=0, sort_keys=True)
    items = board_integrity.canonical_items(staged, set(checks.TARGET_NETS))
    with open(os.path.join(out_dir, INTEGRITY_DIGEST_FILE), "w", encoding="utf-8") as handle:
        json.dump(board_integrity.digest(items), handle, indent=0, sort_keys=True)
    shutil.rmtree(work, ignore_errors=True)


def starter_baselines(work_dir):
    """(DRC baseline, integrity digest) shipped in oracle/, rebuilt in a subprocess if KiCad's version differs."""
    baseline = drc_baseline.load_baseline(os.path.join(ORACLE_DIR, DRC_BASELINE_FILE))
    digest = board_integrity.load_starter_digest(os.path.join(ORACLE_DIR, INTEGRITY_DIGEST_FILE))
    if baseline is not None and digest is not None:
        return baseline, digest
    rebuilt = os.path.join(work_dir, "rebuilt_baselines")
    subprocess.run([sys.executable, os.path.abspath(__file__), "--build-baselines", rebuilt], check=True,
                   capture_output=True)
    with open(os.path.join(rebuilt, DRC_BASELINE_FILE), encoding="utf-8") as handle:
        baseline = json.load(handle)
    with open(os.path.join(rebuilt, INTEGRITY_DIGEST_FILE), encoding="utf-8") as handle:
        digest = json.load(handle)
    return baseline, digest


# --- SI checks ---------------------------------------------------------------------------------------------------------

def grade_connectivity(grader, board):
    """Connectivity, length and per-net routes; returns ({pair: {net: route}}, incomplete nets)."""
    routes, incomplete = {}, []
    for pair in checks.PAIRS:
        routes[pair["name"]] = {}
        for net in pair["nets"]:
            ordered, report = checks.route_pieces(board, net)
            name = pair["name"] + "_" + net_label(net)
            grader.require("connectivity_" + name, report["ok"], report["detail"] or "one unbranched chain")
            if not report["ok"]:
                incomplete.append(net)
                continue
            grader.check("length_" + name, round(report["length"], 4),
                         hi=checks.MAX_LENGTH[pair["kind"]], unit="mm")
            samples, route_length = checks.route_samples(ordered)
            routes[pair["name"]][net] = {"ordered": ordered, "samples": samples, "route_length": route_length,
                                         "copper_length": report["length"], "primitives": report["primitives"]}
    return routes, incomplete


def grade_pair_geometry(grader, pair, legs):
    """Skew, coupled fraction (both legs) and minimum coupled edge gap; returns the per-leg profiles."""
    net_a, net_b = pair["nets"]
    skew = abs(legs[net_a]["copper_length"] - legs[net_b]["copper_length"])
    grader.check("skew_" + pair["name"], round(skew, 5), hi=checks.MAX_SKEW, unit="mm")
    profiles = {
        net_a: checks.leg_profile(legs[net_a]["samples"], checks.MateIndex(legs[net_b]["primitives"])),
        net_b: checks.leg_profile(legs[net_b]["samples"], checks.MateIndex(legs[net_a]["primitives"])),
    }
    geometry = checks.pair_geometry(profiles)
    grader.check("coupled_fraction_" + pair["name"], round(geometry["coupled_fraction"], 4),
                 lo=checks.MIN_COUPLED_FRACTION[pair["kind"]], unit="fraction")
    if geometry["min_edge_gap_coupled"] is None:
        grader.require("min_edge_gap_" + pair["name"], False, "no coupled section on which to measure edge gap")
    else:
        grader.check("min_edge_gap_" + pair["name"], round(geometry["min_edge_gap_coupled"], 4),
                     lo=checks.MIN_EDGE_GAP, unit="mm")
    return profiles, geometry


def grade_impedance(grader, solver, pair, legs, profiles):
    """Sustained Zdiff deviation outside the named escapes; odd-mode reported once as information."""
    total_lengths = {net: legs[net]["route_length"] for net in pair["nets"]}
    report = checks.impedance_report(solver, pair, profiles, total_lengths)
    worst = report["worst"]
    layers = sorted({row["layer"] for profile in profiles.values() for row in profile})
    detail = {}
    if worst is not None:
        # Odd-mode impedance is Zdiff / 2: reported once, for information, never graded separately.
        detail["worst_window_mean_zdiff_ohm"] = worst["worst_window_mean_zdiff_ohm"]
        detail["z_odd_ohm_info"] = round(worst["worst_window_mean_zdiff_ohm"] / 2.0, 3)
    detail.update({"window_mm": checks.IMPEDANCE_WINDOW_MM, "escape_cap_mm": checks.ESCAPE_CAP_MM,
                   "legs": report["legs"],
                   "cross_sections": {layer: solver.describe(layer) for layer in layers}})
    DIAGNOSTICS["impedance_" + pair["name"]] = round_floats(detail)
    if worst is None:
        grader.require("impedance_note_" + pair["name"], True,
                       "whole section is a named connector escape: reported, not graded; " + json.dumps(detail))
        return
    grader.check("impedance_diff_" + pair["name"], round(worst["worst_window_deviation_ohm"], 4),
                 hi=checks.ZDIFF_TOLERANCE_OHM, unit="ohm_dev")
    grader.require("impedance_detail_" + pair["name"], True, json.dumps(round_floats(detail)))


def grade_reference_planes(grader, plane_index, clearance_cap, board, pair, legs):
    """Reference-plane support of each leg on the refilled board, own via antipads exempt."""
    section_vias = [via for net in pair["nets"] for via in checks.net_vias(board, net)]
    via_antipads = checks.antipads(plane_index, section_vias, clearance_cap)
    for net in [net for net in pair["nets"] if net in legs]:
        support = checks.reference_support(plane_index, legs[net]["samples"], via_antipads)
        DIAGNOSTICS["reference_plane_" + net_label(net)] = support["bad_intervals"][:DETAIL_ROWS]
        grader.check("reference_plane_" + net_label(net), round(support["max_gap"], 4),
                     hi=checks.REFERENCE_MAX_GAP[pair["kind"]], unit="mm")
        if support["bad_intervals"]:
            grader.require("reference_plane_detail_" + net_label(net), True,
                           json.dumps(support["bad_intervals"][:DETAIL_ROWS]))


def grade_return_vias(grader, board):
    for net in checks.TARGET_NETS:
        result = checks.return_vias(board, net)
        if not result["count"]:
            grader.require("return_vias_" + net_label(net), True, "no vias on this net")
            continue
        detail = {"count": result["count"], "worst_mm": result["worst"],
                  "vias": [{"p": [round(v["p"][0], 4), round(v["p"][1], 4)],
                            "nearest_gnd_mm": None if v["nearest_gnd"] is None else round(v["nearest_gnd"], 4)}
                           for v in result["vias"]]}
        grader.require("return_vias_" + net_label(net), result["ok"], json.dumps(detail))
        if result["worst"] is not None:
            grader.check("return_via_distance_" + net_label(net), round(result["worst"], 4),
                         hi=checks.RETURN_VIA_MAX_DISTANCE, unit="mm")


def grade_si(grader, board, staged_path):
    """Every SI check on the refilled board; returns the nets without a complete path."""
    routes, incomplete = grade_connectivity(grader, board)
    solver = checks.FieldSolver(staged_path)
    plane_index = checks.PlaneIndex(board)
    clearance_cap = checks.zone_clearance_cap(board)
    for pair in checks.PAIRS:
        legs = routes[pair["name"]]
        if len(legs) != 2:
            grader.require("pair_geometry_" + pair["name"], False,
                           "both legs must be complete before pair geometry can be measured")
        else:
            profiles, _ = grade_pair_geometry(grader, pair, legs)
            grade_impedance(grader, solver, pair, legs, profiles)
        grade_reference_planes(grader, plane_index, clearance_cap, board, pair, legs)
    grade_return_vias(grader, board)
    return incomplete


# --- DRC and integrity ------------------------------------------------------------------------------------------------

def start_drc(staged_path):
    """kicad-cli DRC of the refilled, saved board in a background process."""
    report_path = os.path.join(os.path.dirname(staged_path), drc_baseline.REPORT_NAME)
    command = ["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--output", report_path,
               staged_path]
    return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True), report_path


def finish_drc(process, report_path):
    try:
        output, _ = process.communicate(timeout=drc_baseline.DRC_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        process.kill()
        return None, "kicad-cli DRC timed out after %d s" % drc_baseline.DRC_TIMEOUT_S
    if not os.path.exists(report_path):
        return None, "kicad-cli DRC produced no report: " + (output or "")[-drc_baseline.REPORT_TAIL_CHARS:]
    with open(report_path, encoding="utf-8") as handle:
        return json.load(handle), ""


def grade_drc(grader, report, log, baseline, incomplete_nets):
    if report is None:
        grader.require("drc", False, log)
        return
    result = drc_baseline.compare(report, baseline, checks.TARGET_NETS)
    DIAGNOSTICS["drc_new"] = [drc_baseline.summarise(e) for e in result["new"][:50]]
    grader.count("drc_new_violations", len(result["new"]), max=0)
    grader.require("drc_new_detail", not result["new"],
                   json.dumps({"count": len(result["new"]),
                               "by_type": sorted({entry.get("type") for entry in result["new"]}),
                               "entries": [drc_baseline.summarise(e) for e in result["new"][:DETAIL_ROWS]]}))
    unconnected = len(result["target_unconnected"]) + len(incomplete_nets)
    grader.count("drc_unconnected", unconnected, max=0)
    grader.require("drc_unconnected_detail", unconnected == 0,
                   json.dumps({"kicad_unconnected": [drc_baseline.summarise(e)
                                                     for e in result["target_unconnected"][:5]],
                               "nets_without_complete_path": incomplete_nets}))


def grade_integrity(grader, staged_path, digest):
    """Everything but the target nets' copper and zone fill must equal the starter, item for item."""
    submitted = board_integrity.digest(board_integrity.canonical_items(staged_path, set(checks.TARGET_NETS)))
    difference = board_integrity.compare(digest, submitted)
    DIAGNOSTICS["board_integrity"] = difference
    is_unchanged = difference["added_count"] == 0 and difference["removed_count"] == 0
    grader.require("board_integrity", is_unchanged,
                   "only the %d target nets' tracks, arcs and vias differ from the starter" % len(checks.TARGET_NETS) if is_unchanged
                   else json.dumps(difference))


def grade(grader, args):
    """The whole grade of one submitted board."""
    board_path = os.path.abspath(args.board or "")
    if not args.board or not os.path.exists(board_path):
        grader.require("board_file", False, "board not found: " + board_path)
        return
    is_own_work_dir = args.work is None
    work_dir = args.work or tempfile.mkdtemp(prefix="si_grade_")
    staged = drc_baseline.stage_board(board_path, LOCKED_PROJECT, LOCKED_RULES, os.path.join(work_dir, "drc"))
    baseline, digest = starter_baselines(work_dir)
    board = drc_baseline.load_and_refill(staged)
    drc_process, report_path = start_drc(staged)
    incomplete = grade_si(grader, board, staged)
    report, log = finish_drc(drc_process, report_path)
    grade_drc(grader, report, log, baseline, incomplete)
    grade_integrity(grader, staged, digest)
    grader.require("review_note", True,
                   "Judgement-only items (reported, never graded): via-stub back-drilling, plane-void "
                   "compensation, exact taper/arc aesthetics, AC-cap orientation, general routing elegance. "
                   "See REVIEW_RULES.md.")
    shutil.rmtree(work_dir if is_own_work_dir else os.path.join(work_dir, "drc"), ignore_errors=True)
    if args.json:
        passed = bool(grader.checks) and all(c["passed"] for c in grader.checks) and not grader.errors
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"passed": passed, "reward": 1.0 if passed else 0.0, "checks": grader.checks,
                       "margins": {c["name"]: c["margin"] for c in grader.checks if c.get("margin") is not None},
                       "errors": grader.errors, "diagnostics": DIAGNOSTICS}, handle, indent=1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--board")
    parser.add_argument("--work", default=None)
    parser.add_argument("--json", default=None)
    parser.add_argument("--build-baselines", default=None)
    args = parser.parse_args()
    if args.build_baselines:
        build_baselines(args.build_baselines)
        os._exit(0)
    # guard() turns an exception into a failed grade; finish() prints the protocol line and raises SystemExit.
    # pcbnew can hang in teardown on this board, so leave with os._exit after flushing.
    try:
        eelib.guard(lambda grader: grade(grader, args))
    except SystemExit:
        pass
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
