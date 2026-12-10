"""Judge's control: a fully coupled pair that routes AROUND the via block (below y=16), never entering a channel."""
import json, math, os, sys
ROOT = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, ROOT)
import board_gen as B, geometry as G, build
PITCH = G.COUPLED_CENTRE_PITCH
X_LEFT_P, Y_BOTTOM_P, X_RIGHT_P = 7.0, 16.8, 13.0

def centre_paths():
    p_pts = [(6, 11), (X_LEFT_P, 12), (X_LEFT_P, Y_BOTTOM_P - 0.5), (X_LEFT_P + 0.5, Y_BOTTOM_P),
             (X_RIGHT_P - 0.5, Y_BOTTOM_P), (X_RIGHT_P, Y_BOTTOM_P - 0.5), (X_RIGHT_P, 12 - PITCH / 2 + 0.5),
             (X_RIGHT_P + 0.5, 12 - PITCH / 2), (25.0, 12 - PITCH / 2), (26.0, 11.5), (27, 11.5)]
    xl, yb, xr, b = X_LEFT_P - PITCH, Y_BOTTOM_P + PITCH, X_RIGHT_P + PITCH, 0.5 + 0.217
    n_pts = [(6, 13), (xl, 13 + (xl - 6)), (xl, yb - b), (xl + b, yb), (xr - b, yb), (xr, yb - b),
             (xr, 12 + PITCH / 2 + 0.5 - 0.217), (xr + 0.5 - 0.217, 12 + PITCH / 2), (25.0, 12 + PITCH / 2),
             (26.0, 12.5), (27, 12.5)]
    return [p_pts, n_pts]

def length(path): return sum(math.dist(a, b) for a, b in zip(path, path[1:]))

def matched_paths():
    paths = centre_paths(); lengths = [length(p) for p in paths]
    short = 0 if lengths[0] < lengths[1] else 1; p = paths[short]
    lane = p[-3][1]; sign = -1 if short == 0 else 1
    head = p[:-3]; tail = p[-3:]
    def bump(off):
        pts = []
        for x0 in (15.0, 19.0):   # two 45-degree bumps of 3 mm each on the shorter (outer) leg
            pts += [(x0, lane), (x0 + off, lane + sign * off), (x0 + 3.0 - off, lane + sign * off), (x0 + 3.0, lane)]
        return head + pts + tail
    lo, hi = 0.0, 1.45
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if length(bump(mid)) < max(lengths) else (lo, mid)
    paths[short] = bump((lo + hi) / 2)
    return paths

def around_board():
    board = B.Board()
    for net, path in zip(G.TARGET_NETS, matched_paths()):
        board.polyline(net, G.SIGNAL_ROUTING_LAYER, G.COUPLED_WIDTH, B.dedupe(path))
    return board

if __name__ == "__main__":
    build.write_bundle()
    d = build.BUNDLE + "/controls/judge_go_around"; os.makedirs(d)
    open(d + "/board.kicad_pcb", "w").write(B.board_text(around_board()))
    build.CONTROLS["judge_go_around"] = "?"
    results = build.grade_all()
    os.makedirs("out", exist_ok=True)
    json.dump(results, open("out/grades.json", "w"), indent=1)
    for name, r in [(k, v) for k, v in results.items() if k == "judge_go_around"]:
        print(name, r["passed"], [(c["name"], c.get("value")) for c in r["checks"] if not c["passed"] or c.get("value") is not None])
