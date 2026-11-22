"""Hand-authored seed task: length-matched high-speed bus routed across a split-plane bridge.

  python3 tasks/hs_route/build.py            # writes tasks/hs_route/bundle/

The board, rules, reference route and trivial baselines are all derived from the constants below, so the
reference is correct by construction and the task can later be varied by changing P (the embryo of a
scripted variant generator). Geometry is in mm, y grows downward (KiCad convention).
"""
import json, math, os, shutil, sys

# Variant switch. Default: NO ready-made checker — the solver gets the rules in words plus KiCad's own DRC and
# must build its own verification. `python3 build.py --public-checker` also ships check.py + hs_geom.py.
PUBLIC_CHECKER = "--public-checker" in sys.argv

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "bundle")
R2 = math.sqrt(2.0)

P = dict(
    board=(50.0, 30.0),
    nets=["D0", "D1", "CLK", "D2", "D3"],          # top to bottom at both ends (no crossings needed)
    u1_x=5.0, u1_y0=11.0, u1_pitch=1.0,            # driver pads
    j1_x=45.0, j1_y0=7.0, j1_pitch=4.0,            # connector pads
    width=0.2, gap_other=0.4, gap_same=0.4,
    moat_x=(23.0, 25.0), bridge_y=(13.3, 16.7), void_margin=0.2,
    hole=(38.0, 13.0, 2.2),                        # x, y, diameter of the mounting hole
    match=0.10, cap=44.6,
)
N = len(P["nets"])
PITCH = P["width"] + P["gap_other"]
BUS_Y0 = 13.8                                      # y of the top track where the bus crosses the bridge
XA, X_AFTER = 12.0, 26.0                           # left bend start; x where the bus has cleared the moat
XC = [27.0, 27.6, 0.0, 27.6, 27.0]                 # right-hand fan-out bend start per net


def base_route(i):
    """Shortest sensible route of net i: pad -> 45 deg down to the bus -> bridge -> 45 deg fan-out -> pad."""
    ys, yb, ye = P["u1_y0"] + i * P["u1_pitch"], BUS_Y0 + i * PITCH, P["j1_y0"] + i * P["j1_pitch"]
    pts = [(P["u1_x"], ys), (XA, ys), (XA + (yb - ys), yb)]
    dy = ye - yb
    if abs(dy) > 1e-9:
        pts += [(XC[i], yb), (XC[i] + abs(dy), ye)]
    pts.append((P["j1_x"], ye))
    return pts


def plen(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def add_bump(pts, extra, x0, direction, c=0.8):
    """Insert a rectangular detour of total extra length `extra` into the final horizontal run."""
    a = extra / 2.0
    (xs, y), end = pts[-2], pts[-1]
    assert xs < x0 and x0 + c < end[0] and a >= 0.6
    return pts[:-1] + [(x0, y), (x0, y + direction * a), (x0 + c, y + direction * a), (x0 + c, y), end]


def add_stair(pts, extra):
    """Replace the tail of the final 45 deg diagonal by a horizontal + vertical step of side d:
    adds (2 - sqrt2) * d of length — the way to add less than one full detour."""
    d = extra / (2.0 - R2)
    (x1, y1), (x2, y2) = pts[-3], pts[-2]
    s = 1.0 if y2 > y1 else -1.0
    assert 0.6 <= d < abs(y2 - y1) - 0.6
    return pts[:-2] + [(x2 - d, y2 - s * d), (x2, y2 - s * d), (x2, y2), pts[-1]]


def reference_routes():
    base = [base_route(i) for i in range(N)]
    target = max(plen(b) for b in base)
    out = []
    for i, b in enumerate(base):
        extra = target - plen(b)
        if extra < 1e-6:
            out.append(b)
        elif extra >= 1.2:
            out.append(add_bump(b, extra, 41.0, -1 if i == 1 else 1))
        else:
            out.append(add_stair(b, extra))
    return base, out, target


def fmt(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def segments(routes):
    lines = []
    for i, pts in enumerate(routes):
        q = [(fmt(x), fmt(y)) for x, y in pts]
        for a, b in zip(q, q[1:]):
            lines.append(f'  (segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {fmt(P["width"])}) (layer "F.Cu") (net {i + 1}))')
    return lines


def board(routes=None):
    W, H = P["board"]
    txt = lambda ref, val: (f'    (fp_text reference "{ref}" (at 0 -2.2) (layer "F.SilkS") (effects (font (size 0.8 0.8) (thickness 0.12))))\n'
                            f'    (fp_text value "{val}" (at 0 2.2) (layer "F.Fab") (effects (font (size 0.8 0.8) (thickness 0.12))))')
    L = ['(kicad_pcb (version 20221018) (generator "pcbnew")', '  (general (thickness 1.6))', '  (paper "A4")', '  (layers',
         '    (0 "F.Cu" signal)', '    (31 "B.Cu" signal)', '    (36 "B.SilkS" user)', '    (37 "F.SilkS" user)',
         '    (38 "B.Mask" user)', '    (39 "F.Mask" user)', '    (40 "Dwgs.User" user)', '    (44 "Edge.Cuts" user)',
         '    (49 "F.Fab" user)', '  )', '  (setup (pad_to_mask_clearance 0))', '  (net 0 "")']
    L += [f'  (net {i + 1} "{n}")' for i, n in enumerate(P["nets"])]
    L.append(f'  (gr_rect (start 0 0) (end {fmt(W)} {fmt(H)}) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts"))')
    for x0, y0, x1, y1 in voids():      # drawn for the human reader only; the rule lives in constraints.json
        L.append(f'  (gr_rect (start {fmt(x0)} {fmt(y0)}) (end {fmt(x1)} {fmt(y1)}) (stroke (width 0.1) (type default)) (fill none) (layer "Dwgs.User"))')
    cy = P["u1_y0"] + (N - 1) * P["u1_pitch"] / 2
    L.append(f'  (footprint "U1_driver" (layer "F.Cu") (at {fmt(P["u1_x"])} {fmt(cy)})')
    L.append(txt("U1", "DRV").replace("0 -2.2", "0 -3.4").replace("0 2.2", "0 3.4"))
    for i, n in enumerate(P["nets"]):
        L.append(f'    (pad "{i + 1}" smd rect (at 0 {fmt(P["u1_y0"] + i * P["u1_pitch"] - cy)}) (size 1.2 0.5) (layers "F.Cu" "F.Mask") (net {i + 1} "{n}"))')
    L[-1] += ")"
    cy = P["j1_y0"] + (N - 1) * P["j1_pitch"] / 2
    L.append(f'  (footprint "J1_connector" (layer "F.Cu") (at {fmt(P["j1_x"])} {fmt(cy)})')
    L.append(txt("J1", "CONN").replace("0 -2.2", "0 -9.6").replace("0 2.2", "0 9.6"))
    for i, n in enumerate(P["nets"]):
        L.append(f'    (pad "{i + 1}" smd rect (at 0 {fmt(P["j1_y0"] + i * P["j1_pitch"] - cy)}) (size 1.2 1) (layers "F.Cu" "F.Mask") (net {i + 1} "{n}"))')
    L[-1] += ")"
    hx, hy, hd = P["hole"]
    L.append(f'  (footprint "MountingHole" (layer "F.Cu") (at {fmt(hx)} {fmt(hy)})')
    L.append(txt("H1", "MH"))
    L.append(f'    (pad "" np_thru_hole circle (at 0 0) (size {fmt(hd)} {fmt(hd)}) (drill {fmt(hd)}) (layers "*.Cu" "*.Mask")))')
    if routes:
        L += segments(routes)
    L.append(")")
    return "\n".join(L) + "\n"


def voids():
    (x0, x1), (b0, b1), H = P["moat_x"], P["bridge_y"], P["board"][1]
    return [[x0, 0.0, x1, b0], [x0, b1, x1, H]]


RULES = """(version 1)
(rule "min_clearance" (constraint clearance (min 0.2mm)))
(rule "signal_width" (constraint track_width (min 0.2mm) (max 0.2mm)))
(rule "hole_clearance" (constraint hole_clearance (min 0.3mm)))
(rule "edge_clearance" (constraint edge_clearance (min 0.5mm)))
"""

CHECK = '''#!/usr/bin/env python3
"""Public self-check: prints the KiCad DRC result and the routing-geometry report for board.kicad_pcb.
The grader measures the same quantities with the same helpers (eelib.kicad_drc, hs_geom.route_report)."""
import json, eelib, hs_geom

C = json.load(open("constraints.json"))
drc = eelib.kicad_drc("board.kicad_pcb", "board.kicad_dru")
print("DRC ran:", drc["ok"], drc["error"])
print("DRC errors:", drc["n_errors"], " unconnected nets:", drc["n_unconnected"])
for v in drc["violations"] + drc["unconnected"]:
    if v["severity"] == "error":
        print("  ", v["type"], "-", v["description"], v["items"])
rep = hs_geom.route_report("board.kicad_pcb", C["signal_nets"], gap_other=C["min_gap_other_net_mm"],
                         gap_same=C["min_gap_same_net_mm"], voids=C["plane_voids"], void_margin=C["void_margin_mm"])
print("report ok:", rep["ok"], rep["error"])
for n, r in rep["nets"].items():
    print(f"{n:4s} length={r['length']:.4f} mm  segments={r['n_segments']}  widths={r['widths']}  layers={r['layers']}  "
          f"single_chain={r['simple_path']}  ends_on_pads={r['ends_on_pads']}  max_angle_error_deg={r['max_angle_error_deg']}  min_joint_angle_deg={r['min_joint_angle_deg']}  "
          f"min_gap_same={r['min_gap_same']}  same_net_violations={r['gap_same_violations']}")
print("length_spread_mm:", rep["length_spread"], "(limit", C["length_match_mm"], ")")
print("min_gap_other:", rep["min_gap_other"], " violations:", rep["gap_other_violations"])
print("plane-void violations:", rep["void_violations"])
'''

GRADER = '''import json, os, sys, eelib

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
'''


CHECK_PUBLIC = """## How to check your work
```
python3 check.py
```
prints the DRC result and, per net, the measured length, chain/pad status, angle error and every spacing or
plane-void violation, using the same helpers as the grader (`eelib.kicad_drc`, `hs_geom.route_report`;
`python3 -c "import hs_geom; help(hs_geom.route_report)"` documents every field).
"""

CHECK_PRIVATE = """## How to check your work
KiCad's design-rule check is available for rule 4:
```
kicad-cli pcb drc --format json --severity-all --units mm --output drc.json board.kicad_pcb
```
(`board.kicad_dru` next to the board is applied automatically; `eelib.kicad_drc("board.kicad_pcb", "board.kicad_dru")`
wraps the same command and returns the violations as a dict.) **No checker is provided for rules 5-11.** The
grader measures them exactly as defined above, so verify them yourself before you submit.
"""


def prompt(c):
    v = c["plane_voids"]
    check_section = CHECK_PUBLIC if PUBLIC_CHECKER else CHECK_PRIVATE
    return f"""# Length-matched bus across a split-plane bridge (high-speed PCB routing)

A 5-bit source-synchronous bus (`D0`, `D1`, `CLK`, `D2`, `D3`) must be routed on the top copper layer of
`board.kicad_pcb` from the driver **U1** (left) to the connector **J1** (right). The board is
{fmt(P['board'][0])} mm x {fmt(P['board'][1])} mm; coordinates are millimetres, x to the right, y downward. Nothing is routed yet.

The layer under the signals is a ground plane that is **split by a moat** running top to bottom at
x = {fmt(v[0][0])}..{fmt(v[0][2])} mm. The two halves are joined only by a **bridge** at y = {fmt(v[0][3])}..{fmt(v[1][1])} mm.
A high-speed signal must keep an unbroken return path, so every signal has to cross the moat over the
bridge. The moat is listed in `constraints.json` as two forbidden rectangles `plane_voids`
(`[x0, y0, x1, y1]`) and is drawn on layer `Dwgs.User` for reference.

## Your deliverable
Edit **`board.kicad_pcb`**: add `(segment ...)` tracks so that each of the five nets is connected from its
U1 pad to its J1 pad. This is the only file that is graded.

## Rules (all are checked; every number is also in `constraints.json`)
1. **Do not change** footprints, pads, the net list or the board outline.
2. Only **straight track segments on `F.Cu`** belonging to the five signal nets. No vias, no zones, no arc
   tracks, no other layers.
3. **Track width exactly {fmt(c['track_width_mm'])} mm** (controlled impedance).
4. **KiCad DRC clean** under `board.kicad_dru`: zero errors and zero unconnected nets (warnings are
   ignored). The rule file enforces 0.2 mm copper clearance, 0.3 mm clearance to the mounting hole **H1**
   and 0.5 mm to the board edge.
5. **One unbranched chain per net**: the segments of a net form a single path whose two ends are exactly on
   the centres of its two pads (within 0.005 mm). Consecutive segments must share end points exactly. No
   stubs, forks or loops.
6. **Every segment runs at a multiple of 45 degrees** (horizontal, vertical or diagonal), and **no bend is
   sharper than a right angle**: where two segments meet, the interior angle between them must be at least
   90 degrees (a track may not fold back on itself).
7. **Crosstalk spacing**: the edge-to-edge distance between tracks of two *different* signal nets must be at
   least **{fmt(c['min_gap_other_net_mm'])} mm** everywhere.
8. **Meander spacing**: two segments of the *same* net that do not share an end point must be at least
   **{fmt(c['min_gap_same_net_mm'])} mm** apart edge to edge. (So a jog, chamfer or detour leg shorter than {fmt(c['min_gap_same_net_mm'] + c['track_width_mm'])} mm
   between two other segments is not allowed.)
9. **Return path**: no track copper may come closer than **{fmt(c['void_margin_mm'])} mm** to either `plane_voids` rectangle
   (edge of copper to edge of rectangle).
10. **Length matching**: the routed length of a net is the sum of its segment lengths. The longest and the
    shortest of the five nets may differ by at most **{fmt(c['length_match_mm'])} mm**.
11. **Length budget**: no net may be longer than **{fmt(c['max_length_mm'])} mm**.

Edge-to-edge distance means centre-line distance minus half of each track width.

{check_section}
## Board file notes
- A track is `(segment (start X Y) (end X Y) (width 0.2) (layer "F.Cu") (net N))` placed before the final
  `)` of the file; `N` is the net number from the `(net N "NAME")` lines near the top.
- Pad centres are the footprint position plus the pad offset; `python3 -c "import eelib; print(eelib.kicad_pads('board.kicad_pcb'))"`
  lists them in absolute coordinates.
"""


def main():
    base, ref, target = reference_routes()
    c = {"signal_nets": P["nets"], "track_width_mm": P["width"], "min_gap_other_net_mm": P["gap_other"],
         "min_gap_same_net_mm": P["gap_same"], "plane_voids": voids(), "void_margin_mm": P["void_margin"],
         "length_match_mm": P["match"], "max_length_mm": P["cap"]}
    cj = json.dumps(c, indent=2) + "\n"
    direct = [[b[0], b[-1]] for b in base]                       # straight pad-to-pad lines (cross the moat)
    files = {
        "task_prompt.md": prompt(c),
        "meta.json": json.dumps({
            "title": "Route a length-matched 5-bit bus across a split-plane bridge",
            "domain": "pcb", "lever_ids": ["hs_bus_length_match_plane_bridge"],
            "summary": "Five high-speed nets must be routed on one layer from a driver to a connector, crossing a ground-plane "
                       "moat only over its bridge, with crosstalk and meander spacing, 45-degree routing, a 0.1 mm length match "
                       "and a tight total-length budget.",
            "sanity_cmd": "python3 check.py" if PUBLIC_CHECKER else
                          "kicad-cli pcb drc --format json --severity-all --output /tmp/drc.json board.kicad_pcb",
            "variant": "public_checker" if PUBLIC_CHECKER else "no_checker", "submission_files": ["board.kicad_pcb"],
            "parameters": {k: v for k, v in P.items()}}, indent=2) + "\n",
        "workspace/board.kicad_pcb": board(), "workspace/board.kicad_dru": RULES, "workspace/constraints.json": cj,
        "oracle/hs_geom.py": open(os.path.join(HERE, "hs_geom.py")).read(),
        "oracle/board_original.kicad_pcb": board(), "oracle/board.kicad_dru": RULES, "oracle/constraints.json": cj,
        "oracle_grade.py": GRADER,
        "reference_solution/board.kicad_pcb": board(ref),
        "trivial_baselines/shortest_routes_unmatched/board.kicad_pcb": board(base),
        "trivial_baselines/straight_lines/board.kicad_pcb": board(direct),
    }
    if PUBLIC_CHECKER:
        files["workspace/check.py"] = CHECK
        files["workspace/hs_geom.py"] = files["oracle/hs_geom.py"]
    shutil.rmtree(OUT, ignore_errors=True)
    for rel, text in files.items():
        p = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    print("target length", round(target, 4), "| base lengths", [round(plen(b), 3) for b in base],
          "| reference lengths", [round(plen(r), 4) for r in ref])


if __name__ == "__main__":
    main()
