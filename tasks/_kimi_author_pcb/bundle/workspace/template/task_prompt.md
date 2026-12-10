# Route a high-speed differential pair on an FCBGA package substrate

You are the package layout engineer. Route the differential pair **TX0_P / TX0_N** from its die bumps to its BGA
balls on the substrate in `substrate.kicad_pcb`. The substrate stackup and the initial design are provided. Follow
best practices for signal integrity: the finished routing goes through package SI review before tape-out.

## The link

TX0 is a 53.125 GBd PAM4 transmit lane of an IEEE 802.3ck-class host interface (100GBASE-KR1 / CR1 type channel).
The die side uses 100-ohm differential termination.

## What is in the workspace

- `substrate.kicad_pcb`: a 6 x 4 mm crop of a 4-2-4 ABF build-up substrate (KiCad 9 can open it; the file is
  plain text). The stackup is stored in the file (Board Setup → Physical Stackup) and repeated below.
- `substrate.kicad_pro`, `substrate.kicad_dru`: the substrate design rules. Keep these names: `kicad-cli` and
  `pcbnew` read the rules from the `.kicad_pro` / `.kicad_dru` that share the board's file name.

| Copper | Role | Below it |
|---|---|---|
| L1 (F.Cu) | die bump pads | 30 um ABF GL102 |
| L2 (In1.Cu) | GND plane | 30 um ABF GL102 |
| L3 (In2.Cu) | signal routing layer | 30 um ABF GL102 |
| L4 (In3.Cu) | GND plane | 30 um ABF GL102 |
| L5 (In4.Cu) | GND plane, core top | 800 um core (Dk 4.4, Df 0.010) |
| L6 (In5.Cu) | GND plane, core bottom | 30 um ABF GL102 |
| L7 (In6.Cu) | GND plane | 30 um ABF GL102 |
| L8 (In7.Cu) | GND fill | 30 um ABF GL102 |
| L9 (In8.Cu) | GND plane | 30 um ABF GL102 |
| L10 (B.Cu) | BGA ball pads | — |

All copper layers are 15 um thick. ABF GL102: Dk 3.3, Df 0.0044 (at 5.8 GHz). The GND planes carry the substrate
maker's degassing artwork (copper-pour keep-out areas on L2 and L4): round holes, and across the vent field
(the VENT_FIELD rule area, x = 2.55-3.05 mm) a row of obround vent slots that alternate between L2 and L4.
The artwork is the maker's, not a uniform lattice, and is locked.

TX0_P / TX0_N connect die bumps **U1 F12 / F13** (L1) to BGA balls **J1 C2 / C3** (L10). Their core plated
through-holes (L5-L6) are already placed, one per net; the pair must pass through them. REFCLK0 (a 100 MHz HCSL
reference clock) is an existing, finished route.

## Design rules (KiCad DRC with the provided rules, plus the layout review)

- Minimum line width 15 um, minimum copper-to-copper clearance 15 um, 100 um from the board edge.
- Laser microvias: exactly 60 um drill / 100 um pad, each connecting two adjacent copper layers (no new vias
  through the core). Microvias must be staggered, never stacked: any two vias whose spans share a copper layer are
  at least 105 um apart centre to centre (45 um hole to hole), joined where needed by a short trace on the shared
  layer.
- The core PTHs are 150 um drill / 300 um pad and only exist where already placed.
- Long routing only on L3. On the other layers, target-net copper is limited to short via-to-via connections:
  each connected run of copper on such a layer at most 0.3 mm long in total.
- Within VENT_FIELD, route TX0_P / TX0_N only as uninterrupted L3 traces: no TX0 vias and no TX0 copper on other
  layers there (the provided DRC rules enforce this).
- You may add: TX0_P / TX0_N tracks and microvias, GND microvias (with GND via-to-via jogs of at most 0.3 mm), and
  voids in GND planes, drawn as KiCad rule areas that forbid only copper pour.
- Everything else is locked and must stay exactly as it is: footprints and pads, existing vias and PTHs, the
  REFCLK0 route, the planes and their keep-outs, the stackup, the board outline, the net list.

## Deliverable

Edit `substrate.kicad_pcb` in place. When you are done it must pass KiCad 9 DRC with the provided rules after a zone
refill (`pcbnew.ZONE_FILLER(board).Fill(board.Zones())`, then `kicad-cli pcb drc`): no errors and no unconnected
items. Then it is reviewed for signal integrity as a substrate SI engineer would review it.

The tools in your environment include `kicad-cli` and KiCad 9's `pcbnew` Python module, Python 3 with numpy and
scipy, and openEMS with its Python interface.
