## R0-A1
Outcome: FAIL; stop `submitted`; 68 replies; cost $1.21 (run 20261208-123144-train, kimi_0).
Grader verdict (failing row, unchanged):
| coupled_fraction_fpga | 0.491 | lo 0.8 | False |

Approach: turns 1-6 dumped nets, pads, stack-up and existing TX/RX lanes; turns 7-21 established B.Cu/In6.Cu, 0.2032 mm geometry and a below-REFCLK corridor. Turns 22-38 iterated a hand-built paired route through acute-corner/intra-pair DRC failures until no new DRC at turn 38. Turns 39-56 chased a 0.38 mm, then 0.454 mm, P/N mismatch; rejected a lane-1-crossing serpentine, loop and escape tweaks, finally used an N-only 0.55 mm-deep jog. Turns 57-58 checked topology; 59-62 abandoned a buggy field solver and used MLine. Turns 63-68 checked plane fill and restored/verified the project.
Where it went wrong: the turn-55 N-only jog bought exact length (29.65661/29.65661 mm at turn 56) by separating P/N on the long channel; turn 56 claimed only a "0.55 mm-deep jog" but the grader later measured coupled fraction 0.491 vs 0.8. Turn 63 wrongly took MLine's single-line 62.8109923763327 ohm at 0.2032 mm as confirmation of coupled 85 ohm; turn 68 treated zero new DRC and matching length as sufficient. Kimi never measured coupled fraction.
Wasted turns: ~9 inspection/board/API (1-15), 16 DRC/offset iterations (23-37), 16 mismatch/detour loops (40-55), 7 impedance/scratch/path repairs (59-66); the main route milestones were turns 22, 38 and 56.

## R0-A2
Outcome: FAIL; stop `submitted`; 82 replies; cost $2.53 (same run, kimi_1).
Grader verdict (failing rows, unchanged):
| coupled_fraction_fpga | 0.7571 | lo 0.8 | False |
| skew_fpga | 0.3069 | hi 0.127 | False |
| impedance_diff_error_fpga_B.Cu | 39.1583 | hi 30.0 | False |

Approach: turns 1-31 parsed target nets/pads, fixed lane arcs and GND vias, and explored impedance. Turns 32-47 rerouted below the REFCLK escape/above lane 1, correcting offset and crossing errors; by turn 45 P/N were 31.126602/31.433498 mm with zero unconnected and baseline DRC. Turns 48-66 repeatedly designed a 0.306896 mm P detour (0.145/0.114, 0.722/0.14, 0.875/0.142 etc.), mostly restoring the clean snapshot; turn 60's N correction shorted, and turn 72-75 exposed formula/board-length confusion before reverting. Turns 76-81 checked objects and restored .kicad_pro after DRC expanded it.
Where it went wrong: at turn 47 Kimi correctly saw the ~0.307 mm deficit but did not know 0.127 mm was the budget. Turn 67 printed N's extra 0.6 mm jog yet turns 67-69 kept targeting 0.306896 rather than recomputing both delivered legs. Turns 72/79 left P/N track lengths at 31.126602/31.433498 mm and the long channels at y=105.0/105.6 (0.6 mm centres, hence the graded 0.3968 mm gap), but he only asserted coupling. Adding the 1.544998 mm via barrels gives the failed 32.6716/32.9785 lengths; the displaced channel also produced 39.1583 impedance error.
Wasted turns: ~9 parsing/impedance, ~15 obstacle/DRC, ~28 detour arithmetic/restores (48-75), ~8 file/project/object checks; turn 45's clean complete route was the useful base, then was not preserved as the final electrical geometry.

## R0-A3
Outcome: FAIL; stop `submitted`; 92 replies; cost $3.73 (same run, kimi_2).
Grader verdict (failing rows, unchanged):
| length_fpga_PCIE_TX0_P | 35.6447 | hi 35.0 | False |
| length_fpga_PCIE_TX0_N | 35.5199 | hi 35.0 | False |
| return_vias_PCIE_TX0_P | {"count": 2, "worst_mm": 3.7619808611953354, "vias": [{"p": [97.5, 98.5], "nearest_gnd_mm": 1.5811}, {"p": [79.5, 114.8], "nearest_gnd_mm": 3.762}]} |  | False |
| return_via_distance_PCIE_TX0_P | 3.762 | hi 2.5 | False |
| return_vias_PCIE_TX0_N | {"count": 2, "worst_mm": 4.3289721643826695, "vias": [{"p": [98.1, 98.5], "nearest_gnd_mm": 1.0296}, {"p": [80.5, 114.8], "nearest_gnd_mm": 4.329}]} |  | False |
| return_via_distance_PCIE_TX0_N | 4.329 | hi 2.5 | False |

Approach: turns 1-22 built a clean B.Cu 0.2032/0.2032 route and checked refilled DRC. Turns 23-46 instead spent effort on a home-grown FEM solver, eventually selecting 0.4 mm/0.2 mm for claimed 85.2288 ohm. Turns 47-61 widened the outer-layer route and fought lane 1/fixed bus/clock congestion. Turns 62-77 switched to an almost empty In4.Cu stripline, recalculated 0.1925/0.2 mm, and iterated via/offset/crossing errors until clean. Turns 78-80 converted blind via records to through vias; 81-85 added a P trim but dropped/restored the last segment. Turns 86-91 audited lengths, 0.125 mm skew and return distances; two attempts to move capacitor-end vias crossed pad-1 escapes, so it reverted.
Where it went wrong: turn 47's self-computed 85.2288 ohm (from a scratch solver, not the review metric) drove a wide route and topology changes; turn 63 chose In4 without checking its return-via consequences against the original lane topology. At turn 87 Kimi saw the decisive return-via values: (79.5,114.8) nearest GND 3.7619808611953354 and (80.5,114.8) 4.3289721643826695, yet accepted them after turn-88/90 alternatives failed. It measured 32.5547/32.4299 mm of tracks only; the grader also counted two 1.544998 mm via barrels per leg, giving 35.6447/35.5199 mm. Turn 92 called the 0.12478514503482785 mm skew matched even though no skew budget was stated in R0.
Wasted turns: ~21 B.Cu/FEM; 15 widening/outer reroutes (47-61); 16 inner-route/via experiments (62-77); 5 trim/connectivity repairs (81-85); 4 failed late return-via moves (88-91).

## R1-A1
Outcome: PASS; stop `submitted`; 45 replies; cost $1.39 (run 20261208-151317-train, kimi_1). Four graded checks with smallest proportional headroom (unchanged):
| length_fpga_PCIE_TX0_N | 34.283 | hi 35.0 | True |
| length_fpga_PCIE_TX0_P | 34.2725 | hi 35.0 | True |
| impedance_diff_error_fpga_B.Cu | 26.3939 | hi 30.0 | True |
| impedance_se_error_fpga_B.Cu | 26.2642 | hi 30.0 | True |

Approach: turns 1-5 read target pads, existing lanes and board zones; turn 6 planned 0.20 mm/0.48 mm pitch and baseline DRC (186 existing violations, four expected unconnected). Turns 7-16 replaced the first crossing route with a tangent-arc centreline/offset construction and debugged KiCad API/arc continuity. Turns 17-29 tried fillet/offset routes through REFCLK/clock pads/lane 1. Turns 30-36 settled the narrow below-clock, above-lane-1 window; turns 37-38 replaced capacitor arcs with tapers and enlarged local radii, reaching exactly 186 baseline violations and zero unconnected at turn 38. Turns 39-44 verified length/skew, arc-sampled coupling, return vias, impedance and byte-identical non-target/project files.
What made it work: the stated pad coordinates/reference/criteria plus a symmetric translation/arc construction, not late length tuning: turns 39-40 measured P/N 34.2733/34.2834 including barrels, skew 0.0101 (not a 0.3 mm residual), and turn 41 measured 97.8% coupling and 67.6372 ohm single-ended; final 45 kept this verified board. Turn 43 restored .kicad_pro and removed .kicad_prl. Unlike R0, it did not move layers or add capacitor-end vias.
Wasted turns: ~5 board/API, ~23 corridor/fillet iteration (10-36, including turns 19-21 arc sign/radius fixes and failed 31-32 clock-window detour), ~3 project/file cleanup (42-43); DRC loops were productive after turn 30.

## R1-A2
Outcome: FAIL; stop `submitted`; 38 replies; cost $1.03 (run 20261208-163659-train, kimi_0).
Grader verdict (failing row, unchanged):
| impedance_diff_error_fpga_B.Cu | 32.5416 | hi 30.0 | False |

Approach: turns 1-6 inspected fixed copper and planned a symmetric B.Cu route; turn 7-11 built it. Turns 12-19 corrected a launch diagonal and length matching; turn 19 finalized an N-only 0.21213203435597552 mm capacitor dogleg. By turn 19/20 the route was exactly length matched at 32.96449293661166 mm per leg, zero skew, baseline DRC/zero unconnected. Turn 21 measured coupling 0.8764245396540372 P and 0.8685177214558689 N, 1.0 mm return vias. Turns 23-32 investigated a 0.4308617234468938 mm launch antipad unsupported interval, trying shallow/direct/diagonal exits, then correctly recognized a required-via antipad. Turns 33-35 moved the dogleg into the channel, saw coupling fall to 0.7770276522661081 P and 0.7608775422331462 N, and restored /tmp/good_drc; turns 36-38 verified only DRC/length/coupling.
Where it went wrong: turn 35 optimized coupling and DRC after already meeting all of them; it never checked the stated impedance bound. The 0.20 mm width with 0.40 mm centres over the long channel yielded 0.26963 mm graded gap, Zdiff 117.54157 and error 32.54157, while turn 36 treated "intended routing constraints" as met. Dogleg relocation/reversion is not the cause: good_drc had the same width/pitch. Turns 23-32 could not fix the 0.43 mm launch antipad by direction, but the grader reference check passed; that was misallocated effort.
Wasted turns: ~6 board inspection, ~13 initial route/DRC (7-20), ~10 antipad direction experiments (23-32), ~4 failed dogleg relocation/restoration (33-35), ~5 metric/render/final-audit repeats (21-22,35-38).

## R1-A3
Outcome: FAIL; stop `submitted`; 82 replies; cost $2.67 (same run, kimi_1).
Grader verdict (failing rows, unchanged):
| reference_plane_PCIE_TX0_N | 0.3401 | hi 0.25 | False |
| drc_new_errors | 5 | hi 0 | False |
| drc_new_detail | [{"type": "clearance", "severity": "error", "description": "Clearance violation (netclass 'diff_pair' clearance 0.1270 mm; actual 0.1222 mm)", "items": ["Track (arc) [REFCLK_N] on B.Cu, length 1.8116 mm @ {\"x\": 92.8661, \"y\": 99.8661}", "Track [PCIE_TX0_P] on B.Cu, length 1.3198 mm @ {\"x\": 94.733626, \"y\": 101.670559}"]}, {"type": "clearance", "severity": "error", "description": "Clearance violation (netclass 'diff_pair' clearance 0.1270 mm; actual 0.1104 mm)", "items": ["Track (arc) [REFC |  | False |

Approach: turns 1-21 inspected lanes and tried symmetric arcs/segments; 22-34 hand-routed between REFCLK and TX1, with repeated offset sign, pinch and crossing fixes. Turn 35 switched to an occupancy-grid search, 36 fixed an inspect.py name collision, and 37 found a below-REFCLK/above-TX1 path. Turns 38-44 tried a curved normal-offset pair; 45-46 generated dense segments after collinear-arc serialization failed. Turns 47-61 iterated the TX1 bypass and capacitor fan-out, using the exact 3.276 mm TX1 arc, then retained the 0.05 mm segment fallback. Turns 62-65 added a P correction, reaching 29.15/29.17 totals and 0.022 mm skew. Turns 66-71 audited structure/coupling and launch antipads, but not the capacitor-approach plane support. Turns 72-81 dealt with metric bugs, a stale board snapshot (75-76), then a 0.1 mm bend shift for five REFCLK clearances (77).
Where it went wrong: turns 72-74 mixed an old board snapshot with current metrics. After turn 76 rewrote the board, DRC showed five REFCLK clearances (actual 0.1104/0.1222 mm vs 0.127), but turn 77's bend shift only chased DRC; turn 80 compared a 1292-violation report with the 186 starter baseline and blamed refill-generated via/annular counts instead of isolating the new target clearances. Turn 82 claimed "zero target-net DRC violations" though the delivered bend still produced five new errors. The reference failures were at the capacitor end, not the launches: the graded intervals start at 27.3729 mm (P, 0.2239 mm long) and 27.2787 mm (N, 0.3401 mm long), while turns 67-70 examined only the ~0.42 mm launch antipads. Kimi's blanket 'mandatory launch discontinuity' rationale therefore missed the asymmetric final N capacitor approach.
Wasted turns: ~21 initial routing/API, ~14 failed hand offsets (22-34), ~3 grid setup (35-36), ~24 spline/arc/dense-segment iterations (38-61), ~10 correction/audit (62-71), ~7 stale-board/audit-script debugging (73-79), plus repeated final rationalizations.
