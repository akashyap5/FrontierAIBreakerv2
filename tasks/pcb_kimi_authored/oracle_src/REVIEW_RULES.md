# Hidden SI review rules (complete graded rule list)

All limits below are also stated in `task_prompt.md`; this file documents their mechanical implementation. DRC errors and unconnected items fail. The supplied stackup, nets, footprints, pads, vias, zones, antipads, drawings and rules are compared semantically with the starter; only new TX0_P/TX0_N tracks on L5 and optional GND vias are accepted.

1. **Single chain:** each TX net must be one unbranched, acyclic track path from its fixed L1–L5 landing via to its connector through-pad. Stubs, loops, disconnected copper and extra paths fail.
2. **Layer/vias:** all added target copper is L5 (`In4.Cu`). No added target via is accepted. The two locked landing vias are terminals.
3. **DRC:** KiCad 9 DRC after refilling zones must report no errors and no unconnected items. Width 0.060–0.100 mm, clearance 0.100 mm and edge clearance 0.200 mm are enforced by supplied rules.
4. **Corners:** maximum direction change 60.5 degrees (60 degree stated limit plus numerical tolerance).
5. **Skew:** absolute L5 path-length difference <=0.050 mm; fixed vertical landing-via height is common and excluded.
6. **Coupling:** at least 15% of each route has partner edge gap <=0.32 mm. This deliberately accommodates the required split escape; it is not a claim that tight coupling is unnecessary elsewhere.
7. **Coupled impedance:** symmetric 2-D stripline solve, Dk 3.6, 0.100 mm plane heights, 0.035 mm copper. Coupled Zdiff must be 85–105 ohm; out-of-band copper <=0.25 mm in every 0.50 mm window.
8. **Uncoupled arms:** local 50 ohm single-ended target with 10% reflection bound; mismatch <=0.25 mm in every 0.50 mm window. Width variation is sampled from actual copper.
9. **Reference support:** actual refilled L4 and L6 GND polygons must support the full trace width. Unsupported copper >0.030 mm in any 0.50 mm window fails. The first and last 0.60 mm at fixed launch/connector pads are excluded because their locked pad antipads are launch geometry; no via-field antipad is exempt.

There are no graded return-via-count, insertion-loss, S-parameter, crosstalk, stub-length (beyond connectivity), or arbitrary serpentine rules. Informational route lengths, coupling fractions and median Zdiff do not add vetoes.
