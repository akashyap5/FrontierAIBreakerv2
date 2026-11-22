# Length-matched bus across a split-plane bridge (high-speed PCB routing)

A 5-bit source-synchronous bus (`D0`, `D1`, `CLK`, `D2`, `D3`) must be routed on the top copper layer of
`board.kicad_pcb` from the driver **U1** (left) to the connector **J1** (right). The board is
50 mm x 30 mm; coordinates are millimetres, x to the right, y downward. Nothing is routed yet.

The layer under the signals is a ground plane that is **split by a moat** running top to bottom at
x = 23..25 mm. The two halves are joined only by a **bridge** at y = 13.3..16.7 mm.
A high-speed signal must keep an unbroken return path, so every signal has to cross the moat over the
bridge. The moat is listed in `constraints.json` as two forbidden rectangles `plane_voids`
(`[x0, y0, x1, y1]`) and is drawn on layer `Dwgs.User` for reference.

## Your deliverable
Edit **`board.kicad_pcb`**: add `(segment ...)` tracks so that each of the five nets is connected from its
U1 pad to its J1 pad. This is the only file that is graded.

## Rules (all are checked; every number is also in `constraints.json`)
1. **Do not change** footprints, pads, the net list or the board outline.
2. Only **straight track segments on `F.Cu`** belonging to the five signal nets. No vias, no zones, no arc
   tracks, no other layers.
3. **Track width exactly 0.2 mm** (controlled impedance).
4. **KiCad DRC clean** under `board.kicad_dru`: zero errors and zero unconnected nets (warnings are
   ignored). The rule file enforces 0.2 mm copper clearance, 0.3 mm clearance to the mounting hole **H1**
   and 0.5 mm to the board edge.
5. **One unbranched chain per net**: the segments of a net form a single path whose two ends are exactly on
   the centres of its two pads (within 0.005 mm). Consecutive segments must share end points exactly. No
   stubs, forks or loops.
6. **Every segment runs at a multiple of 45 degrees** (horizontal, vertical or diagonal), and **no bend is
   sharper than a right angle**: where two segments meet, the interior angle between them must be at least
   90 degrees (a track may not fold back on itself).
7. **Crosstalk spacing**: the edge-to-edge distance between tracks of two *different* signal nets must be at
   least **0.4 mm** everywhere.
8. **Meander spacing**: two segments of the *same* net that do not share an end point must be at least
   **0.4 mm** apart edge to edge. (So a jog, chamfer or detour leg shorter than 0.6 mm
   between two other segments is not allowed.)
9. **Return path**: no track copper may come closer than **0.2 mm** to either `plane_voids` rectangle
   (edge of copper to edge of rectangle).
10. **Length matching**: the routed length of a net is the sum of its segment lengths. The longest and the
    shortest of the five nets may differ by at most **0.1 mm**.
11. **Length budget**: no net may be longer than **44.6 mm**.

Edge-to-edge distance means centre-line distance minus half of each track width.

## How to check your work
KiCad's design-rule check is available for rule 4:
```
kicad-cli pcb drc --format json --severity-all --units mm --output drc.json board.kicad_pcb
```
(`board.kicad_dru` next to the board is applied automatically; `eelib.kicad_drc("board.kicad_pcb", "board.kicad_dru")`
wraps the same command and returns the violations as a dict.) **No checker is provided for rules 5-11.** The
grader measures them exactly as defined above, so verify them yourself before you submit.

## Board file notes
- A track is `(segment (start X Y) (end X Y) (width 0.2) (layer "F.Cu") (net N))` placed before the final
  `)` of the file; `N` is the net number from the `(net N "NAME")` lines near the top.
- Pad centres are the footprint position plus the pad offset; `python3 -c "import eelib; print(eelib.kicad_pads('board.kicad_pcb'))"`
  lists them in absolute coordinates.
