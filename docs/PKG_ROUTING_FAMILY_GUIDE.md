# Package / PCB SI routing tasks: family guide and tool recipes

For an author model (Claude Sonnet 5.5) building a new task in the PKG-SI-1 family: route a high-speed signal on
a package substrate or PCB in KiCad, graded by a hidden signal-integrity review. Read
`docs/TASK_AUTHORING_GUIDE.md` first (method, fairness rules, lever proof, audit); this file is the hands-on part:
how the family's code is laid out, what to reuse, and exact commands for the tools and simulators.

Your working rules: work only inside your own task folder `tasks/<your_task>/` (and `/tmp` scratch); use at most
two worker pods at a time (each `sbx.py` / `grade_controls.py` call claims one, so run them one after another,
never in the background) and never delete pods you did not create; never start paid model runs (Claude, Neon,
Astra, OpenRouter); never commit or push. Report progress after each gate in a few lines.

---

## 1. Start from the template

The most complete member is `tasks/pkg_substrate_route_v3/`. Copy it, without its run artefacts:

```bash
rsync -a --exclude v1_attempts --exclude v2_attempts --exclude astra_probes_v3 --exclude astra_review_v3 \
  --exclude build_staging --exclude __pycache__ --exclude 'ASTRA_BRIEF*' --exclude 'PROPOSAL*' --exclude 'GUIDE_REVIEW.md' \
  --exclude RESULTS.md tasks/pkg_substrate_route_v3/ tasks/<your_task>/
```

The copy also contains v3's built `bundle/` and `controls/` (stale until you run `build.py`, which regenerates them),
`dev/`, `dev_2d/` (solver validation) and `dev_3d/` (the openEMS model and its results).

| File | What it does | Change it? |
|---|---|---|
| `geometry.py` | Stackup (`LAYERS`), design rules, placement of bumps/balls/PTHs, artwork constants, graded targets. | Yes: your design. |
| `board_gen.py` | Writes KiCad boards as text: `Board` primitives, `add_bump_end` / `add_core_end` / `add_pair`, locked objects, artwork (`degas_hole_centres`, `vent_slot_polygons`), reference routes (`golden_board`), `RULES_TEXT`, `project_json`. | Yes. |
| `build.py` | Builds starter, reference and controls; refills and re-saves them in a pod; writes `bundle/`, `controls/`, `controls_expected.json`; `grader_constants()` writes `oracle/constants.json`. | Controls and constants. |
| `oracle_src/oracle_grade.py` | Grader entry: load, integrity, refill + DRC, route checks. Prints eelib JSON last. | Only the checks you change. |
| `oracle_src/substrate_checks.py` | Reusable checks (below). | Reuse; extend carefully. |
| `zdiff2d.py` | 2D finite-difference field solver (stripline / microstrip, pair or single strip). | No. |
| `dev_3d/transition_sim.py` | openEMS model of the PTH-to-ball transition (geometry built in for v3's placement). | Feed your placement with `--geometry` (section 7). |
| `task_prompt.md`, `env_*.md` | Solver prompt; per-harness environment sections. | Yes (prompt); env files as is. |
| `bundle/oracle/REVIEW_RULES.md` | Hidden: every graded review criterion with source, threshold and its control (the stage-2 judge requires it; the PKG-SI-1 bundles predate this). Have `build.py` copy it into `oracle/`. | Write it. |

Known template weaknesses (Astra, 2026-12-01; fix them in your copy): the integrity snapshot sorts zone vertices and
drops interior holes, compares vias without full per-layer padstacks, and compares the stackup without layer names,
so distinct copper can share a snapshot (compare ordered contours with holes, full padstacks, multiplicities, named
layers); a DRC timeout or missing report becomes an oracle exception that scores zero (report it as infrastructure);
arcs are capped at 32 chords (measurements on large arcs depend on subdivision); window scans are quadratic in failing
samples.

Reusable checks in `substrate_checks.py` (copy them, do not re-implement): `load_with_project`, `refill_and_drc`,
`snapshot` + `integrity_problems` (locked-object integrity, including footprint children and stackup),
`build_net_graph` + `simple_path_report` (one unbranched chain per net, segmentation- and arc-invariant),
`route_samples` (5 um samples along the route), `coupling_report` (coupled fraction, coupled impedance budget,
uncoupled-arm screen), `reference_plane_support` (trace metal over filled plane copper), `ball_cutout_coverage`,
`sharpest_corner_deg`, `jog_run_lengths`, `new_via_problems`, `gnd_jog_problems`, `worst_window_length`.

## 2. Running code in a worker pod (the only place KiCad and the solvers exist)

The Mac's `.venv` has no numpy, pcbnew or openEMS. Everything numeric or KiCad runs in a pod:

```bash
mkdir -p /tmp/<job> && cp tasks/<your_task>/zdiff2d.py my_script.py /tmp/<job>/
.venv/bin/python scripts/sbx.py /tmp/<job> "python3 my_script.py" --timeout 600 --pull /tmp/<job>/pulled
```

- The directory is uploaded to `w/` in a fresh pod; the command runs there; the pod is deleted afterwards.
- `--pull LOCALDIR` copies back what the command wrote to `./out/`, and it requires that folder to exist: if the
  command creates no `./out/`, the call fails with `HTTP 404 {"error": "no such dir"}` and the command's stdout is not
  printed (sbx prints stdout only after the pull). Either `os.makedirs("out", exist_ok=True)` in your script or omit
  `--pull` when stdout is all you need.
- Pod image: KiCad 9 (`pcbnew`, `kicad-cli`), Python 3 with numpy, scipy, scikit-rf, openEMS + CSXCAD. 2 CPUs, 2 GB,
  no network.
- Every command is killed at about 900 s. Keep jobs under that or split them.
- Print results as JSON on the last stdout line; parse that, not free text.

## 3. 2D field solver (impedance, coupling)

```python
import json, zdiff2d as z
# stripline: width, edge gap, copper thickness, dielectric below strip, dielectric above strip, Dk (all mm)
# both return dicts: differential_impedance -> z_diff_ohm, z_odd_ohm, z_even_ohm, eps_eff_odd, eps_eff_even;
# single_ended_impedance -> z0_ohm, eps_eff
pair = z.differential_impedance(0.019, 0.047, 0.015, 0.030, 0.030, 3.3)          # z_diff_ohm 94.54
arm = z.single_ended_impedance(0.025, 0.015, 0.030, 0.030, 3.3)                    # z0_ohm 46.89
open_top = z.single_ended_impedance(0.035, 0.015, 0.075, 0.0, 3.3, structure="microstrip")
fine = z.differential_impedance(0.019, 0.047, 0.015, 0.030, 0.030, 3.3, grid_refinement=2)  # convergence check
print(json.dumps({"pair": pair, "arm": arm, "open_top": open_top, "fine": fine}))
```

Tips:
- Validated against Cohn / Hammerstad within about 0.6 % (`dev_2d/VALIDATION.md`); always run a `grid_refinement=2`
  check on the values you base a limit on and report both.
- A one-plane relief (a void in one reference plane) is modelled as a larger dielectric height on that side (to the
  next solid plane), or as microstrip with the open side in air for a conservative bound.
- Sweep width and gap together (a table) to find in-band geometries; record the table in `DESIGN.md`.
- Solves take seconds each; cache them by rounded geometry. Reference table (15 um copper, 30 um ABF each side,
  Dk 3.3; z_diff in ohm for gaps 30 / 45 / 60 um): width 15 um 90.1 / 100.2 / 105.4; 20 um 83.5 / 92.3 / 96.7;
  25 um 78.0 / 85.7 / 89.5. `grid_refinement=2` moved 94.54 to 94.61 ohm.

## 4. KiCad: generate, refill, save, DRC

Generate boards as text with `board_gen.py`, then let KiCad itself refill and save them so the shipped files are
exactly what KiCad writes. `build.py` does this; its `REFILL_SCRIPT` is the pattern:

```python
import pcbnew, shutil
shutil.copy("substrate.kicad_pro", NAME + ".kicad_pro")     # KiCad reads rules from <board name>.kicad_pro
shutil.copy("substrate.kicad_dru", NAME + ".kicad_dru")
board = pcbnew.LoadBoard(NAME + ".kicad_pcb")
pcbnew.ZONE_FILLER(board).Fill(board.Zones())
pcbnew.SaveBoard("out/" + NAME + ".kicad_pcb", board)
```

DRC (after a refill; `kicad-cli` has no refill flag):

```bash
kicad-cli pcb drc --severity-all --format json -o out/drc.json substrate.kicad_pcb
```

Gotchas that cost hours:
- The text format is KiCad 7 (`(version 20221018)`), which KiCad 9 reads. Tracks, vias and zones take a bare
  `(net N)`; pads take `(net N "name")` (`board_gen.net_number` vs `net_ref`).
- `pcbnew.SaveBoard` can rewrite the `.kicad_pro` next to the board: keep a pristine copy and restore it.
- Zone fill knocks copper back from other-net objects by the project clearance; set `min_hole_clearance` small so GND
  microvias inside a plane still connect (v1 bug).
- KiCad 9's Python API needs a layer argument for pad size/shape/offset and via width; read the stackup from the
  file text, not the API.
- A plane on a layer with no via to the rest of GND is "unconnected": stitch it.
- Custom DRC rules go in the `.kicad_dru` (`RULES_TEXT`); conditions can test `A.NetName`, `A.Layer`,
  `A.intersectsArea('NAME')` with a named rule area (v3's `VENT_FIELD`).

## 5. Build, grade, iterate

```bash
.venv/bin/python tasks/<your_task>/build.py                       # refill in a pod; writes bundle/, controls/
.venv/bin/python scripts/grade_controls.py tasks/<your_task>/bundle tasks/<your_task>/controls \
  --timeout 800 --json /tmp/<your_task>_controls.json             # each control graded in a fresh pod
.venv/bin/python scripts/grade_controls.py tasks/<your_task>/bundle tasks/<your_task>/controls \
  --only golden --timeout 800 --json /tmp/<your_task>_golden.json  # one control
```

`build.py` takes no arguments (it builds its own folder), takes a few seconds, prints harmless wx "Debug" lines from
pcbnew, and ends with "bundle and N controls written". It writes `controls_expected.json` from the expectation
strings in `control_boards()`: change expectations there, never by hand in the JSON.

Then compare each control's failing checks with `controls_expected.json` (exact fault sets) and read the reference's
margins (`checks[].margin`; every graded inequality >= 10 %). Iterate: change the generator, rebuild, regrade all.
A control that fails DRC instead of its target check is usually a geometry clash (a locked via, a hole, the edge):
find it by measuring distances in the `Board` object before refilling.

## 6. Proving the lever binds (corridor sweep)

Copy `tasks/pkg_substrate_route_v3/astra_probes_v3/corridors.py` and `trial.py` into `tasks/<your_task>/probes/` (a
direct child of the task folder: they import the task's `board_gen`, `geometry` and `build` through `HERE.parent`)
and run them locally with `.venv/bin/python` (they need only `eelib` from `docker/`, no pod; 0.1 s). Remove the
`archive()` call in `corridors.py`'s `__main__` (it reads v1/v2 attempt folders); `certificate()` is the proof and
`fanout()` reports via spacing and jogs. `trial.py` hard-codes v3's artwork (webs at 0.24 + 0.16 i, x 2.55-3.05,
indices 18-19 replaced by the clock passage 3.1475-3.2525): rewrite it for your artwork. On v3 it reports 21 ordinary
38 um webs plus the 30 um clock passage at 3.185-3.215 mm. The script parses the serialized starter with eelib's
s-expression reader, takes transverse cuts across the strip that separates sources from destinations, intersects the
reference planes, subtracts voids and locked copper plus clearance, and lists the surviving intervals in exact
rational arithmetic. Report every interval and why it cannot carry the routed geometry. Add a stated DRC rule for
any layer-hop bypass and show the rule fires (a `layer_hop` negative control).

## 7. 3D full-wave (openEMS): evidence, rarely a gate

`dev_3d/transition_sim.py` models the PTH -> microvias -> ball transition with lumped ports and PML walls and prints a
summary (TDR minimum, S11/S21 at chosen frequencies).

```bash
mkdir -p /tmp/em && cp tasks/<your_task>/dev_3d/transition_sim.py /tmp/em/
.venv/bin/python scripts/sbx.py /tmp/em "python3 transition_sim.py --setup-only --tag probe" --timeout 120 --pull /tmp/em/out
.venv/bin/python scripts/sbx.py /tmp/em "python3 transition_sim.py --tag base" --timeout 880 --pull /tmp/em/out
.venv/bin/python scripts/sbx.py /tmp/em "python3 transition_sim.py --no-cutout --tag nocut" --timeout 880 --pull /tmp/em/out
```

Tips:
- Run `--setup-only` first to see the cell count; stay under about 3 M cells for 2 GB. The default v3 geometry is
  0.56 M cells and solves in about 18 s (TDR minimum 64.38 ohm, 209 MB peak); finer meshes took 40-280 s at up to
  2.7 M cells. The geometry is built in for v3's PTH and ball placement: for a new layout dump it with
  `--write-geometry geom.json`, edit the positions, and run with `--geometry geom.json`.
- Compare designs that differ in one feature and repeat at `--mesh-scale 0.7`: if refinement moves the result as
  much as the feature does, the effect is not resolvable and must not become a limit (return vias: 0.59 ohm effect,
  2.04 ohm from refinement).
- Use 3D results as the physical justification for a geometric rule (v1's ball-pad cutout: TDR minimum 55 ohm without,
  64 ohm with) rather than as a pass/fail gate, unless good and bad designs are separated by a clear margin.
- `--write-geometry` dumps the default geometry as JSON; `--geometry` feeds a solver's actual positions.

## 8. What makes this family hard (design space)

Levers that bind for real: plane artwork that removes the easy corridor (holes, slots) so the pair must split, taper
or change width/gap; reference changes along the route; via-field breakouts with clearance limits; skew that must be
corrected locally, not at the far end; impedance held through transitions. Levers that did not: hidden thresholds
(return-via radius), knife-edges at stated values, obstacles with a bypass. Name the contested case your lever
creates (v3: a coupled crossing of a one-plane slot stays near 97 ohm) and decide in `DESIGN.md` how it is graded.

## 9. Hand-back

Everything in section 12 of `docs/TASK_AUTHORING_GUIDE.md`, plus the commands you ran and their outputs (JSON) for the
field-solver tables, the corridor sweep, any 3D runs and the control grades.

## 10. Tasks cut from a real KiCad board (learned on JETSON-PCIE-1, 12-02)

Full notes, with the turns where each was hit: `tasks/_ergo_author_jetson/LESSONS.md`. In short:
- Gold is the real routing; calibrate every limit on it first (both authors' first gold grades failed). The real
  geometry is not at nominal impedance in a 2D model, so bands must be wide; breakouts and short connector fan-outs are
  reported, not impedance-graded; a void next to another net's via is that via's antipad; a stripline with one intact
  plane counts as supported.
- Never borrow a threshold from another net class; use the class's own rule or DRC.
- KiCad 9: `GetTracks()`; cast duplicated items before `SetNetCode`; `kicad-cli pcb drc` has no `--exit-code` (parse
  the JSON against the unmodified board's baseline); `.kicad_dru` needs a string-aware parser; no `shapely` in the pod.
- Large boards (36 MB): no fine point sampling (use zone outlines + coarse grid + cache), grade serially, keep the
  grade under a minute, and check every copy limit (deliverable pulls were capped at 16 MB, now 64 MB).
- `eelib.Grader.finish()` exits: capture results before it. Keep timings out of grade output.
- Verification is gold passes + blacked-out starter fails + harness stage 1. Do not build broken variants (negative
  controls) or an alternate route for real-board tasks unless asked (user's call, 12-02).
