# Authoring hard, fair EE tasks: a guide for an author model

Audience: a model (for example Claude Sonnet 5.5) asked to build a new evaluation task in this repository, end to end,
from a one-paragraph inspiration to a calibrated bundle. A human EE vets the final prompt and hidden rules; another
model (GPT-6.2 Astra) reviews the bundle adversarially. This guide is the method that produced PKG-SI-1
(`tasks/pkg_substrate_route*`, versions v1-v3) and the lessons it cost. Read it all before starting.

Related: the four fairness tests for unspoken rules are in `docs/HIDDEN_REVIEW.md` ("When an unspoken rule is
fair"); lever strategy for analog tasks in `docs/TASKS_AND_PROBLEM_FAMILIES.md` section 9; what counts as a failure
in `docs/FAILURE_DEFINITION.md`; how the harness runs a bundle in `docs/EXECUTION_STACK.md`.

---

## 1. What a good task is

A task is good when all of these hold. If you cannot show one of them with evidence, the task is not finished.

| Property | Meaning | Evidence you must produce |
|---|---|---|
| Hard for a real reason | The target model fails because the problem forces an engineering trade-off it gets wrong, not because of a hidden number it could not guess. | A written trade-off (which limits fight each other) and solver numbers showing a naive design fails. |
| Fair | Every graded rule is one two expert reviewers would agree on, physically justified, with room for a careful design. | Per rule: a citation or measurement, the reference's margin, and a harmless variant that passes. |
| Feasible | A careful expert passes with margin. | A reference design and an independently shaped alternate, each clearing every graded limit by >= 10 %. |
| Visible | The constraint that makes it hard is visible in the inputs (artwork, datasheet, stated rules). | Point to the file and object that shows it. |
| No grader in hand | The solver gets the manufacturing checker (DRC, simulator) but never the review, hidden thresholds or fault key. | The bundle split in section 4; Astra confirms nothing leaks. |
| Deterministic, cheap | Graded in seconds to a few minutes in a 2 CPU / 2 GB pod; same copper, same verdict. | Control grades, timing, invariance controls (section 7). |

Difficulty and fairness pull against each other. Every PKG-SI-1 revision traded one for the other; section 9 shows
how. The aim is a task that is hard *because* it is fair: the honest expert answer is the hard part.

## 2. Workflow at a glance (gates in bold)

1. Inspiration -> research -> design note (`DESIGN.md`): stated / blacked-out / hidden split, lever, evidence.
2. Build the generator, grader and reference (`board_gen.py`/`build.py`/`oracle_src/` or the domain equivalent).
3. **Controls**: every positive passes, every negative fails exactly its target check, in a worker pod.
4. **Adversarial review** by Astra (brief template in section 11). Fix, re-grade controls, repeat until "READY TO RUN".
5. **Freeze**: hash the solver-visible files; never change them after a run starts.
6. Calibration runs: a cheap model, the target model, one or two frontier models. Same limits for all.
7. **Audit** every result: fair / contested / infrastructure / void (section 8). Record in `RESULTS.md`,
   `runs/curation.json` and the dashboard.
8. Iterate (v2, v3...) in a new folder; never edit a task that has run results.

Work in short visible steps and report each gate's outcome; do not plan silently for long.

## 3. Research before designing

- Look up published per-model results for any benchmark you draw from. A lifted task with a public checker is
  usually already solved by frontier models (Analog Design Bench: Astra 148/150). Prefer generated variants with a
  known lever over lifting originals.
- List the domain's best practices from primary sources (application notes, standards, patents, textbooks). For
  each, note whether practitioners agree on it (candidate hidden rule) or argue about it (must be stated or left out).
  PKG-SI-1 left out stacked-vs-staggered microvias, ground-ball shielding and 3W spacing because sources disagree.
- Decide the target model and what it already does unprompted. In PKG-SI-1 every frontier model chose ~100 ohm from
  the stated 100-ohm termination, matched skew to < 0.1 ps and cut plane relief under the ball pads; most used
  45-degree corners (Neon still left a 90-degree bend in 2 of its 3 v1 runs). Hidden rules that match what models
  already do add no difficulty.

## 4. The stated / blacked-out / hidden split

| Category | What goes here | PKG-SI-1 examples |
|---|---|---|
| Stated | Manufacturing rules, allowed edits, locked objects, anything contested or vendor-specific. | line/space, microvia size and stagger, "long routing only on L3", "within VENT_FIELD route only on L3". |
| Blacked out | Targets an expert derives from the context given. Give the context, not the number. | impedance target (only protocol + 100-ohm termination given), skew budget (only the data rate). |
| Hidden | Universally agreed practice, objectively gradable, checked by the review. | trace metal over solid reference planes, ball-pad plane cutout, no corners sharper than 45 degrees, coupled impedance band. |

Rules for hidden criteria:
- Apply the four tests in `docs/HIDDEN_REVIEW.md`: announced, derivable, standard, wide margin. The harness's stage-2
  judge (`prompts/quality_judge_hidden_review.md`) checks them and flags each miss.
- Announce the review plainly in the prompt, in these words or close: "Acceptance is decided by an engineering review
  whose criteria are not listed here; no checker for it is provided; a layout can pass DRC and still be rejected."
  "It goes through an SI review" alone is not enough (the judge flagged exactly that).
- Document every graded hidden criterion in `bundle/oracle/REVIEW_RULES.md` (hidden from the solver): the rule, its
  source, the threshold and why, and the control that tests it. A criterion the grader enforces that is missing from
  this file is a judged unfairness.
- Derivable means from what the prompt gives: if a rule depends on a vendor's guidance (for example a connector's pad
  relief), either give the vendor context in the prompt or make the check informational.
- Never put a hidden limit at a value the prompt states. v1's band was 85-100 ohm with a stated 100-ohm
  termination; a design aimed at exactly 100 ohm failed on 0.15 % solver noise. Use 85-105.
- A threshold must have physical support at the value chosen. Do not cite a general practice to justify a precise
  veto. Compare otherwise identical designs with and without the feature, refine the mesh, and report both changes in
  the same units; keep the measurement informational when numerical uncertainty exceeds the effect. (v1: removing the
  return microvias moved the modelled TDR minimum by 0.59 ohm; mesh refinement alone moved it by 2.04 ohm.) v1 graded "same-span GND return via within 0.30 mm";
  most models placed it at 0.40 mm (one channel pitch) and our own openEMS model showed no measurable effect. That
  check decided most results and was indefensible; it became informational in v2.
- Never put a cutoff where natural designs land, either. List the geometries a competent designer would pick first
  (the obvious width/gap for the target impedance, the obvious via spacing) and keep every graded cutoff well away
  from them on both sides; probe with a few-um shift and require the verdict not to flip. (Sonnet's first PCB task
  defined "coupled" as edge gap <= 0.15 mm while 75/150 um is the textbook 100-ohm pair: a 2 um trunk shift flipped
  the coupled fraction from 66 % to 0 %.) Compare in the tool's integer units with an explicit tolerance, never with
  raw floats at the limit.
- Define criteria physically, not by a proxy that misclassifies legitimate designs: a 75/200 um pair at 104 ohm is a
  differential pair whatever a gap cutoff says. Prefer the electrical quantity (impedance, coupling coefficient) over
  a geometric stand-in, or choose the stand-in so every in-band design is classified correctly.
- Give allowances room for manufacturing-scale slop: a support check that fails on 5 um of lateral overhang is
  measuring placement noise, not practice.
- Beware criteria that measure grid luck: if competent designs land at one lattice pitch, the threshold decides
  whether the model broke off the grid, not whether it knows the practice.
- Keep informational checks (recorded, never failing) for things reviewers want to see but cannot defend as limits.

## 5. Choosing a lever that binds

A lever is the constraint that makes the task hard. It must bind: no route around it, no layer trick, no other
channel. PKG-SI-1 v2 added four holes in the channel every v1 route used; every frontier model simply used another
clean corridor: all three used the same bypass near y = 1.985 mm; Fable and Neon passed and Opus failed only on its
own launch relief. v3 replaced two hole columns by a full-height vent field and proved no bypass exists.

Method:
1. Write down the trade-off in one sentence ("the pair must split onto two 38 um lands, so coupled fraction,
   single-ended arm impedance and skew fight each other").
2. Prove it binds with an exhaustive search over the inputs, not a check against old solutions or a few sampled
   routes (that misses diagonals, edge passages and short layer hops). The cut method used for v3
   (`tasks/pkg_substrate_route_v3/astra_probes_v3/corridors.py`):
   - Start from the serialized starter. Find a strip that separates both sources from both destinations.
   - At each transverse cut, intersect the reference-plane outlines, subtract every plane's voids, then subtract
     locked signal copper and its clearance. Save the surviving intervals. Check the outer edges and any passage
     reserved for existing signals explicitly.
   - Justify coverage between cuts (in v3 all active polygon edges were parallel to the route through the slot flats,
     so the intervals were constant across the strip). Every continuous crossing meets every cut, however it bends or
     doubles back, so the intervals bound every route.
   - Close layer-hop bypasses with a stated, DRC-enforced rule and verify it covers the whole strip.
   - The proof covers routes that need support from both planes; test any partially supported alternative (for
     example a compensated one-plane crossing) separately with a solver and decide in advance how it is graded.
   - The strip must span the whole board (edge to edge), not just the obstacle's extent. Kimi K3.1's task (12-01)
     checked only the channels between its via columns; a coupled pair routed around the block, below the last via,
     passed every check (`tasks/pcb_kimi_authored/JUDGE_REVIEW.md`).
   - Gate: ship a `neg_dodge` control, the most natural design that avoids the lever (around it, over it on another
     layer, through a wider gap), and show it fails the lever's check. If you cannot make it fail, the lever does
     not bind.
3. Show with a solver (field solver, SPICE, openEMS only if its margin is clear) that a naive design fails and a
   careful one passes. Give numbers for both.
4. Size the constraint from the fabrication rules and check realism. In v3: one 25 um arm fits a 38 um land with
   6.5 um each side; two minimum-width traces and their gap need 45 um, so a land carries one trace, not a pair;
   alternating 122 um slots on 320 um pitch per plane keep broad lands on each plane. Cite manufacturing precedent
   and give pitch and remaining copper per plane. Would a real maker or designer produce these inputs? A maze is
   unfair in a different way.
   Alternating degassing slots are plausible; slots aligned on two planes that void 76 % of both planes are not.
5. Predict how known designs (earlier attempts, the strongest model's design) fare on the new inputs.

Levers that worked elsewhere (section 9 of `docs/TASKS_AND_PROBLEM_FAMILIES.md`): limits that fight each other
(stability vs undershoot, power vs noise), mined from the target's last near miss. Levers that did not: a lone
limit with slack, tightening limits a good design already meets, hidden thresholds.

Prove the "clean fail" before claiming it. If the lever says a naive design is electrically bad (for example a
coupled crossing over voids on both reference planes), model that design's local cross-section with the planes that
actually remain (the next planes down, not none) and, if 2D says it is still in band, show the harm in 3D (return loss,
mode conversion) or grade it as contested. Sonnet's both-planes-cut crossing still read ~95 ohm in a 2D slice.

Keep the artwork realistic in its distribution, not only its feature sizes: identical worst-case antipads on every
plane across a full-height ground-free block is artificial; real boards tune antipads per layer and keep ground in
I/O banks. A reviewer will call a uniform maze contrived even when each feature is plausible.

Know the contested case your lever creates. In v3 a pair can cross a single-plane slot coupled and stay in band
(~97 ohm); it fails only the "no metal over adjacent-plane voids" practice rule. Fable and Neon did exactly that,
deliberately, with impedance compensation. Write this case into `DESIGN.md` before the runs, not after.

## 6. Building the bundle

Bundle layout (what `orchestrator/main.py --recheck` and the outside runners read):

```
bundle/
  task_prompt.md            solver-visible prompt
  workspace/                solver-visible files (board, project, DRC rules)
  meta.json                 title, domain, "fairness": "hidden_review", submission_files, sanity_cmd
  oracle_grade.py           hidden grader entry point (prints eelib grading JSON as its last line)
  oracle/                   hidden: grader helpers, constants.json, locked starter copy, project/rules copies
  reference_solution/       hidden: the golden deliverable
```

Also in the task folder (not shipped): `build.py` (generates everything), the generator modules, `controls/`,
`controls_expected.json`, `DESIGN.md`, `RESULTS.md`, `env_<harness>.md` sections for outside runs.

Generator rules:
- Generate every board from code (`board_gen.py`), then load and re-save it with the real tool in a worker pod so the
  shipped files are exactly what the tool writes (KiCad 9 here; refill zones with `pcbnew.ZONE_FILLER`).
- The reference is built by the same code path as the locked parts, so it cannot drift from the starter.
- Constants live in one module (`geometry.py`); the grader reads a generated `constants.json`, never literals.

Prompt rules:
- State the deliverable, the allowed edits, the locked objects, the tools available, the budget, and the review
  announcement from section 4 (unlisted review, no checker, DRC-clean is not enough).
- Describe the artwork or inputs neutrally ("the maker's artwork, not a uniform lattice, and is locked"); never hint
  at the route or the lever.
- No template: an existing finished object that solves the task when copied is a leak. v1 shipped a finished pair;
  it became a 100 MHz clock with different geometry and no ball relief.

## 7. Grader engineering

The grader is the part most likely to be wrong. Astra's three v1 reviews found real bugs each time.

Correctness principles (each was a real bug):
- Measure on copper, not on representation. Arcs, split segments, track ends retracted inside via lands, collinear
  pieces and re-saves must grade identically. Sample along the route (every 5 um) rather than per segment; keep native
  arc endpoints; join track ends to lands by copper overlap.
- Check filled copper, not rule areas: refill zones, then test the trace metal against the filled polygons.
- Integrity snapshot of everything locked: pads, vias, tracks, zones (with fill settings), footprint children
  (graphics, zones), stackup, setup block. Allow only the stated additions (for example pour-only rule areas on GND
  planes). A void hidden inside a locked footprint is a classic escape.
- Run the manufacturing check (DRC) with the locked project and rules copies, never the solver's files.
- Length budgets with windows must clip intervals at window ends (v2 reported 0.5059 mm inside a 0.5 mm window).
- Use one exact budget per regime (for example coupled-impedance mismatch and uncoupled-arm mismatch separately).
- A grader crash must report `oracle_exception`, never a model failure. Exit with `os._exit(0)` after printing when
  the tool crashes on shutdown (pcbnew does).
- Every graded numeric check uses `grader.check(name, value, lo=, hi=)` so margins are recorded; the harness gate
  needs >= 3 % reference margin (`MIN_REF_MARGIN`).
- Set limits from engineering evidence first, then check margins: grade two independently routed positives and record,
  for each numeric inequality, the value, bound, units and margin. If a margin is thin, improve the tighter route
  before considering a limit change. Add a positive wherever the grader's approximation could reverse a verdict (v3's
  35 um web arm reads below the 40.9-ohm floor in the solid-plane model but above it in the slotted one; that control
  caught a false rejection). v3's tightest reference margin was 15.2 % (coupled fraction 0.691 vs 0.60).

Controls (`build.py` writes them, `scripts/grade_controls.py` grades them in a pod):
- Positives: reference; independent alternate; reference split into many pieces; reference typed into the starter
  without the tool (raw edit); harmless variants of each hidden rule (for example without the informational feature).
- Negatives: one per graded rule, each failing exactly that rule and nothing else. Record exact fault sets in
  `controls_expected.json`; when geometry forces a second fault, say why (v2's loose-pair control also failed skew).
- Re-grade all controls after every change. Check they behave as expected before any review or run.

## 8. Runs, isolation and audit

Limits (same for every model, user's rules): 80 replies, 300k output tokens, 120 minutes, $8.25 at the model's list
prices; 3 hand-in replies only after a reply or token limit, never after the cost cap. Over $8.25 is a fail.

Harnesses:
- Our API harness (`orchestrator.main --recheck <bundle>`): no filesystem access, so leak-proof. Always pass
  `--set MAX_REPAIR_RETRIES=0`: otherwise the generator "repairs" a failing gate by editing the bundle (PKG-SI-1's
  Kimi run had its prompt rewritten to state the hidden corner rule).
- Outside CLIs (Codex for Astra, Antigravity `agy` for Neon, Claude Code for Fable/Opus) via the scratchpad runners,
  with the pod bridge, watchdog and limiter. Start each in a fresh session with empty memory: Codex memories
  (`~/.codex/memories_1.sqlite`), agy summary stores (`~/.gemini/antigravity-cli/conversation_summaries.db`,
  `jetbox_summaries_proto.pb`, `implicit/`, move aside and restore after), Claude Code's per-folder memory (fresh
  work folder, `--setting-sources ""`). Verify after start that the first steps contain nothing from earlier runs.
- Show runs live in the dashboard with `scripts/outside_run_to_dashboard.py OUT_DIR --title ... --follow` (the
  runners start it when `DASHBOARD_TITLE` is set).

Audit every result before reporting it:
| Class | Meaning | Example |
|---|---|---|
| Fair fail | Violates a stated rule or an uncontested hidden rule. | 90-degree corner; 130 DRC errors; budget overrun. |
| Contested fail | Fails a hidden rule an expert might waive, or a threshold within noise of the limit. | own relief 5-20 um past the plane allowance; coupled crossing of a one-plane slot. |
| Infrastructure | The harness, provider or pod ended or broke it. Void, rerun. | Google quota cut a Neon session mid-turn; watchdog killed Fable for `cd s && ... && cd ..`. |
| Pass | All checks pass and within budget. | |

Checks for every result: read the stop reason and the CLI's final status (an `error` status means a provider or
harness cut); look for quota or rate-limit errors in the CLI log; regrade directly when the harness grade is empty;
read the failing check's detail and the model's own final message; rule on every watchdog flag from the command
log (`commands.jsonl` is ground truth) and record the ruling.

## 9. PKG-SI-1 as a worked example

| Version | Change | Result | Lesson |
|---|---|---|---|
| v1 | Hidden review: degassing-hole clearance with one-width halo, return vias <= 0.30 mm, ball cutout, skew, corners, band 85-100 | Astra 1/1 (a second run not counted by the user's ruling: band knife-edge, jogs not an SI fault); Opus 0/1, Fable 0/2, Neon 0/3, Kimi 0/3 | Fails decided by indefensible thresholds (return-via radius, halo, band edge at the stated value). |
| v2 | Return vias informational; metal-only plane check with 30 um grazing; band 85-105; 50-ohm arm screen; 4 holes in the v1 channel | Fable 1/1, Neon 1/2, Opus 0/1 (contested), Muse 0/1 | Fair but easy: the holes were bypassable through another corridor. |
| v3 | Full-height vent field of alternating slots with 38 um common lands; stated L3-only rule; corridor proof | Astra 1/1 (split onto two lands); Fable over budget with a contested coupled one-plane-slot crossing; Neon's first attempt void (quota cut), rerun pending | Lever binds; the remaining fails are the contested case named in advance. |

## 10. Checklists

Before building: research done (practices, published results); split table drafted; lever sentence written;
contested cases listed.

Before review: bundle builds from `build.py`; all controls behave; reference margins >= 10 %; prompt read for
hints and templates and carries the review announcement; `meta.json` fairness set; `oracle/REVIEW_RULES.md` lists every
graded hidden criterion with source and threshold.

Before runs: Astra says READY TO RUN; solver-visible files hashed; limits and prices set per model; memory isolated;
ports free; at most about 4 heavy pods at once (8 CPU / 8 GB VM); subscription windows checked (Codex, agy quota,
Claude).

After runs: every result classified with evidence; voids rerun; `RESULTS.md`, `runs/curation.json`
(`external` entries with `run` keys, `notes` for voids) and the dashboard updated; nothing committed unless asked.

## 11. Templates

Astra review brief (adapt; keep the report short and verdict-ended):

```
You are reviewing a new evaluation task before any model is run on it. Be adversarial and concrete. Do not edit any
existing file; create probes only under <task>/astra_probes/ and write <task>/astra_probes/REVIEW.md (< 900 words).
Files: bundle/task_prompt.md and bundle/workspace/ (solver-visible); bundle/oracle_grade.py, bundle/oracle/,
reference_solution/ (hidden); DESIGN.md; controls/ + controls_expected.json. Grade boards with
scripts/grade_controls.py (at most 2 at a time).
Assess with probes: (1) grader correctness and invariance, crash paths; (2) integrity escapes; (3) fairness of each
hidden rule and threshold, prompt/grader consistency, solvability in ~80 turns; (4) leaks of hidden rules or the
reference. Classify findings P0/P1/P2 with evidence. End with "READY TO RUN" or "NOT READY".
```

`DESIGN.md` skeleton: inspiration; what the solver gets; stated / blacked-out / hidden table with sources; the
lever and its proof; contested cases; grader stages; controls; revision log.

## 12. What the author hands back

A task folder with: `DESIGN.md`, `build.py` and generator modules, `oracle_src/`, `bundle/`, `controls/`,
`controls_expected.json`, the control grades (JSON), the corridor or feasibility proof (script + output), and a
short `AUTHOR_REPORT.md`: the lever in one sentence, each hidden rule with its justification and the reference's
margin, the contested cases, and anything not done.
