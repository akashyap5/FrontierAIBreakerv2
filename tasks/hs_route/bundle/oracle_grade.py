import json, os, sys, eelib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "oracle"))
import hs_geom
RULES = os.path.join(HERE, "oracle", "board.kicad_dru")
ORIG = os.path.join(HERE, "oracle", "board_original.kicad_pcb")
C = json.load(open(os.path.join(HERE, "oracle", "constraints.json")))
NETS = C["signal_nets"]


def main(g):
    f = os.path.join(os.path.abspath(sys.argv[1]), "board.kicad_pcb")
    if not g.require("file_exists", os.path.isfile(f), "board.kicad_pcb missing"):
        return
    new, old = eelib.kicad_board(f), eelib.kicad_board(ORIG)
    g.require("board_parses", new["ok"], new["error"])
    g.require("footprints_unchanged", new["footprints"] == old["footprints"], "parts or pads were moved, edited or removed")
    g.require("nets_unchanged", new["nets"] == old["nets"], "net list was edited")
    g.require("outline_unchanged", new["outline"] == old["outline"], "board outline was edited")
    g.require("only_signal_tracks_on_f_cu", bool(new["tracks"]) and all(t["layer"] == "F.Cu" and t["net"] in NETS for t in new["tracks"])
              and not new["vias"] and not new["zones"] and not new["arcs"],
              "only straight F.Cu track segments on the five signal nets are allowed (no vias, zones or arcs)")
    if any(not c["passed"] for c in g.checks):
        return
    drc = eelib.kicad_drc(f, RULES)
    if not g.require("drc_ran", drc["ok"], drc["error"]):
        return
    g.count("drc_errors", drc["n_errors"], max=0)
    g.count("unconnected_nets", drc["n_unconnected"], max=0)
    rep = hs_geom.route_report(f, NETS, gap_other=C["min_gap_other_net_mm"], gap_same=C["min_gap_same_net_mm"],
                             voids=C["plane_voids"], void_margin=C["void_margin_mm"])
    if not g.require("geometry_report", rep["ok"], rep["error"]):
        return
    R = rep["nets"]
    bad = [n for n in NETS if not (R[n]["simple_path"] and R[n]["ends_on_pads"])]
    g.require("each_net_is_one_chain_pad_to_pad", not bad, f"not a single unbranched pad-centre to pad-centre chain: {bad}")
    bad = [n for n in NETS if R[n]["widths"] != [C["track_width_mm"]]]
    g.require("track_width_exact", not bad, f"track width must be exactly {C['track_width_mm']} mm: {bad}")
    bad = [n for n in NETS if R[n]["max_angle_error_deg"] is None or R[n]["max_angle_error_deg"] > 0.05]
    g.require("angles_multiple_of_45deg", not bad, f"segments not at a multiple of 45 degrees: {bad}")
    bad = [n for n in NETS if R[n]["min_joint_angle_deg"] is not None and R[n]["min_joint_angle_deg"] < 89.9]
    g.require("no_bend_sharper_than_90deg", not bad, f"a track folds back or bends more sharply than a right angle: {bad}")
    g.count("gap_other_net_violations", len(rep["gap_other_violations"]), max=0)
    g.count("gap_same_net_violations", sum(len(R[n]["gap_same_violations"]) for n in NETS), max=0)
    g.count("plane_void_violations", len(rep["void_violations"]), max=0)
    if rep["length_spread"] is None:
        g.require("all_nets_routed", False, "at least one signal net has no track")
        return
    g.check("length_spread_mm", rep["length_spread"], hi=C["length_match_mm"], unit="mm")
    g.check("length_headroom_mm", round(C["max_length_mm"] - max(R[n]["length"] for n in NETS), 6), lo=0.0, unit="mm")


eelib.guard(main)
