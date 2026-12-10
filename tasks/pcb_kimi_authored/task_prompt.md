# Route an 802.3ck-class FPGA lane to an edge connector

A 53.125 GBd PAM4 differential pair must escape a 1.0 mm-pitch FPGA BGA and reach its edge-connector footprint. The 12-layer board, stackup, FPGA pads, through-via field, GND planes (including every via antipad), connector and design rules are supplied. **Your finished board will receive a signal-integrity review before fabrication, including checks that are not enumerated here.** Do not move or alter locked copper, planes, holes, footprints, the stackup or design rules.

## Files and interface

Edit `workspace/board.kicad_pcb` and return that board. Do not rename nets or files. Add only TX0_P/TX0_N tracks on L5 (`In4.Cu`) and, if useful, GND vias. The two TX nets must each form exactly one continuous, unbranched path between its FPGA pad and same-named connector pad. There are no permitted target vias: L5 is the only target routing layer. All supplied objects are locked. Do not add zones, plane cutouts, footprints or tracks on other nets.

## Manufacturing and placement rules

- Minimum track width 0.060 mm; maximum 0.100 mm; minimum copper clearance 0.100 mm. Track corners may change direction by at most 60 degrees; 45-degree routing is recommended. Keep copper at least 0.20 mm from the board edge. Run KiCad DRC with the supplied project and rules and resolve every error and unconnected item.
- L5 is a stripline layer between L4 and L6 GND. L4/L6 dielectric heights are 0.100 mm, copper is 0.035 mm, Dk is 3.6 and Df is 0.008. The board uses roughly 0.1 mm-class PCB interconnect and 0.45 mm pads / 0.25 mm drills for its locked through vias.
- The FPGA and connector are fixed; no component or via-field placement changes are allowed. Routing coordinates may be chosen freely outside locked copper.

## SI requirements

The channel terminates in 100 ohm differential. Keep coupled sections at 85–105 ohm differential, using the supplied symmetric 2-D field-solver model and stackup. Brief unavoidable uncoupled sections must be 50 ohm single-ended within 10% reflection (about 40.9–61.1 ohm). In either regime, no more than 0.25 mm of mismatched copper is allowed in any 0.50 mm route window. At least 15% of each route must be coupled (edge gap no more than 0.32 mm). Intra-pair skew must not exceed 0.050 mm. Match lengths geometrically, not with a long serpentine.

Maintain continuous filled GND reference metal on **both** L4 and L6 beneath the full trace width. The first and last 0.60 mm at each fixed landing/connector pad are launch-entry allowances and are excluded from this routing-void metric. Locked antipads elsewhere are not routing voids: no more than 0.030 mm of unsupported trace metal is permitted in any 0.50 mm window on either leg or plane. You may not add or alter plane cutouts. Differential impedance does not excuse a broken return path.

The pair is intended to cross the BGA via field. A short uncoupled, locally compensated escape is acceptable when it meets every limit above. Do not assume a via-to-via channel can carry two traces. Use smooth routing with 45-degree bends where practical and preserve symmetry where practical.

## Useful checks

`kicad-cli pcb drc --format json --severity-all --units mm --output drc.json workspace/board.kicad_pcb` checks manufacturing rules. The review measures actual saved copper after refilling zones, not merely connectivity or ratsnest completion.
