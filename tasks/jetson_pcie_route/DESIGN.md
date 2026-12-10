# JETSON-PCIE-1: route PCIE0_TX0 on Antmicro's Jetson Orin baseboard

Scope (user, 12-02): blackout, prompt, grader checks with limits from gold plus slack; verification = gold PASS,
starter FAIL, harness stage 1. No alternate, no negative controls, no second grading round, no Astra review.

## Source and task

- antmicro/jetson-orin-baseboard rev 1.3.4, Apache-2.0, KiCad 8 files in `third_party/jetson-orin-baseboard-dl/`.
  LICENSE and `ATTRIBUTION.md` ship in the workspace. Gold = Antmicro's routing of the four nets.
- The board has 8 copper layers, not 10: F, In1 (split: GND plus power islands, the reference for F.Cu), In2 / In4 / In6
  (GND planes; In2 also carries +3V3/+5V/VCC areas and a few tracks), In3 / In5 (stripline signal), B. Dielectrics:
  0.12 / 0.20 / 0.24 / 0.20 / 0.24 / 0.20 / 0.12 mm, Er 4.3 (outer prepregs) and 4.39; copper 35 um; mask 10 um.
- Removed: every segment, arc and via of `PCIE0_TX0_P/N` (J15 -> C13/C17) and `/M.2/C_PCIE0_TX0_P/N` (caps -> J2),
  153 items. Everything else stays; the starter is refilled and saved by KiCad 9 (no ghost voids of the gold route).
- Blacked out: the `pcie_inner` / `pcie_outer` width/gap rules from the `.kicad_dru`; the impedance prefixes in every
  net-class name (`85Ohm-diff_*`, `100Ohm-diff_*` -> `diff_*`) in `.kicad_pro` and `.kicad_dru`. No "85 ohm" string is
  left in a solver-visible file (checked by grep).
- Open item (user's call, kept): TX1-3, RX0-3 and REFCLK of the same x4 link stay routed next to TX0 with Antmicro's
  0.16/0.138 inner and 0.155/0.144 outer geometry, and the USB SS / CSI rules in the `.kicad_dru` still show those
  numbers. A solver can copy its neighbours. The GND return vias Antmicro placed next to the gold signal vias are
  GND net, so they stay too (they mark good via sites).
- Prompt: the user's sentence with "chip bump pads -> module connector pads", "BGA pads -> M.2 connector pads",
  "package substrate -> this board"; then mechanics only: nets and pads, workspace files, stack-up table, what may
  change, through vias only, DRC with new-violations-only, the review announcement, tools. No thresholds.

## Grader (oracle_grade.py + oracle/board_checks.py)

Order: board loads -> integrity (per-net / per-footprint hashes of the KiCad-loaded starter; only target-net copper
and added GND vias allowed) -> each net one pad-to-pad chain -> zone refill + DRC with the locked project; only error
violations not in the starter's baseline count (36 baseline errors, keyed by type + item descriptions + positions)
-> hidden review. Reused from PKG-SI-1 v2: grader layout, graph / chain logic, collinear merge, snapshot records,
zdiff2d. Changed for a real through-via board: pad anchors by real shape (the J15 pads are 1.75 mm long), a via is a
barrel per layer (unused barrel = via stub, reported), numpy plane queries (the plane fills have ~10^5 vertices),
band test by gap interval per width (about 12 field solves per width instead of hundreds).

zdiff2d change: an optional conformal coating (solder mask) for microstrip. Validation: coating 0 -> identical
(97.491 ohm); coating Dk 1 -> 97.539 (mesh only, 0.05 %); everything at Dk 4.3 -> eps_eff 4.3000 exactly; grid x2
93.82 -> 93.85 ohm.

## Checks, limits, sources, gold

| Check | Limit | Source | Gold | Margin |
|---|---|---|---|---|
| connected_pad_to_pad, locked_design_unchanged, vias_are_through_vias, routed_on_signal_layers | pass | prompt (stated) / stack-up | pass | - |
| new_drc_errors, unconnected_items | 0, 0 | prompt (stated) | 0, 0 | - |
| length_off_z_band_or_uncoupled_mm (per net; Z_diff 2D outside 85 +/- 15 % = 72.25-97.75 ohm, partner > 1 mm, or unequal widths) | <= 3.0 mm | PCIe 85 ohm +/- 15 %; gold breakouts + slack (Antmicro's commented 2 mm uncoupled rule) | 1.704 mm (J2/cap/J15 breakouts) | 43 % |
| length_without_gnd_reference_mm (no intact reference plane under the trace metal) | <= 0.2 mm | never cross a split or void | 0 | 100 % |
| farthest_gnd_return_via_mm (GND via near every layer-change via) | <= 1.0 mm | PCIe layout practice; gold 0.58-0.62 | 0.621 mm | 38 % |
| intra_pair_skew_ps (J15 -> J2, per-layer velocity) | <= 1.0 ps | ~5 mil intra-pair matching | 0.154 ps | 85 % |
| routed_length_mm | <= 111.5 mm | 1.5 x gold | 74.351 mm | 33 % |
| min_spacing_to_other_tracks_mm | >= 0.2 mm | the board's 0.2 mm diff-pair track clearance rules | 0.2408 mm | 20 % |

Gold's 2D impedances: In3 0.16/0.138 = 78.5 ohm; F/B 0.155/0.144 with mask = 93.8 ohm (93.85 at grid x2; 97.5 without
mask). The gold geometry does not land at 85 ohm on this stack-up in the 2D model; it straddles it (inner -7.7 %,
outer +10.4 %), inside the +/-15 % band. The board default class 0.2/0.25 is also inside (inner 81.8, outer 91.2):
it could not serve as an impedance negative.

Judgement calls reported, never failed: one plane of a stripline broken with the other intact (gold has none after
the antipad rule; it is the contested case), crossings of other vias' antipads (gold 0.2 mm), corners, through-via
stub length (gold 1.565 mm), common geometry and its Z_diff, P/N lengths.

Calibration notes: gold first failed the reference check on four 0.05 mm samples near (94.8-95.3, 85.0) where the
N trace edge passes clustered via antipads on In2 and In4; the 1 mm enclosure test does not see clustered antipads
as small, so a void within 0.55 mm of another net's via (0.225 mm pad + plane clearance) now counts as an antipad.
Gold's own pad cutouts (In1 under J15, In6 under C13/C17 and J2) are exempt within 0.5 mm of the pad copper.

## Verification

See PROGRESS.md for the run log and the end of this file for results.

## Results (12-02)

- Gold (`reference_solution`, Antmicro's routing typed into the KiCad-9-saved starter): PASS, values in the table
  above; grade time 57 s in one pod (refill + DRC 22 s, impedance 31 s). `control_grades/golden_direct.json`.
- Starter: FAIL `connected_pad_to_pad` (all four nets open) and `unconnected_items` = 4; new DRC errors 0.
  `control_grades/starter.json`.
- Harness stage 1 (`orchestrator.gates.stage1` called directly, no judge, no solver, no model calls): structure,
  compile_starter, compile_reference, nop_starter, nop_empty, oracle_reference, oracle_margin (tightest 20.5 %,
  spacing), oracle_deterministic all OK; 281 s. `control_grades/harness_stage1.txt`. The first stage-1 attempt failed
  determinism only because the grade time was a check; it now goes to stderr.
