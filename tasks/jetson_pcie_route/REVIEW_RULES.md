# JETSON-PCIE-1 hidden review rules (not shipped to the solver)

Every graded criterion of `oracle_grade.py`, its source, threshold, the gold (Antmicro) value and the control that
tests it. Numbers come from `constants.json`; measurements in DESIGN.md.

## Stated rules (in the prompt)

| Check | Rule | Control |
|---|---|---|
| `locked_design_unchanged` | Footprints, other nets' tracks and vias, existing GND vias, zones, stack-up, nets, drawings unchanged. Only target-net tracks/vias and GND vias added. | (integrity, any edit) |
| `connected_pad_to_pad` | Each of the four nets is one unbranched chain between its two pads (unused through-via barrel ends are via stubs, not branches). | `starter` |
| `new_drc_errors`, `unconnected_items` | KiCad 9 DRC after zone refill with the locked rules: no error that the starter does not already have (matched by type, item descriptions and positions), no unconnected items. | `starter` |
| `vias_are_through_vias` | Target-net and GND vias are F.Cu-B.Cu through vias, as on the rest of the board. | - |

## Hidden SI review

| Check | Criterion | Threshold | Source | Gold | Control |
|---|---|---|---|---|---|
| `routed_on_signal_layers` | Target copper only on F.Cu, In3, In5, B.Cu (In1/In2/In4/In6 are the reference planes). | - | Board stack-up: In2/In4/In6 GND planes, In1 split GND/power reference of F.Cu. | F, In3, B | - |
| `length_off_z_band_or_uncoupled_mm` | Per net, route length where the local 2D differential impedance of the pair (zdiff2d on the board's stack-up, solder mask included on outer layers) is outside 85 ohm +/- 15 %, or the partner is more than 1.0 mm away edge to edge, or P/N widths differ. | <= 3.0 mm | 85 ohm +/- 15 %: PCIe Gen3+/Gen4 channel convention; 3.0 mm: gold's pad/via breakouts 1.70 mm + slack (Antmicro's own .kicad_dru carries a commented 2 mm uncoupled limit per class). | 1.70 mm | - |
| `length_without_gnd_reference_mm` | Per net, route length that has no intact GND reference: every reference plane of its layer (F->In1, In3->In2+In4, In5->In4+In6, B->In6) is, under the trace metal (centre and both edges), another net's copper (split / power island) or a void that is neither enclosed by GND within 1.0 mm nor within 0.55 mm of another net's via (an antipad). Exempt: within 0.6 mm of the net's own transition vias and within 0.5 mm of its terminal pads (the board's own pad cutouts). A stripline with one plane broken and the other intact is reported (`info_stripline_one_plane_gap_mm`), not failed; antipad crossings are reported. | <= 0.2 mm | Return-path continuity: never cross a plane split or route over a void (universal high-speed practice). | 0 mm | - |
| `farthest_gnd_return_via_mm` | Every via where the route changes layer has a GND via within the radius (centre to centre). | <= 1.0 mm | Common PCIe layout guidance (GND stitching via next to each signal via at a layer change); gold 0.58-0.62 mm. | 0.621 mm | - |
| `intra_pair_skew_ps` | P vs N flight time J15 -> J2 (tracks by layer: inner sqrt(4.39), outer odd-mode eps_eff 2.81; vias at inner Dk; pad centre to pad centre). | <= 1.0 ps | About 5 mil intra-pair matching (PCIe layout guides); gold 0.15 ps. | 0.15 ps | - |
| `routed_length_mm` | Longer side J15 -> J2. | <= 111.5 mm | 1.5 x gold (loss budget sanity, not a tight limit). | 74.35 mm | - |
| `min_spacing_to_other_tracks_mm` | Edge-to-edge distance from the route's tracks to other nets' tracks on the same layer. | >= 0.2 mm | The board's own diff-pair clearance rule (`*_clearance` rules, 0.2 mm track to track). | 0.241 mm | - |

## Informational only (never fail)

Sharpest corner, through-via stub length, length over other vias' antipads, common geometry and its 2D Z_diff,
P/N lengths, grade time.
