"""Grader-only routing-geometry measurements for the hs_route family.

This module is NOT installed in the worker image. It ships inside a task's hidden `oracle/` folder and is
imported by oracle_grade.py, so the solver never sees a ready-made checker for the rules in the prompt
(the "public checker" variant of the task also copies it into the workspace on purpose).
Pure geometry on straight track segments: length matching, spacing, reference-plane voids, bend angles.
"""
import math
import eelib
from eelib import kicad_board, kicad_pads

def _pt_seg(p, a, b):
    """Distance from point p to segment a-b."""
    ax, ay, bx, by, px, py = a[0], a[1], b[0], b[1], p[0], p[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def _seg_cross(a, b, c, d):
    o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = o(a, b, c), o(a, b, d), o(c, d, a), o(c, d, b)
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0) and o1 * o2 != 0 and o3 * o4 != 0


def seg_dist(a, b, c, d):
    """Minimum distance between centre-lines of segments a-b and c-d (0 if they cross)."""
    if _seg_cross(a, b, c, d):
        return 0.0
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def seg_rect_dist(a, b, rect):
    """Minimum distance between segment a-b and the axis-aligned rectangle [x0, y0, x1, y1] (0 if it
    touches or lies inside the rectangle)."""
    x0, y0, x1, y1 = min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return 0.0
    cs = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return min(seg_dist(a, b, cs[i], cs[(i + 1) % 4]) for i in range(4))


def route_report(board_path, nets, gap_other=None, gap_same=None, voids=(), void_margin=0.0, snap=1e-4):
    """Geometry report for the routed tracks of the named `nets` (list of net names) on a .kicad_pcb.

    Returns {"ok": bool, "error": str, "nets": {name: {...}}, "min_gap_other": {...}|None,
             "gap_other_violations": [...], "void_violations": [...], "length_spread": float|None}
    Per net:
      "n_segments", "length" (mm, sum of straight segment lengths), "widths" (sorted distinct widths),
      "layers" (sorted distinct layers), "n_vias",
      "simple_path": True iff the segments form ONE unbranched chain (every segment end meets exactly one
                     other segment end, except the two chain ends) — no stubs, forks, loops or gaps,
      "ends": the two chain end points [[x, y], [x, y]] (None unless simple_path),
      "ends_on_pads": True iff the two chain ends coincide (within 0.005 mm) with the centres of the
                      net's two pads,
      "max_angle_error_deg": largest deviation of any segment direction from a multiple of 45 degrees,
      "min_segment": shortest segment length,
      "min_joint_angle_deg": smallest interior angle between two segments that meet at a shared end point
                      (180 = straight on, 90 = right-angle bend, 0 = the track doubles back on itself);
                      None if the net has no joint,
      "min_gap_same": smallest EDGE-TO-EDGE distance between two segments of this net that do not share
                      an end point (None if fewer than 3 segments); "gap_same_violations" lists pairs
                      below `gap_same` as [i, j, gap] with i, j = segment order in the file for this net.
    Between nets (same layer only): "min_gap_other" = {"gap": mm, "nets": [a, b]} is the smallest
    edge-to-edge distance between tracks of two DIFFERENT listed nets; "gap_other_violations" lists
    [net_a, i, net_b, j, gap] for every pair below `gap_other`.
    "void_violations": [net, i, void_index, clearance] for every segment whose copper edge comes closer
    than `void_margin` to (or overlaps) one of the `voids` rectangles [x0, y0, x1, y1].
    "length_spread" = max - min of "length" over the listed nets.
    Edge-to-edge distance = centre-line distance minus half of each track width. Arc tracks are not
    measured; graders should reject boards where kicad_board()["arcs"] > 0."""
    out = {"ok": False, "error": "", "nets": {}, "min_gap_other": None, "gap_other_violations": [],
           "void_violations": [], "length_spread": None}
    b = kicad_board(board_path)
    if not b["ok"]:
        out["error"] = b["error"]
        return out
    try:
        pads = kicad_pads(board_path)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"[:300]
        return out
    key = lambda p: (round(p[0] / snap), round(p[1] / snap))
    segs = {n: [t for t in b["tracks"] if t["net"] == n] for n in nets}
    for n in nets:
        ts = segs[n]
        r = {"n_segments": len(ts), "length": round(sum(t["length"] for t in ts), 6),
             "widths": sorted({t["width"] for t in ts}), "layers": sorted({t["layer"] for t in ts}),
             "n_vias": sum(v["net"] == n for v in b["vias"]), "simple_path": False, "ends": None,
             "ends_on_pads": False, "max_angle_error_deg": None, "min_segment": None, "min_joint_angle_deg": None,
             "min_gap_same": None,
             "gap_same_violations": []}
        if ts:
            r["min_segment"] = round(min(t["length"] for t in ts), 6)
            errs = []
            for t in ts:
                if t["length"] > 0:
                    a = math.degrees(math.atan2(t["end"][1] - t["start"][1], t["end"][0] - t["start"][0])) % 45.0
                    errs.append(min(a, 45.0 - a))
                else:
                    errs.append(45.0)
            r["max_angle_error_deg"] = round(max(errs), 4)
            deg = {}
            for t in ts:
                for p in (t["start"], t["end"]):
                    deg.setdefault(key(p), []).append(p)
            ends = [v[0] for v in deg.values() if len(v) == 1]
            away = {}                                   # node -> unit vectors pointing away along each segment
            for t in ts:
                if t["length"] > 0:
                    ux, uy = (t["end"][0] - t["start"][0]) / t["length"], (t["end"][1] - t["start"][1]) / t["length"]
                    away.setdefault(key(t["start"]), []).append((ux, uy))
                    away.setdefault(key(t["end"]), []).append((-ux, -uy))
            angs = [math.degrees(math.acos(max(-1.0, min(1.0, v[i][0] * v[j][0] + v[i][1] * v[j][1]))))
                    for v in away.values() for i in range(len(v)) for j in range(i + 1, len(v))]
            r["min_joint_angle_deg"] = round(min(angs), 3) if angs else None
            if all(len(v) <= 2 for v in deg.values()) and len(ends) == 2 and len(deg) == len(ts) + 1 \
                    and all(t["length"] > 0 for t in ts):
                # a forest with n+1 nodes, n edges, max degree 2 and exactly two leaves is a single chain
                r["simple_path"], r["ends"] = True, ends
                pc = [p["at"] for p in pads if p["net"] == n]
                near = lambda e, c: abs(e[0] - c[0]) <= 0.005 and abs(e[1] - c[1]) <= 0.005
                r["ends_on_pads"] = len(pc) == 2 and ((near(ends[0], pc[0]) and near(ends[1], pc[1])) or
                                                     (near(ends[0], pc[1]) and near(ends[1], pc[0])))
            best = None
            for i in range(len(ts)):
                for j in range(i + 1, len(ts)):
                    ki, kj = {key(ts[i]["start"]), key(ts[i]["end"])}, {key(ts[j]["start"]), key(ts[j]["end"])}
                    if ki & kj or ts[i]["layer"] != ts[j]["layer"]:
                        continue
                    g = seg_dist(ts[i]["start"], ts[i]["end"], ts[j]["start"], ts[j]["end"]) - (ts[i]["width"] + ts[j]["width"]) / 2
                    best = g if best is None else min(best, g)
                    if gap_same is not None and g < gap_same - 1e-6:
                        r["gap_same_violations"].append([i, j, round(g, 4)])
            r["min_gap_same"] = None if best is None else round(best, 6)
            for i, t in enumerate(ts):
                for vi, rect in enumerate(voids):
                    c = seg_rect_dist(t["start"], t["end"], rect) - t["width"] / 2
                    if c < void_margin - 1e-6:
                        out["void_violations"].append([n, i, vi, round(c, 4)])
        out["nets"][n] = r
    best = None
    for ia, na in enumerate(nets):
        for nb in nets[ia + 1:]:
            for i, s in enumerate(segs[na]):
                for j, t in enumerate(segs[nb]):
                    if s["layer"] != t["layer"]:
                        continue
                    g = seg_dist(s["start"], s["end"], t["start"], t["end"]) - (s["width"] + t["width"]) / 2
                    if best is None or g < best["gap"]:
                        best = {"gap": round(g, 6), "nets": [na, nb]}
                    if gap_other is not None and g < gap_other - 1e-6:
                        out["gap_other_violations"].append([na, i, nb, j, round(g, 4)])
    out["min_gap_other"] = best
    ls = [out["nets"][n]["length"] for n in nets if out["nets"][n]["n_segments"]]
    if len(ls) == len(nets) and ls:
        out["length_spread"] = round(max(ls) - min(ls), 6)
    out["ok"] = True
    return out
