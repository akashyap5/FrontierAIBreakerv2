# Author a hard, fair PCB signal-integrity evaluation task

You are the author of a new evaluation task for frontier AI models. Build it end to end, from the inspiration below to
a calibrated task folder, following the method in this workspace's guides exactly:

1. `docs/TASK_AUTHORING_GUIDE.md`: the method, fairness rules, lever proof, controls, hand-back. Read it completely.
2. `docs/PKG_ROUTING_FAMILY_GUIDE.md`: the family's code layout, what to reuse, tool recipes. Read it completely.
3. `docs/HIDDEN_REVIEW.md`: when an unspoken review rule is fair.
4. `POD_NOTES.md`: you are inside the worker container; it maps the guides' Mac commands to this container. Read it
   before running anything.

The template task (a package-substrate routing task with a hidden signal-integrity review) is in `template/`.

## Inspiration (from the user)

"Break out a 53.125 GBd PAM4 differential pair (an 802.3ck-class host lane) from a 1.0 mm-pitch FPGA BGA on a
multilayer PCB, through the BGA pin field, to an edge-connector footprint at the board edge. The stackup, the placed
BGA with its via field and the connector are provided; route it following signal-integrity best practice. It goes
through an SI review before fab."

This is a PCB, not a package substrate: choose a realistic PCB stackup (10-14 layers, stripline routing layers between
GND planes, PCB dielectric heights of 75-125 um, Dk about 3.5-3.8, lines of about 0.1 mm, through vias with antipads),
a realistic BGA via field and the plane antipads it cuts into the reference planes. Same family as the template, a
different board and a lever that BINDS (guide section 5: prove it with a corridor or reachability sweep; name the
contested cases before any run). Respect every rule in the guides, in particular: no cutoff where natural designs land,
criteria defined physically, allowances for placement slop, the review announced plainly in the prompt,
`oracle/REVIEW_RULES.md` documenting every graded hidden rule, every hidden rule derivable from the prompt.

## Lessons from an earlier authoring round (each one sank a task; check every one before you hand in)

1. **The lever did not bind.** The obstacles were one block of vias in the middle of a large board, and the proof
   only checked the gaps between those vias. A fully coupled pair routed *around* the block passed every check.
   Your proof must use a cut strip that runs from board edge to board edge (or keepout to keepout) and separates the
   sources from the destinations, so every possible route meets it. If the obstacles do not span the strip, the lever
   does not bind: change the board, not the proof.
2. **No dodge control.** Ship `controls/neg_dodge`: the most natural design that avoids the lever (around it, through
   the widest gap, on a different layer, through a gap in the plane), routed carefully so it is otherwise clean.
   It must fail, and fail the lever's check. If you cannot make it fail, the lever does not bind.
3. **The solver's prompt gave the trick away** ("the pair is intended to cross the field", "a channel cannot carry two
   traces", "a short uncoupled escape is acceptable"). State the physical requirements and the review; never name
   the intended solution, the lever, or which obstacle matters.
4. **Too few controls.** Ship one isolated negative per graded rule (each fails exactly its target check), plus
   `neg_dodge`, the reference and an independently shaped alternate. If a fault trips two checks, redesign the
   fault until it trips one.
5. **Unrealistic board.** A 1.0 mm-pitch BGA has a via (or via-in-pad) under essentially every ball, with antipads
   in every plane; a lone block of vias is not a pin field. Make the artwork look like a real fanout.

You have a large budget for this attempt (hundreds of turns). Use it to iterate on the board until the dodge
control fails, not to polish the report.

## Deliverables (create `pcb_task/` in this workspace)

- `pcb_task/DESIGN.md`: stated / blacked-out / hidden split with sources, the lever sentence and its proof, contested cases.
- `pcb_task/geometry.py`, `pcb_task/board_gen.py`, `pcb_task/build.py` (runs here, see POD_NOTES.md),
  `pcb_task/oracle_src/oracle_grade.py`, `pcb_task/oracle_src/substrate_checks.py` (or your renamed checks module),
  `pcb_task/oracle_src/REVIEW_RULES.md`, `pcb_task/task_prompt.md`.
- `pcb_task/controls_expected.json` and `pcb_task/control_grades.json`: every control graded here with the task's own
  grader; positives pass, each negative fails exactly its target check.
- `pcb_task/probes/corridors.py` and `pcb_task/probes/corridors.json`, plus `pcb_task/probes/reach.py` and
  `pcb_task/probes/reach.json`: the lever proof (board-spanning cut strip).
- `controls_expected.json` / `control_grades.json` must include `neg_dodge` (fails) and one negative per graded rule.
- `pcb_task/AUTHOR_REPORT.md`: the lever in one sentence, each hidden rule with its justification and the reference's
  margin (>= 10 % on every graded limit, for the reference and an independently shaped alternate), the contested
  cases, anything not done.
- `pcb_task/PROGRESS.md`: one line per gate as you pass it.

This task is graded only on whether those deliverables exist; their quality is reviewed by people afterwards against
the guides. Work in short steps, verify each gate, and keep your best files saved at all times.
