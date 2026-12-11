# Route PCIE0_TX0 on the Jetson Orin baseboard

Route a high speed differential signal (PCIE0_TX0) from the module connector pads to the M.2 connector pads on this
board. The board stack up and initial design have been provided to you; make sure you follow best practices for
signal integrity.

## The signal

PCIE0_TX0 is lane 0 of the transmit direction of the Jetson module's PCI Express x4 link to the NVMe SSD slot. It is
two connections per side of the pair:

| Net | From | To |
|---|---|---|
| `PCIE0_TX0_P` | module socket J15 pad 136 (F.Cu) | AC-coupling capacitor C13 pad 2 (B.Cu) |
| `PCIE0_TX0_N` | module socket J15 pad 134 (F.Cu) | AC-coupling capacitor C17 pad 2 (B.Cu) |
| `/M.2/C_PCIE0_TX0_P` | C13 pad 1 (B.Cu) | M.2 Key M socket J2 pad 49 (B.Cu) |
| `/M.2/C_PCIE0_TX0_N` | C17 pad 1 (B.Cu) | J2 pad 47 (B.Cu) |

The tracks and vias of these four nets have been removed; every other part of the board is the original design.

## What is in the workspace (`/sandbox/workspace`)

- `jetson-orin-baseboard.kicad_pcb`: the board (KiCad 9 opens it; the file is plain text, about 36 MB). The stack-up
  is stored in the file (Board Setup -> Physical Stackup); copper layers top to bottom:

| Copper | Below it |
|---|---|
| F.Cu | 0.12 mm prepreg PR2116, Er 4.3 |
| In1.Cu | 0.20 mm core FR4, Er 4.39 |
| In2.Cu | 0.24 mm prepreg (2 x PR2116), Er 4.39 |
| In3.Cu | 0.20 mm core FR4, Er 4.39 |
| In4.Cu | 0.24 mm prepreg (2 x PR2116), Er 4.39 |
| In5.Cu | 0.20 mm core FR4, Er 4.39 |
| In6.Cu | 0.12 mm prepreg PR2116, Er 4.3 |
| B.Cu | - |

  All copper 35 um; solder mask 10 um on both sides; loss tangent 0.02. Impedance is evaluated with a 2-D field
  solve of this stack-up at nominal values (thicknesses and Er as listed, no solder mask, no etch or tolerance).
- `jetson-orin-baseboard.kicad_pro`, `jetson-orin-baseboard.kicad_dru`: the board's design rules. `kicad-cli` and
  `pcbnew` read them from the files that share the board's name; keep the names.
- `LICENSE`, `ATTRIBUTION.md`: the board is Antmicro's open hardware design (Apache-2.0).

## What you may change

- Add tracks (straight or arc) and vias on the four nets above, and GND vias.
- Everything else stays exactly as it is: footprints and pads, every other net's tracks and vias, existing GND vias,
  zones and rule areas, the stack-up, the board outline, the net list.
- The board is built with through vias only (F.Cu to B.Cu); new vias must be through vias too.

## Deliverable and acceptance

Edit `/sandbox/workspace/jetson-orin-baseboard.kicad_pcb` in place. It is graded in a fresh container exactly as it
stands when you finish.

1. It must pass KiCad 9 DRC with the provided rules after a zone refill (`pcbnew.ZONE_FILLER(board).Fill(board.Zones())`,
   save, then `kicad-cli pcb drc`): no unconnected items and no DRC error that the unmodified starting board does not
   already have (the original design has a few errors and many warnings in places you do not need to touch; only new
   ones count).
2. Acceptance is then decided by an engineering review of the routing whose criteria are not listed here; no checker
   for it is provided, and a layout can pass DRC and still be rejected.

The tools in your environment include `kicad-cli` and KiCad 9's `pcbnew` Python module, Python 3 with numpy, scipy
and scikit-rf, and openEMS with its Python interface.

## Where the files are and how to work (this computer is only a terminal to the container)
- The workspace described above (`/sandbox/workspace`: `jetson-orin-baseboard.kicad_pcb`,
  `jetson-orin-baseboard.kicad_pro`, `jetson-orin-baseboard.kicad_dru`, `LICENSE`, `ATTRIBUTION.md`) is **not on this
  computer**. It is the working directory of a Linux container with KiCad 9 (`kicad-cli` and the `pcbnew` Python
  module), openEMS / CSXCAD, and Python 3 (numpy, scipy, scikit-rf). The container has 2 CPU cores, 3 GB of memory
  and no network.
- Run a shell command there with `./pod 'command'` (prefer single quotes; it returns the exit code, the last 20,000
  characters of stdout and the last 5,000 of stderr; a command is killed after 300 s). Copy a local file into the
  container's working directory with `./pod-put LOCAL_FILE REMOTE_NAME`.
- This computer has no KiCad. Use this local directory only for notes and scripts you want to copy over. Do not
  read or search any other directory on this computer, and do not use the internet.
- `./pod` and `./pod-put` are the only way to reach the container: do not call `curl`, `nc` or the bridge URL
  yourself, and do not write or read files outside this local directory (not even `/tmp`). To bring a large output
  back, print it in pieces of under 20,000 characters (for example with `head -c` / `tail -c`).
- The deliverable is `/sandbox/workspace/jetson-orin-baseboard.kicad_pcb` in the container. It is graded in a fresh
  container exactly as it stands when you finish or when your budget ends, so keep your best board saved there at
  all times.
- Budget: at most 80 replies, 600,000 output tokens in total, $16.50 of model use at list prices ($8 per million input
  tokens, $0.20 per million cached input tokens, $10 / $16 per million 5-minute / 1-hour cache writes, $40 per million
  output tokens) and 360 minutes of working time. If the reply or output-token budget runs out, you get 3 more replies
  only to write your best result into the deliverable.