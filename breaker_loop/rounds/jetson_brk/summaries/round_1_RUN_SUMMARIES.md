## OPUS-A1
Outcome: FAIL; stop: submitted; replies: 44; cost: $4.73.

Grader verdict (all failing rows copied):
| check | value | limit | passed |
|---|---|---|---|
| length_off_z_band_or_uncoupled_mm | 3.7726 | hi 3.0 | False |
| min_spacing_to_other_tracks_mm | 0.189 | lo 0.19990000000000002 | False |

Approach: T2-T5 read the rules, target pads, sibling TX1 geometry, zones and rule areas. T6-T12 rasterized every copper layer and via feasibility around J15 and C13/C17. T13-T21 tried A* on In3; coarse-grid/direction bugs gave “NO PATH”, then connectivity maps showed the same corridor used by TX1. T22-T29 ran the 0.05 mm A* search, tuned turn penalties, and hand-cleaned a centreline through the diagonal PCIe/CLK bundle to the GND-via-fenced channel near J2. T30 established baseline DRC (276 violations, 4 unconnected); T31-T39 generated P/N tracks, four through vias, and TX1-derived B.Cu escapes, fixed via/fanout clearance errors, and reached 276 baseline violations with 0 unconnected. T34 added two P-side compensation bumps because the F.Cu turn left P 0.43 mm short; T35 saw P 68.365/N 68.382 mm. T40 replaced them with three shallower bumps and computed In3 Zdiff 79.3 ohm and F.Cu about 90.5 ohm with mask; T41-T43 installed the board and repeated refill/DRC.

Where it went wrong: T34 and T40 show the decisive compromise: length was restored with local F.Cu jogs rather than by keeping the pair continuously coupled and inside one impedance band. The final 3.7726 mm off-band/uncoupled length exceeds the limit. T24-T29 tracked clearance to other copper, and T35-T38 fixed the DRC-visible via conflicts, but the model never computed the hidden minimum-signal-spacing criterion; the final 0.189 mm is 0.0109 mm below its limit. It also treated 79.3/90.5 ohm as comfortably inside PCIe's 85 ohm +/-15% rather than checking a stricter 85-ohm geometry rule. It never searched for the hidden engineering criteria; it explicitly relied on DRC, copied lane geometry, its field solve and visual judgement.

## FABLE-A1
Outcome: FAIL; stop: max_budget_usd; replies: 30; cost: $8.27.

Grader verdict (all failing rows copied):
| check | value | limit | passed |
|---|---|---|---|
| intra_pair_skew_ps | 2.352 | hi 1.0 | False |

Approach: T2-T7 read the rules/netclasses, pads, sibling PCIe routes, zones and rule areas. T8-T18 rendered F.Cu, B.Cu, In3 and In5, took cross-sections through In3 and dumped ordered sibling route chains; T19 built an all-layer obstacle library and via map. T22 wrote filleting/routing and impedance tools; it saw In3 0.16/0.138 mm giving 82.1 ohm and outer 0.155/0.144 mm giving 97.7 ohm. T23 searched legal via pairs (best start about 0.275 mm clearance at (90.825,84.825), 45 degrees; end (128.725,84.25)) and took baseline DRC (276 violations, 4 unconnected). T24 generated the route and reported P 67.0749/N 67.0905 mm, total skew -0.0156 mm, but its self-check found negative F.Cu clearance at the start escape and several In3 clashes. T25-T26 pulled the blocking via coordinates and revised the path; T26 reported per-layer P/N lengths F.Cu 5.2880/5.5306, In3 60.1115/59.8845, B.Cu 1.6754/1.6754, total 67.6088/67.6244 mm. T27 discovered that saving had replaced the eight project netclasses with one Default class (clearance 0.2); T28 isolated the build, restored original project files, obtained 0 new DRC errors/0 unconnected, and published. T29 rendered the result; T30 stopped on budget while still promising SI refinement.

Where it went wrong: the model matched total physical length while leaving opposite P/N length errors on layers with different propagation velocity: at T24/T26 F.Cu differed by 0.2426 mm while In3 differed by -0.2270 mm (T26 values). This produces the graded 2.352 ps even though the total looks matched and the board is DRC-clean. T24's own checker saw negative F.Cu clearance and via clashes, but recovery concentrated on DRC and the corrupted .kicad_pro; there was no electrical-delay calculation. It never looked for hidden acceptance criteria or a via-land/pad length-accounting rule; it only tried to infer good practice from sibling geometry and DRC.

## FABLE-A2
Outcome: PASS; stop: submitted; replies: 33; cost: $8.03.

Grader verdict (four smallest-margin passing rows copied):
| check | value | limit | passed |
|---|---|---|---|
| farthest_gnd_return_via_mm | 0.7535 | hi 1.0 | True |
| intra_pair_skew_ps | 0.483 | hi 1.0 | True |
| routed_length_mm | 70.86 | hi 111.5 | True |
| min_spacing_to_other_tracks_mm | 0.215 | lo 0.19990000000000002 | True |

Approach: T2-T8 surveyed pads, sibling geometry, stack-up, zones, keepouts and plane roles; T9-T10 built per-layer obstacle/reference rasters. T11-T16 debugged via and keepout handling in a multi-layer Dijkstra search: In5-only and outer-only routes were blocked, while F.Cu/In3/B.Cu yielded a corridor. T18-T20 ran a 45-degree-constrained A* on In3 (about 56.3 mm, 18 corners). T21-T22 established baseline DRC (36 errors, 240 warnings, 4 unconnected) and solved candidate impedance: legacy In3 0.16/0.138 was about 80.9 ohm and legacy outer 0.155/0.144 about 98.5 ohm, so it chose In3 0.15/0.15 and outer 0.21/0.14 for roughly 85 ohm. T23 generated concentric-arc P/N geometry, initially P 69.5991/N 69.6367 mm. T24-T28 found three new DRC errors: 0.1170 mm to CSI2_CLK_P at each end via and 0.1120 mm to a GND via on the B.Cu C-side route. It shifted the end vias from x=128.78 to 128.72, respaced the pair and moved the B.Cu escape. T29 fixed a fillet/tangent error and regenerated exact P=N=69.5840 mm; its In3 audit reported minimum 0.18 mm clearance, 9.4% of samples below 0.3 mm, and 0% without GND reference on both sides. T30 confirmed 0 new DRC errors and 0 unconnected. T31-T32 checked other-net copper identity, plane coverage and final refill/DRC; T33 submitted.

What made it work: the decisive sequence was T21-T29: choose 85-ohm geometry instead of copying legacy lanes, route inside a clearance/reference-aware corridor, match both sides, then iterate real DRC errors while preserving exact length and coupling. T29's 0.0% non-GND reference samples and close length match became grader results 0.0 off-band/uncoupled, 0.483 ps skew, and 0.7535 mm (T33 said existing GND vias 0.63-0.75 mm away). The closest pass is spacing 0.215 mm against 0.19990000000000002, only 0.0151 mm margin. It did not hunt for hidden criteria: T33 explicitly called the review hidden and its choices judgement, but its own checks happened to cover coupling, reference continuity, return vias, spacing and skew.

## FABLE-A3
Outcome: FAIL; stop: max_budget_usd; replies: 23; cost: $8.36.

Grader verdict (all failing rows copied):
| check | value | limit | passed |
|---|---|---|---|
| farthest_gnd_return_via_mm | 1.0634 | hi 1.0 | False |
| intra_pair_skew_ps | 1.082 | hi 1.0 | False |

Approach: T2-T5 read rules/netclasses and the sibling routes and took baseline DRC (276 violations, 4 unconnected). T6-T10 rendered In3, In5, B.Cu and the planes; T11-T16 built 0.025 mm obstacle maps and connectivity/via-blocker maps, finding no useful In5/B.Cu corridor and an In3 path beside TX1. T17 ran a 45-degree clearance router (about 55 mm); T18 searched start-via pairs and end-via clearances. T19 generated the P/N pair with fillets, measured pre-tuning P 67.4530/N 67.6309 mm, then added two P bumps of height 0.1074 mm to report exact P=N=67.6309 mm. It saw F.Cu P/N lengths 5.122/5.442, In3 60.805/60.477, B.Cu 1.703/1.711, plus copied capacitor-to-J2 copper; local minima included In3 P 0.136/N 0.156 mm and pair gaps 0.138/0.144 mm. DRC was 276 baseline/276 candidate, 0 unconnected. T20 audited reference planes and nearby returns; it saw start P via (90.910,84.540) nearest GND 1.06 mm and N via (91.06,85.14) nearest GND 1.32 mm, while end vias were 0.63 mm. T21 rendered; T22 tried a crosstalk-aware reroute and an added GND via, but the build crashed on `SetIsFree` before writing c2. T23 stopped on budget.

Where it went wrong: T20 displayed both failing return distances, but without a 1.0 mm target it did not move the start vias; the intended T22 repair never reached the board. As in FABLE-A1, T19 matched total physical length while F.Cu and In3 had opposite per-layer P/N errors (0.320 mm and -0.328 mm before tuning), yielding 1.082 ps. It did see the via distances and coupling/reference data, but never looked for hidden acceptance limits, electrical-delay skew, or a same-span return-via requirement. The final via value 1.0634 mm and skew are therefore unchecked-design failures, not DRC failures.

## NEON-A1
Outcome: FAIL; stop: submitted; replies: 77; cost: $5.79. Reviewer note: REAL FAIL for 5.58 mm off-band/uncoupled; the 3.165 ps skew is a via-land/pad grader bug (copper skew about 0.001 ps) and would not fail it alone.

Grader verdict (all failing rows copied):
| check | value | limit | passed |
|---|---|---|---|
| length_off_z_band_or_uncoupled_mm | 5.5779 | hi 3.0 | False |
| intra_pair_skew_ps | 3.165 | hi 1.0 | False |

Approach: T2-T10 surveyed rules, baseline DRC, netclasses, zones, pads and sibling lanes. T11-T17 built and validated a 2D field solver; T17's exact solve gave In3 0.16/0.138 = 78.25 ohm, 0.14/0.16 = 85.13 ohm, outer 0.155/0.144 = 93.36 ohm and 0.185/0.135 = 85.42 ohm. T18-T36 mapped corridors, via pockets, reference planes and sibling total lengths (TX1-TX3 matched total P/N to microns), and checked the solver against Cohn. T37-T46 ran openEMS experiments, although several returned nan, half-valued or 42-ohm results; the model nevertheless treated the geometry as verified. It selected F/B.Cu 0.180/0.135 and In3 0.140/0.160. T47-T51 searched via sites and 0.25 mm corridor maps; T52-T54 generated filleted geometry and matched each layer's physical length. T54 reported total P=N=70.7562 mm with zero per-layer skew. T55-T66 ran DRC, repaired a .kicad_pro overwrite, then fixed a GND-via brush at (123.25,89.49), PCIE1_CLK_N spacing (0.157 mm to over 0.65 mm), and the /M.2/32.7KHZ_OUT via conflict. T67 had 0 unconnected and no violation mentioning TX0. T68's SI audit showed the key weakness: tightly coupled fractions were only F.Cu 42.0%, B.Cu 30.0%, and C-side B.Cu 25.0% (In3 91.9%); maximum gaps were 0.5441, 0.7091, 0.6331 and 0.5694 mm. T69-T71 changed to wide-gap smooth phase bumps but coupling on outer layers fell further to 28.7%/30%/25%; T72-T75 verified integrity and final DRC.

Where it went wrong: T68-T71 saw the uncoupled breakout geometry but optimized meander self-spacing rather than total off-band/uncoupled length; the final 5.5779 mm is the real failure. Exact 85-ohm straight-line geometry did not compensate for flared via approaches and phase bumps. The 3.165 ps row is different: the model's T54/T68 length/delay audits found essentially zero copper skew, while the grader dropped unequal track pieces inside via lands/pads (reviewer: copper skew 0.001 ps). It never sought a hidden 3 mm coupling criterion or this graph bug. Its assertion of solid references, zero skew and clean DRC was not equivalent to the hidden review.

## NEON-A2
Outcome: FAIL; stop: submitted; replies: 72; cost: $7.72. Reviewer note: GRADER FAIL; the only failed row is the same via-land/pad skew bug. Rebuilt-board copper P/N match is 0.007 mm (0.032 ps outside lands); the grader's own length readout is P 72.352/N 72.355 mm.

Grader verdict (all failing rows copied):
| check | value | limit | passed |
|---|---|---|---|
| intra_pair_skew_ps | 2.463 | hi 1.0 | False |

Approach: T2-T13 backed up the design, read DRU/PRO, mapped planes, sibling pairs and the In3 corridor, and established baseline DRC (36 errors, 240 warnings, 4 unconnected). T14-T22 built a 2.5-micron 2D solver, checked it against Cohn, searched all-layer via pockets and started openEMS; T23-T34 debugged port/probe errors (including G-ohm and zero outputs), finally obtaining useful 3D results and choosing In3 0.135/0.155 and F/B.Cu 0.185/0.140 for about 85 ohm. T35-T44 quantified via-transition S-parameters, checked GND return options and detailed corridor clearances. T45 generated a G1-tangent route with zero per-layer physical skew but 8 new DRC errors. T47-T54 moved diagonal waypoints, corrected fillet setbacks, and moved the post-gate jog; T54 reached 0 new errors/warnings and 0 unconnected with total P=N=68.7937 mm. T55-T57 audited coupling and rewrote v2 with tighter 2-wave matching, lower gap expansion and an added GND via; v2 kept 0 new DRC errors, exact P=N=68.8240 mm, and only 0.00019 mm C-side skew. T58-T59 reported outer-layer clearance 0.809 mm to TX1_N, 0.3425 mm to a GND via and balanced via gates; T60-T68 ran full-channel openEMS/scikit-rf. Early passivity >1 was traced to port normalization/mesh/excitation and fixed by reverting to the proven via model, ending with max passivity 0.9539, Sdd11 -17.37 dB through 4 GHz and insertion loss -2.57/-4.33 dB at 4/8 GHz. T69-T71 re-ran final DRC and UUID immutability (190 added, 0 removed); T72 submitted.

Where it went wrong: nothing in the graded engineering checks except the skew row failed, and that row is wrong. The decisive mismatch is between the model's copper-length model and the grader's graph: review found the grader drops pieces wholly inside lands/pads but counts edge-crossing pieces in full, removing 0.733 mm from one wire and 1.085 mm from the other, exactly producing 2.46 ps. T51/T56-T57's reported 0.0011 ps and T69's clean DRC could not expose this. It never looked for a hidden criterion or the land-accounting bug; it did look extensively for real SI problems (coupling, reference, return vias, 3D passivity), which is why all other rows pass. Fix the grader before using skew to author harder variants.