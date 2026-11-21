"""Adversarial boards for the hs_route grader: each file name starts with ok_ (must PASS) or bad_ (must FAIL)."""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build as B
D = os.path.join(B.HERE, "cases")
base, ref, target = B.reference_routes()
N, R2 = B.N, B.R2
def save(name, routes=None, text=None):
    open(os.path.join(D, name + ".kicad_pcb"), "w").write(text if text is not None else B.board(routes))
refb = B.board(ref)
seg = lambda a, b, net, w="0.2", layer="F.Cu": f'  (segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {w}) (layer "{layer}") (net {net}))\n'
tail = lambda extra: refb[:refb.rstrip().rfind(")")] + extra + ")\n"

# --- valid alternatives -------------------------------------------------------------------------
alt = []
for i, b in enumerate(base):                       # everyone 0.4 mm longer than the minimum, different shapes
    extra = target + 0.4 - B.plen(b)
    alt.append(B.add_stair(b, extra) if (extra < 1.2 or i == 4) and i != 2 else B.add_bump(b, extra, 36.0 if i != 1 else 42.0, 1 if i != 1 else -1, c=1.0))
save("ok_alt_plus0p4", alt)
r = [list(x) for x in ref]; r[2] = B.add_bump(base[2], target - 0.09 - B.plen(base[2]), 41.0, 1)
save("ok_spread_0p09", r)
# --- must fail ----------------------------------------------------------------------------------
r = [list(x) for x in ref]; r[2] = B.add_bump(base[2], target - 0.13 - B.plen(base[2]), 41.0, 1)
save("bad_spread_0p13", r)
save("bad_over_budget", [B.add_bump(a, 1.3, 43.0, 1, c=0.8) if i == 0 else B.add_bump(a, 1.3, 43.0, 1) for i, a in enumerate(ref)])
save("bad_width_0p25", text=refb.replace("(width 0.2) (layer \"F.Cu\") (net 3)", "(width 0.25) (layer \"F.Cu\") (net 3)"))
save("bad_stub", text=tail(seg((30, 15), (30, 15.8), 3)))
save("bad_overshoot_pad", text=tail("").replace("(end 45 7) (width", "(end 46 7) (width", 1) if False else
     B.board([ref[0][:-1] + [(46.0, 7.0), (45.0, 7.0)]] + ref[1:]))          # runs past the pad and folds back
z = list(base[2][:-1]); x = 30.0                                                # tight 0.3 mm zig-zag to fake length
while B.plen(z + [base[2][-1]]) < target - 0.3:
    z += [(x, 15.0), (x, 15.3), (x + 0.3, 15.3), (x + 0.3, 15.0)]; x += 0.6
save("bad_tight_zigzag", [ref[0], ref[1], z + [base[2][-1]], ref[3], ref[4]])
r = [list(x) for x in ref]; r[1] = B.add_bump(base[1], target - B.plen(base[1]), 37.6, 1)   # detour into the mounting hole
save("bad_through_hole", r)
off = []                                                                        # crosses the moat above the bridge
for i, b in enumerate(ref):
    off.append([(x, y - 2.0) if 14.0 < x < 26.5 else (x, y) for x, y in b] if False else b)
d0 = [(5.0, 11.0), (20.0, 11.0), (27.0, 11.0), (31.0, 7.0), (45.0, 7.0)]
save("bad_off_bridge", [d0] + ref[1:])
save("bad_acute_angle", [ref[0], ref[1], [(5, 13), (12, 13), (14, 15), (30, 15), (32, 13), (30, 13), (32, 15), (45, 15)], ref[3], ref[4]])
save("bad_30deg", [[(5, 11), (12, 11), (14.8, 13.8), (26, 13.8), (27, 13.8), (38.778, 7), (45, 7)]] + ref[1:])
save("bad_end_off_centre", [ref[0][:-1] + [(44.6, 7.0)]] + ref[1:])
save("bad_broken_joint", [[ref[0][0], ref[0][1]], ] and ref, None) if False else None
t = refb.replace("(start 5 11) (end 12 11)", "(start 5 11) (end 11.98 11)", 1)
save("bad_gap_in_chain", text=t)
save("bad_duplicate_segment", text=tail(seg((5, 13), (12, 13), 3)))
save("bad_via", text=tail('  (via (at 30 15) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 3))\n'))
save("bad_arc", text=tail('  (arc (start 30 20) (mid 31 21) (end 32 20) (width 0.2) (layer "F.Cu") (net 3))\n'))
save("bad_b_cu", text=refb.replace('(layer "F.Cu") (net 5))', '(layer "B.Cu") (net 5))'))
save("bad_moved_connector", text=refb.replace('(footprint "J1_connector" (layer "F.Cu") (at 45 15)', '(footprint "J1_connector" (layer "F.Cu") (at 45 15.02)'))
save("bad_pad_resized", text=refb.replace("(size 1.2 1)", "(size 3 1)", 1))
save("bad_extra_net", text=refb.replace('(net 5 "D3")', '(net 5 "D3")\n  (net 6 "X")', 1))
save("bad_truncated", text=refb[: len(refb) // 2])
save("bad_empty", text="")
P0 = B.PITCH; B.PITCH = 0.55; B.BUS_Y0 = 13.9                                    # bus squeezed to 0.35 mm gaps
sq = [B.base_route(i) for i in range(N)]; tq = max(B.plen(b) for b in sq)
sqr = [b if tq - B.plen(b) < 1e-6 else (B.add_bump(b, tq - B.plen(b), 41.0, -1 if i == 1 else 1) if tq - B.plen(b) >= 1.2 else B.add_stair(b, tq - B.plen(b))) for i, b in enumerate(sq)]
B.PITCH = P0; B.BUS_Y0 = 13.8
save("bad_gap_0p35", sqr)
low = [[(x, y + 0.5) if 14.5 < x < 26.5 else (x, y) for x, y in b] for b in ref]   # bus pushed onto the bridge edge
save("bad_bridge_margin", low)
print(len(os.listdir(D)), "cases")
