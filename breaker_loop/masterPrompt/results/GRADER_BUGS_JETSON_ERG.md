# Grader bugs found in Ergo's JETSON-ERG-1 grader (2026-12-11)

Ergo's grader: `tasks/_ergo_night/jetson_ergo_lean_r1/task_bundle/oracle/pcb_task/oracle_src/` (left unchanged).
Fixed copy: `tasks/_ergo_night/jetson_erg_any_lane/task_bundle/oracle/pcb_task/oracle_src/` (the any-lane task).
See every change with:

```
git diff --no-index tasks/_ergo_night/jetson_ergo_lean_r1/task_bundle/oracle/pcb_task/oracle_src tasks/_ergo_night/jetson_erg_any_lane/task_bundle/oracle/pcb_task/oracle_src
```

Bugs 1-4 together made the impedance and spacing checks wrong on every layer. With them, even the textbook 85 ohm
geometry failed impedance, so no board could pass.

## 1. Impedance solve used dielectric height plus copper thickness

- **Where:** `si_checks.py`, `field_solve()` takes its heights from `layer_dielectric()`. Those heights run from the
  top of one copper layer to the top of the next, so each includes a 35 um copper thickness. The solver
  (`zdiff2d.py`, see its docstring) expects the dielectric alone: from the strip's face to the plane.
- **Effect:** outer layers were solved with h = 0.155 mm instead of 0.12 mm.

  | Geometry (width / gap) | Bug | Fixed |
  |---|---|---|
  | 0.2085 / 0.144 (the true 85 ohm F.Cu pair) | 93.3 ohm | 85.0 ohm |
  | Fable's 0.24 / 0.26 | 96.5 ohm | 85.5 ohm |

- **Fix:** new `dielectric_gaps()` sums only the dielectric entries between two copper layers; `field_solve()` uses
  it.

## 2. Dielectric sub-sheets dropped

- **Where:** `si_checks.py`, `_stackup_heights_cached()` (the first definition), `thickness = float(child[1])`.
- **Problem:** dielectrics 3 and 5 (above In3 and above In5) are two 0.12 mm prepreg sheets each, 0.24 mm in total.
  KiCad lists both thicknesses, and the loop kept only the last. The modelled stack-up was 1.36 mm thick, not about
  1.6 mm.
- **Effect:** In3 was solved with 0.12 mm to In2 instead of 0.24 mm. Fable's In3 pair (0.15 / 0.175) read 75.0 ohm
  instead of 85.2 ohm.
- **Fix:** `thickness += float(child[1])`.

## 3. Added GND vias failed board integrity

- **Where:** `si_checks.py`, `inventory_problems()`. Every non-target copper item had to match the starter
  exactly.
- **Problem:** the task prompt says "Add tracks ... and vias on the 16 target nets, and GND vias", and master rule 21
  requires a GND via beside each signal via. Adding one failed `board_integrity` ("non-target copper changed
  (added 1, removed 0 items)"), and that zeroes every lane.
- **Fix:** `without_added_ground_vias()` ignores GND vias beyond the starter's. Removed or moved GND vias still fail.

## 4. The 2h spacing rule also used copper-inclusive heights

- **Where:** `si_checks.py`, `dielectric_height_to_reference()` (rule 18) used `layer_dielectric()` like bug 1.
- **Effect on the required gap to other signals:**

  | | F.Cu / B.Cu | In3 |
  |---|---|---|
  | With bugs 1 + 2 | 0.31 mm | 0.31 mm |
  | Fixed | 0.24 mm (2 x 0.12) | 0.40 mm (2 x 0.20) |

- **Fix:** uses `dielectric_gaps()`.

## 5. Arcs measured as straight lines (found earlier today)

- **Where:** `si_checks.py`, `net_tracks` and both foreign-segment collectors took a `PCB_ARC` as the straight line
  from its start to its end.
- **Effect:** curved tracks were measured too short, so skew was wrong. On the original routing, skew on lanes 0-3
  went from 0.07-0.28 mm (fail) to 0.00007-0.033 mm (pass) once arcs were measured along the arc.
- **Fix:** `arc_chords()` / `item_chords()` cut each arc into chords of at most 3 degrees.

## 6. Board integrity compared raw file text (found earlier today)

- **Where:** `oracle_grade.py` and `si_checks.py`. The setup and drawings were compared as written in each file.
- **Problem:** saving a board through KiCad's Python API (pcbnew) rewrites plot settings, `tenting`, and the
  formatting of dimension drawings. A board saved by script therefore failed `board_integrity` ("setup changed")
  with nothing really changed. Fable's four-lane board hit this.
- **Fix:** `resaved_copy()` saves both the starter and the submission with the grader's pcbnew and compares those.

## Not a bug: open policy question

The impedance check is pointwise, with a 1.5 mm exemption around J15 and J2 pads only. Where a pair spreads apart to
meet its via pair, the gap widens and that stretch reads high. Through vias cannot sit closer than about 0.575 mm
centre to centre, and the In3 pair is 0.325 mm wide.

- Fable's one-lane TX1 fails only this: 0.9 mm of its 64.6 mm In3 route reads about 96 ohm, at the module-end vias.
- Its capacitor-end fan-out passed, so a short fan-out is achievable.

Decision needed: exempt fan-outs within some distance of signal vias, or keep the check strict.

## Not a grader bug (harness)

Claude's own mistake: testing the grader locally left `__pycache__/*.pyc` in the bundle. `scripts/grade_controls.py`
reads every bundle file as text, so it crashed and the first grade of the one-lane run was void. The files were
removed, and regrades now run with `PYTHONDONTWRITEBYTECODE=1`.

## Results with all fixes

- **One lane (Fable xhigh, TX1, $20.07, 64 replies):** fails only the via fan-out stretch above, so lane score 0. It
  would be 0.25 if fan-outs were exempt.
  Grade file: `breaker_loop/rounds/jetson_erg_any/runs/jetson_erg_any_r1_fable/out/grade.json`.
- **Four lanes (Fable xhigh, $37.49, 56 replies):** lane score 0. Every lane fails skew, spacing (0.21-0.35 mm against
  0.40 mm on In3) and In3 fan-out impedance. Lane 0 also fails M.2-side coupling, and lane 2 a reference-plane gap.
  Grade file: `breaker_loop/rounds/jetson_ergo_lean/runs/jetson_ergo_lean_r1_fable_xhigh/out/regrade_fixed_grader/grade.json`.
