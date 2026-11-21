#!/usr/bin/env python3
"""Public self-check: prints the KiCad DRC result and the routing-geometry report for board.kicad_pcb.
The grader measures the same quantities with the same helpers (eelib.kicad_drc, eelib.route_report)."""
import json, eelib

C = json.load(open("constraints.json"))
drc = eelib.kicad_drc("board.kicad_pcb", "board.kicad_dru")
print("DRC ran:", drc["ok"], drc["error"])
print("DRC errors:", drc["n_errors"], " unconnected nets:", drc["n_unconnected"])
for v in drc["violations"] + drc["unconnected"]:
    if v["severity"] == "error":
        print("  ", v["type"], "-", v["description"], v["items"])
rep = eelib.route_report("board.kicad_pcb", C["signal_nets"], gap_other=C["min_gap_other_net_mm"],
                         gap_same=C["min_gap_same_net_mm"], voids=C["plane_voids"], void_margin=C["void_margin_mm"])
print("report ok:", rep["ok"], rep["error"])
for n, r in rep["nets"].items():
    print(f"{n:4s} length={r['length']:.4f} mm  segments={r['n_segments']}  widths={r['widths']}  layers={r['layers']}  "
          f"single_chain={r['simple_path']}  ends_on_pads={r['ends_on_pads']}  max_angle_error_deg={r['max_angle_error_deg']}  min_joint_angle_deg={r['min_joint_angle_deg']}  "
          f"min_gap_same={r['min_gap_same']}  same_net_violations={r['gap_same_violations']}")
print("length_spread_mm:", rep["length_spread"], "(limit", C["length_match_mm"], ")")
print("min_gap_other:", rep["min_gap_other"], " violations:", rep["gap_other_violations"])
print("plane-void violations:", rep["void_violations"])
