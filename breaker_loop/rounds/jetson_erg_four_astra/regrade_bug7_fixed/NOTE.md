# Regrade with grader bug #7 fixed (12-13)

Bug #7: in `si_checks.build_graph`, a track or arc end attached to a pad if it lay within (its own width/2 + 0.02)
of the pad edge, so a narrow arc and a wide track ending at the same point could be split: one snapped to the pad,
the other left dangling ("pad unconnected; junction degree 1"), although KiCad reports the copper connected.
Fix: every endpoint uses the widest copper width meeting at that joint (`widest_at_joint`), so all pieces of one
joint resolve to the same node. Patched in `tasks/_ergo_night/jetson_erg_four_lane_fixed` and `..._repair`.

Result on Astra 6.3 xhigh's board: no connectivity fails (was 9 nets). Still FAIL: all four lanes fail In3
impedance (pointwise and mean) and skew; lanes 0-2 fail In3 pair spacing. 44 of 188 checks fail.
The starter still fails (connectivity, pair geometry).

# Bug #8 (lengths), fixed the same night

`total_routed_length` summed the pieces left in the connectivity graph. That graph drops any piece whose two ends
both snap to one pad or via, so the two legs of a pair lost different amounts of copper near their pads (1.79 vs
1.87 mm on Astra #2's TX0) and the grader reported skews of 0.08-0.47 mm on pairs whose copper is identical.
Fix: length is measured on the net's own copper, clipped exactly at the end-pad and via-land edges, plus barrels.

Regrade of this board (`grade_bug7_bug8_fixed.json`): every skew check passes (worst 0.009 mm). Still FAIL on
In3 impedance on all four lanes (worst sections 14-16% high, neck-downs) and In3 pair spacing on all four lanes (7 of 8 nets): 30 of 188 checks.
Fable xhigh's first board, same regrade: still fails real skew (M.2 TX0 0.041 mm on ~1 mm), impedance, spacing.
