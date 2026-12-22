# Route the FMC+ PCI Express links on the Jetson AGX Thor baseboard

The FMC+ expansion connector J18 carries PCI Express links to the Jetson module socket J1.  This task covers
the receive, transmit and 100 MHz reference-clock lanes of the expansion group's x1 PCI Express link and the
two receive lanes of its x2 link.  The data lanes are PCIe Gen3, 8 GT/s per lane.
Route every net below as part of a controlled-impedance differential pair with a nominal differential
impedance of 85 ohm, and keep the P and N electrical lengths of each pair matched from pad to pad.  A leg's
length is its track copper outside the endpoint pads and via lands plus each via barrel through the stack-up.

## Files

- `starter/jetson-agx-thor-baseboard.kicad_pcb` - the board with all copper of the 10 target nets removed.
  Component placement is fixed and locked.  Every other net, zone and plane is unchanged and must stay that way.
- `starter/jetson-agx-thor-baseboard.kicad_pro` - the KiCad project (net classes).
- `starter/jetson-agx-thor-baseboard.kicad_dru` - the custom design rules.

## Nets to route

| Link | Side | Net | From | To |
|---|---|---|---|---|
| C2x1 RX0 | receive lane | `/Expansion connector/PCIe_{C2x1}.RX0+` | J1 pad B21 (F.Cu) | R351 pad 1 (F.Cu) |
| C2x1 RX0 | receive lane | `/Expansion connector/PCIe_{C2x1}.RX0-` | J1 pad B20 (F.Cu) | R49 pad 1 (F.Cu) |
| C2x1 TX0 | transmit lane | `/Expansion connector/PCIe_{C2x1}.TX0+` | J1 pad K21 (F.Cu) | C213 pad 1 (B.Cu) |
| C2x1 TX0 | transmit lane | `/Expansion connector/PCIe_{C2x1}.TX0-` | J1 pad K20 (F.Cu) | C214 pad 1 (B.Cu) |
| C2x1 CLK | reference clock | `/Expansion connector/PCIe_{C2x1}.CLK+` | R201 pad 1 (B.Cu) | J18 pad Z33 (B.Cu) |
| C2x1 CLK | reference clock | `/Expansion connector/PCIe_{C2x1}.CLK-` | R202 pad 1 (B.Cu) | J18 pad Z32 (B.Cu) |
| C3x2 RX0 | receive lane | `/Expansion connector/PCIe_{C3x2}.RX0+` | J1 pad B12 (F.Cu) | J18 pad Y26 (B.Cu) |
| C3x2 RX0 | receive lane | `/Expansion connector/PCIe_{C3x2}.RX0-` | J1 pad B13 (F.Cu) | J18 pad Y27 (B.Cu) |
| C3x2 RX1 | receive lane | `/Expansion connector/PCIe_{C3x2}.RX1+` | J1 pad D12 (F.Cu) | J18 pad Y30 (B.Cu) |
| C3x2 RX1 | receive lane | `/Expansion connector/PCIe_{C3x2}.RX1-` | J1 pad D13 (F.Cu) | J18 pad Y31 (B.Cu) |

## Stack-up

The stack-up is stored in the board file.  Copper layers top to bottom, with the dielectric below each one:

| Copper | Below it |
|---|---|
| F.Cu | 0.088 mm prepreg Isola FR408HR 1080, Er 3.7 |
| In1.Cu | 0.100 mm prepreg Isola FR408HR 1080, Er 3.7 |
| In2.Cu | 0.240 mm prepreg 2 x 0.120 mm Isola FR408HR 2116, Er 3.7 |
| In3.Cu | 0.200 mm core Isola FR408HR core 8 mil, Er 3.7 |
| In4.Cu | 0.240 mm prepreg 2 x 0.120 mm Isola FR408HR 2116, Er 3.7 |
| In5.Cu | 0.200 mm core Isola FR408HR core 8 mil, Er 3.7 |
| In6.Cu | 0.102 mm core Rogers RT/duroid 5880 4 mil, Er 2.2 |
| In7.Cu | 0.102 mm core Rogers RT/duroid 5880 4 mil, Er 2.2 |
| In8.Cu | 0.088 mm prepreg Isola FR408HR 1080, Er 3.7 |
| B.Cu | - |

All copper is 35 um; solder mask is 10 um on both sides; loss tangent is 0.02.  The finished board thickness is
1.709 mm.  Impedance is evaluated with a 2-D field solve of this stack-up at nominal values (thicknesses and Er
as listed, no solder mask, no etch or tolerance).

## Impedance acceptance

For each target net, impedance is evaluated at fixed physical intervals along the routed pair from the actual
nominal width, gap and stack-up above (2-D field solve, no solder mask, etch or tolerance).  Intervals within the
1.5 mm connector breakout zones or within 0.5 mm of a target-net pad or via (fan-out) are not counted.  The share
of each net's checked length within each band of the 85 ohm target must be at least:

| Relative error from 85 ohm | Minimum share of checked length |
|---|---|
| 1% | 97.1% |
| 5% | 100.0% |
| 10% | 100.0% |

The shares are length-weighted and measured independently of how the copper is split into segments.

## What you may change

- Add tracks (straight or arc) and vias on the 10 target nets, and GND vias.
- Everything else stays exactly as it is: footprints and pads, every other net's tracks and vias, existing GND
  vias, zones and rule areas, the stack-up, the board outline and the net list.
- The board is built with through vias only (F.Cu to B.Cu); new vias must be through vias too.

## Deliverable and acceptance

Edit a copy of the starter board and return it with its project and rules files.  Only copper on the 10 target
nets (and added GND vias) may differ from the starter.

1. Every target net must be one complete copper connection between the endpoints above, with no unconnected pad.
2. The finished board must pass KiCad 9 DRC with the provided rules after a zone refill
   (`pcbnew.ZONE_FILLER(board).Fill(board.Zones())`, save, then `kicad-cli pcb drc`).  The starting board
   already has unrelated errors and warnings; only new errors count.
3. The routing is then reviewed for signal integrity using the actual stack-up and routed geometry, not by
   comparison with any reference layout.  Passing DRC alone is not sufficient.
## Where the files are and how to work (this computer is only a terminal to the container)
- The workspace described above (`/sandbox/workspace`: `jetson-agx-thor-baseboard.kicad_pcb`, `jetson-agx-thor-baseboard.kicad_pro`, `jetson-agx-thor-baseboard.kicad_dru`, `LICENSE`, `starter/` (untouched copies))
  is **not on this computer**. It is the working directory of a Linux container with KiCad 9 (`kicad-cli` and the
  `pcbnew` Python module), openEMS / CSXCAD, and Python 3 (numpy, scipy, scikit-rf). The container has 2 CPU cores,
  3 GB of memory and no network.
- Run a shell command there with `./pod 'command'` (prefer single quotes; it returns the exit code, the last 20,000
  characters of stdout and the last 5,000 of stderr; a command is killed after 300 s). Copy a local file into the
  container's working directory with `./pod-put LOCAL_FILE REMOTE_NAME`.
- This computer has no KiCad. Use this local directory only for notes and scripts you want to copy over. Do not
  read or search any other directory on this computer, and do not use the internet.
- `./pod` and `./pod-put` are the only way to reach the container: do not call `curl`, `nc` or the bridge URL
  yourself, and do not write or read files outside this local directory (not even `/tmp`). To bring a large output
  back, print it in pieces of under 20,000 characters (for example with `head -c` / `tail -c`).
- The deliverable is `/sandbox/workspace/jetson-agx-thor-baseboard.kicad_pcb` in the container, with `jetson-agx-thor-baseboard.kicad_pro`, `jetson-agx-thor-baseboard.kicad_dru` next to it. It is graded in a fresh
  container exactly as it stands when you finish or when your budget ends, so keep your best board saved there at
  all times.
- Container disk: `/sandbox` holds at most 2 GB and `/tmp` at most 1 GB; going over either wipes the container. The
  board is large, so keep few copies and delete scratch boards and reports you no longer need.
- Budget: at most 300 replies, 1,500,000 output tokens in total, $60.00 of model use at
  list prices ($8 per million input tokens, $0.40 per million cached input tokens, $40 per million output tokens) and 360 minutes of working time. If the reply or output-token budget runs out, you
  get 3 more replies only to write your best result into the deliverable.