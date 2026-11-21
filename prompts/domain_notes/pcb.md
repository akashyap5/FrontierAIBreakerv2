Tool: KiCad 9.0 `kicad-cli pcb drc`. Task family: the solver edits a small PCB text file so that it
passes Design Rule Check under a locked rule set, without moving parts or changing connectivity.

Bundle shape (use exactly these names):
- `workspace/board.kicad_pcb`  starter board with planted problems (the ONLY submission file)
- `workspace/board.kicad_dru`  the rule set, shown to the solver so it can run DRC itself
- `oracle/board.kicad_dru`     byte-identical locked copy used by the grader
- `oracle/board_original.kicad_pcb`  byte-identical copy of the starter, for integrity comparison
- `reference_solution/board.kicad_pcb`  the corrected board
- `meta.json` "sanity_cmd": "kicad-cli pcb drc --format json --severity-all --output /tmp/drc.json board.kicad_pcb"
  (exits 0 for starter and reference alike; it only proves the board loads)

Board file format — write it by hand in this VERIFIED minimal form (KiCad 9 loads it). Coordinates are
millimetres, y grows downward. Keep the board tiny: 3-6 two-pad parts, 2-5 nets, single layer F.Cu.

```
(kicad_pcb (version 20221018) (generator "pcbnew")
  (general (thickness 1.6))
  (paper "A4")
  (layers
    (0 "F.Cu" signal)
    (31 "B.Cu" signal)
    (36 "B.SilkS" user)
    (37 "F.SilkS" user)
    (38 "B.Mask" user)
    (39 "F.Mask" user)
    (44 "Edge.Cuts" user)
    (49 "F.Fab" user)
  )
  (setup (pad_to_mask_clearance 0))
  (net 0 "")
  (net 1 "VIN")
  (net 2 "VOUT")
  (net 3 "GND")
  (gr_rect (start 0 0) (end 30 20) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts"))
  (footprint "R_0805" (layer "F.Cu") (at 8 6)
    (fp_text reference "R1" (at 0 -1.6) (layer "F.SilkS") (effects (font (size 0.8 0.8) (thickness 0.12))))
    (fp_text value "10k" (at 0 1.6) (layer "F.Fab") (effects (font (size 0.8 0.8) (thickness 0.12))))
    (pad "1" smd rect (at -1 0) (size 1 1.2) (layers "F.Cu" "F.Mask") (net 1 "VIN"))
    (pad "2" smd rect (at 1 0) (size 1 1.2) (layers "F.Cu" "F.Mask") (net 2 "VOUT")))
  (segment (start 9 6) (end 21 6) (width 0.3) (layer "F.Cu") (net 2))
)
```
- A footprint at `(at X Y)` with pads at `(at -1 0)` and `(at 1 0)` has pad centres at (X-1, Y) and (X+1, Y).
  A track connects to a pad only if its end point lies inside the pad rectangle; end tracks exactly on
  pad centres. Two segments join only if they share an end point exactly.
- `(segment ... (net N))` uses the net NUMBER; pads use `(net N "NAME")`. They must agree.
- Keep every pad and track at least 1 mm inside the board outline, keep unrelated pads at least 1.5 mm
  apart, and do not let reference/value texts overlap pads of other parts.
- Work out every coordinate explicitly. Before finalising, list each track of the reference and check:
  both end points coincide with a pad centre or another track end of the SAME net, and its distance to
  every pad/track of a DIFFERENT net is at least clearance + margin.

Rule file (`.kicad_dru`) — verified syntax:
```
(version 1)
(rule "min_track_width" (constraint track_width (min 0.25mm)))
(rule "min_clearance"   (constraint clearance (min 0.2mm)))
(rule "power_width" (condition "A.NetName == 'VIN'") (constraint track_width (min 0.5mm)))
```
A `.kicad_dru` next to `board.kicad_pcb` (same base name) is applied automatically by kicad-cli.

Planted problems that DRC reports as errors (pick per the levers and difficulty): a track narrower than
the minimum (`track_width`), a track too close to copper of another net (`clearance`), a net left
partly unrouted (`unconnected_items`), a track touching another net (`shorting_items`).
Warnings such as `track_dangling` must not be graded.

Grader — use exactly this shape (helpers are verified):
```python
import os, sys, eelib
HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, "oracle", "board.kicad_dru")
ORIG = os.path.join(HERE, "oracle", "board_original.kicad_pcb")

def main(g):
    f = os.path.join(os.path.abspath(sys.argv[1]), "board.kicad_pcb")
    if not g.require("file_exists", os.path.isfile(f), "board.kicad_pcb missing"):
        return
    new, old = eelib.kicad_board(f), eelib.kicad_board(ORIG)
    g.require("board_parses", new["ok"], new["error"])
    g.require("footprints_unchanged", new["footprints"] == old["footprints"], "parts were moved, edited or removed")
    g.require("nets_unchanged", new["nets"] == old["nets"], "net list was edited")
    g.require("outline_unchanged", new["outline"] == old["outline"], "board outline was edited")
    g.require("single_layer", all(t["layer"] == "F.Cu" for t in new["tracks"]) and not new["vias"] and not new["zones"],
              "only F.Cu tracks are allowed (no vias, no zones)")
    if any(not c["passed"] for c in g.checks):
        return
    drc = eelib.kicad_drc(f, RULES)
    if not g.require("drc_ran", drc["ok"], drc["error"]):
        return
    g.count("drc_errors", drc["n_errors"], max=0)
    g.count("unconnected_nets", drc["n_unconnected"], max=0)

eelib.guard(main)
```
`eelib.kicad_board(path)` -> {"ok", "error", "nets", "footprints", "tracks": [{"net","width","layer","start","end","length"}],
"vias", "outline", "zones"}; `eelib.kicad_drc(board, rules)` -> {"ok", "error", "violations", "unconnected",
"n_errors", "n_warnings", "n_unconnected"}; `g.count(name, value, max=0)` for integer budgets.
Optional extra numeric limits (e.g. total track length budget, minimum width on a named net) may be added
with `g.check(...)` from `new["tracks"]`, but only if stated in the prompt with units.

The prompt must state: the file to edit, every rule in the .kicad_dru in words with numbers and units,
that DRC errors and unconnected nets must both be zero (warnings are ignored), that footprints, pads,
nets and the outline must not be changed, that only F.Cu tracks may be added/edited/removed (no vias or
zones), and the exact command to run DRC. Do not tell the solver which tracks are wrong or how to fix them.
Trivial baselines: the starter with all `(segment ...)` lines deleted (must fail on unconnected nets).
