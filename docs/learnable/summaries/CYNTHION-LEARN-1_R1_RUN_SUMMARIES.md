## R1-A1
- **Outcome:** PASS; stop `submitted`; 48 replies; cost $1.13. Round log notes a resume at turn 36 when OpenRouter credits ran out.
- **Grader verdict (four smallest relative margins):**

| min_edge_gap_fs | 0.127 | lo 0.1 | True |
|---|---|---|---|
| coupled_fraction_fs | 0.8912 | lo 0.8 | True |
| impedance_diff_error_fs_B.Cu | 10.2713 | hi 13.5 | True |
| impedance_se_error_fs_B.Cu | 13.9432 | hi 20.0 | True |

- **Approach:** Turns 1-8: inspected fixed copper, open ends (D+ 141.079606,86.9 to 149.172606,86.387; D- 140.990394,86.63 to 149.067394,86.133), In4.Cu GND reference, obstacles and coupled-microstrip formulas. Turn 10: saved a straight 0.160 mm route. Turns 11-29: rebuilt from starter after discovering the GND via at (147.8,86.1), tried upper/lower detours, refilled zones at turn 20, and iterated pitch/diagonal clearance until a clean refill at turn 29. Turns 30-38: retuned the controlled section to 0.170 mm width / 0.150 mm gap, reaching zero target DRC at turn 38. Turns 39-48: inserted tracks textually to preserve fixed-copper serialization, refilled, compared DRC with a separately refilled starter, checked UUID-keyed non-target content, chain degrees and lengths, then submitted.
- **What made it work:** Decisive correction was turn 11: the straight route overlapped the existing GND via and connectivity reassignment changed its net to D-, so all later candidates started from a clean starter and routed around it. Turn 29 established a DRC-clean topology; turns 31-38 traded gap/pitch for corner clearance (turn 35: gap 0.150 to 0.130 mm, calculated 88.3 ohm) rather than adding vias. Turn 42 measured one degree-2 chain per net and 0.04017 mm skew then; the final audit preserved 0.04211 mm skew, 0.8912 coupled fraction and zero new DRC.
- **Wasted turns:** About 8 turns went to board/impedance survey, 20 turns (12-29 and 31-37) to route/DRC rework, and 10 to closure. Roughly 12-15 were avoidable: repeated detour/µm-clearance loops (32-37), plus false footprint differences from comparing SWIG wrapper objects (46-47). Early straight routing preceded obstacle mapping.

## R1-A2
- **Outcome:** FAIL; stop `submitted`; 68 replies; cost $1.18.
- **Grader verdict (all failing rows):**

| board_integrity | non-target content changed (added 0, removed 1 items); removed: (via (at 147.8 86.1) (size 0.4572) (drill 0.2032) (layers "F.Cu" "B.Cu") (net 2) (uuid "cc01f282-42c8-4a21-b9be-b710c1f2dd45") ) |  | False |
|---|---|---|---|
| min_edge_gap_fs | 0.0994 | lo 0.1 | False |
| skew_fs | 1.48331 | hi 0.127 | False |
| return_vias_TARGET_FS_MONITOR_D- | {"count": 2, "worst_mm": 3.3015148038438293, "vias": [{"p": [136.8, 87.2], "nearest_gnd_mm": 1.6}, {"p": [147.8, 86.1], "nearest_gnd_mm": 3.3015}]} |  | False |
| return_via_distance_TARGET_FS_MONITOR_D- | 3.3015 | hi 2.5 | False |
| reference_plane_TARGET_FS_MONITOR_D+ | 0.4552 | hi 0.25 | False |
| drc_new_errors | 5 | hi 0 | False |
| drc_new_detail | [{"type": "via_dangling", "severity": "warning", "description": "Via is not connected or connected on only one layer", "items": ["Via [/FPGA Banks 6 and 7/TARGET_FS_MONITOR_D-] on F.Cu - B.Cu @ {\"x\": 147.8, \"y\": 86.1}"]}, {"type": "clearance", "severity": "error", "description": "Clearance violation (netclass 'Default' clearance 0.1270 mm; actual 0.0685 mm)", "items": ["Track [/FPGA Banks 6 and 7/TARGET_FS_MONITOR_D+] on B.Cu, length 0.4243 mm @ {\"x\": 147.3, \"y\": 86.7}", "Via [/FPGA Bank |  | False |

- **Approach:** Turns 1-27: surveyed endpoints, obstacles and impedance. Turns 10-13 and 27-53: built/debugged a custom finite-volume/FEM coupled-line solver; boundary and indexing fixes at 43-47 still failed, and a replacement solver only ran at 51-53. Turn 54: first complete B.Cu route above TP9; turn 55 showed shorts to +3V3/pour. Turns 56-59: mapped vias and tried a lower corridor, but turn 59 put D- in CONTROL_VBUS_IN. Turn 60: examined In2; turns 62-63: switched to In2 with four new vias, producing extensive pour/via DRC. Turn 64: abandoned it for a final B.Cu candidate. Turns 65-67: DRC/inventory/length audit; turn 68 submitted without a valid full closure comparison.
- **Where it went wrong:** The decisive late choice was turn 62: layer changes/new vias replaced the simple aligned B.Cu route after only three turns remained. The final D- carried an extra via at (147.8,86.1), originally fixed GND; the grader sees that GND via removed and a D- return distance of 3.3015 mm. At turn 66 Kimi noticed the unexpected via/net reassignment but did not restore a clean board or eliminate it. Turn 67 measured D+ 23.890316 mm and D- 25.456759 mm (about 1.57 mm apart), yet it submitted; final skew was 1.48331 mm, with D+ off-reference by 0.4552 mm, 0.0994 mm minimum gap and five new DRC errors.
- **Wasted turns:** Roughly 20-24 turns went to the self-built impedance solvers (10-13, 27-53), several ending in IndexError/singular-matrix failures. Twelve turns (54-65) went through four route candidates and DRC rejection, including the late In2 detour. Only about three turns remained for closure; no turns were left to repair the known via/skew problems.

## R1-A3
- **Outcome:** PASS; stop `submitted`; 19 replies; cost $0.36.
- **Grader verdict (four smallest relative margins):**

| min_edge_gap_fs | 0.127 | lo 0.1 | True |
|---|---|---|---|
| coupled_fraction_fs | 0.891 | lo 0.8 | True |
| impedance_diff_error_fs_B.Cu | 9.4998 | hi 13.5 | True |
| impedance_se_error_fs_B.Cu | 13.9432 | hi 20.0 | True |

- **Approach:** Turns 1-7: inventoried target tracks/arcs, fixed open ends, starter DRC (222 violations, two unconnected), nearby pads/vias and the In4.Cu GND plane. Turn 7 added four B.Cu segments, 0.127 mm wide: long parallel runs at y=86.9/86.63 followed by diagonals into the resistor approaches; turn 7 DRC had zero unconnected and no new violations. Turns 8-13: compared violation sets, calculated lengths/skew, checked zone fills and graph topology, and tested refill on scratch copies. Turns 14-19: compared raw footprint blocks and target copper UUIDs, recomputed barrel-inclusive lengths, refilled/compared DRC, cleaned sidecars and submitted.
- **What made it work:** The decisive simplification was turns 3-7: Kimi recognized the aligned fixed ends and drove one direct all-B.Cu connection immediately instead of searching layers or building a solver. Both fixed lengths were within about 0.012 mm, so ordinary parallel routing matched total length. Turn 11 measured track lengths 22.062486/22.051587 mm, a 0.010899 mm difference; turn 17 confirmed one chain per net and no degree-1 nodes other than the four pads. Final refill comparison again gave 0 unconnected and no new violations, while the final geometry landed essentially on gold (23.5659/23.5530 mm, skew 0.01284 mm).
- **Wasted turns:** No DRC-repair loop; the first route survived. About 6-7 turns were survey and 11-12 closure/audit. Turns 14-19 included roughly five turns chasing false footprint-orientation differences (SWIG wrappers; raw footprint multisets were identical) and a broken raw S-expression segment parser. Optional scratch refill/sidecar work consumed more time than route design.

## R1b-A1
- **Outcome:** PASS; stop `submitted`; 41 replies; cost $1.76. Round log records a later regrade after the harness printed no result.
- **Grader verdict (four smallest relative margins):**

| min_edge_gap_fs | 0.127 | lo 0.1 | True |
|---|---|---|---|
| coupled_fraction_fs | 0.8906 | lo 0.8 | True |
| impedance_diff_error_fs_B.Cu | 10.2633 | hi 13.5 | True |
| impedance_se_error_fs_B.Cu | 13.9432 | hi 20.0 | True |

- **Approach:** Turns 1-8: inspected fixed lengths (13.756994/13.768723 mm before barrels), reference plane and impedance; turn 8 saved a complete five-segment B.Cu route with 0.140 mm width. Turns 9-20: repaired join clearances, tried an S-transition that shorted (turn 12), symmetric fan-outs, and a wider 0.170 mm section; discovered at turn 14/16 that the GND via at (147.8,86.1) had been reassigned to D-, then restored starter and avoided it. Turns 21-23: an In2/stripline detour with new vias produced 46 clearance and 26 hole-clearance errors and was rejected. Turns 23-29: returned to B.Cu, used 0.127 mm necks before widening, tuned convergence, and obtained 218 versus starter 222 violations with zero unconnected at turn 29. Turns 30-41: froze geometry, tuned skew, and built a closure audit; turns 32-40 fixed its via-node/pad handling and completed submission.
- **What made it work:** Decisive recovery was turns 23-29: after the layer-change failure, Kimi retained short fixed-width necks, expanded pitch before widening (turn 26), and used shallow symmetric convergence instead of forcing a tight pitch through fixed joins. Turn 31 reported 11.01 µm skew. The final board kept every fixed/non-target signature, one chain per net, no new DRC, coupled fraction 0.8906 and skew 0.01307 mm. Turn 29 correctly stopped geometry changes only after DRC improved; turn 32 froze the board for the required final refill audit.
- **Wasted turns:** About 8 survey turns, 20 route/DRC turns and 13 audit turns. Roughly 10-12 were wasted: the In2 experiment (21-23), several crossed/shorting transition candidates (9-20), and repeated custom-auditor failures (32-40: root ordering, via layer nodes, copper-layer filtering) while KiCad already reported zero unconnected.

## R1c-A1
- **Outcome:** PASS; stop `submitted`; 32 replies; cost $0.56. Round log records a later regrade after the harness printed no result.
- **Grader verdict (four smallest relative margins):**

| min_edge_gap_fs | 0.127 | lo 0.1 | True |
|---|---|---|---|
| coupled_fraction_fs | 0.891 | lo 0.8 | True |
| impedance_diff_error_fs_B.Cu | 9.4998 | hi 13.5 | True |
| impedance_se_error_fs_B.Cu | 13.9432 | hi 20.0 | True |

- **Approach:** Turns 1-11: mapped fixed copper, open ends, nearby vias (including GND at 147.8,86.1 and TP9 at 146.6,85.6), stack-up and In4.Cu GND; calculated approximate microstrip impedance and via-barrel length. Turns 12-14: first route script failed on SetUuid, was fixed, then replaced by a direct four-segment B.Cu route after the first candidate hit TP9/+3V3; turn 14 reported zero unconnected, no added violations and removal of four target dangling warnings. Turns 15-21: built graph and fixed-copper checks; investigated zone-filler crashes. Turns 22-28: filled zones in chunks on scratch copies after full fills segfaulted at index 28, and compared refilled final/starter DRC. Turns 29-32: checked target clearance, non-target/zone/footprint identity, final lengths and submitted the unchanged direct route.
- **What made it work:** Decisive was turn 14: restore starter and use the simple y=86.9/86.63 parallel B.Cu path, with diagonals only near the fixed resistor approaches, rather than detouring through the TP9/via field. Turn 21 then verified one connected graph per net, no branches/open ends, and 23.620886/23.609987 mm including barrels (0.010899 mm difference). The final scratch-refill DRC had zero unconnected and no new errors; final graded values were 23.5659/23.5530 mm, 0.01284 mm skew and 0.891 coupled fraction.
- **Wasted turns:** About 11 turns went to survey/impedance/tool discovery and only three to actual routing/DRC. Roughly 10-13 turns (16-28) were consumed by pcbnew zone-filler segfaults, one-zone-at-a-time chunking and matched-project scratch refills. No route-tuning loop was needed; this tool fighting, not engineering closure, dominated the remaining turns.
