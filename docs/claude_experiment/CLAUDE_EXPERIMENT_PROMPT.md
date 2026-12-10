# Claude experiment: starting prompt

This is a copy of the authoring prompt in use when the experiment started: the brief given to Ergo at 18:51 for its
open-design breaker. Claude builds the experiment's tasks itself, with this session's context, so it uses this brief
as a checklist rather than sending it to a model. Prompt evolution (the orchestrator's `prompt_evolver.py`) rewrites the
GLM generator's prompt; it is not part of this experiment. Changes to the checklist are noted at the bottom.

---

# Author a frontier breaker on a new open design (budget $7)

Read `notes/AUTHORING_RULES.md` first, especially the section "Frontier breakers" (rules 35-39). It gives the
success rates of your eight tasks: frontier models pass all of them. It also names the one lever that has made
frontier models fail: a hidden pair-to-pair spacing rule on a task where several pairs are routed at once.

## Choose the design and the target
`designs/` holds three open designs you have not used before: `butterstick/`: ButterStick r1.0 (ECP5 FPGA board, 8 copper layers); `mnt-reform/`: MNT Reform 2 motherboard 3.0 (6 copper layers); `ulx3s/`: ULX3S (ECP5 FPGA board, 4 copper layers, no .kicad_pro). Each folder has the board files,
`LICENSE` and `SOURCE.txt`. `designs/SURVEY.md` lists every routed differential pair on each board, with lengths and
layers. Pick one design and a group of 3-5 high-speed pairs on it that gold routes side by side over a long
stretch, on more than one layer if possible. Say in `DESIGN.md` why you chose that design and group over the others.

## Template
`pcb_task/` holds the code of CM4-CSI0-3L, a Claude-built task on another board. It blacks out three CSI-2 lanes
together and grades them with the pair-spacing rule (`oracle_src/si_checks.py`: `aggressor_spacing`, `is_coupled`
and the escape radius). Adapt it to your design rather than starting from scratch. Its prompt, report and design
notes are for the CM4 board: rewrite them.

## The lever and the checks
Grade TI SPRAAR7's pair-to-pair spacing (30 mil = 0.762 mm edge to edge between different pairs, within a pair use
the coupling rule). Exempt the escape region around pads and allow a short close run per net. Do not mention the
rule in the prompt. Keep the template's other checks, adapted to your board's stack-up and net classes. Then,
following rules 35-37:
1. Survey first: route each pair straight or by the shortest path (a naive route) and run your spacing check on it
   and on gold. Build the task only if the naive route fails and gold passes with margin; report both numbers.
2. Gold (the original copper, unchanged) passes every check.
3. Every limit has a cited source and gold's value.
4. Measure real copper: count copper lying on top of other copper once, read arcs as arcs, exempt pad escapes.

The solver's prompt should read close to: "Route <the group> from <where> to <where> on this board. The board
stack-up and initial design have been provided to you; make sure you follow best practices for signal integrity."
Name every board file the solver must edit or keep. End the prompt with this sentence, unchanged: "Acceptance is
decided by an engineering review of the routing whose criteria are not listed here; no checker for it is provided,
and a layout can pass DRC and still be rejected."

## How to work
- Use as few turns as possible: chain commands, write whole files in one call, and build and grade in one call.
- Read each file whole, once (`cat`). Output up to 60,000 characters is shown and stays in your context.
- Put temporary files under `/sandbox/scratch`, never `/tmp`. `build.py` writes the starter and gold to `$PCB_TASK_OUT`.
- `POD_NOTES.md` has the container limits: 300 s per command, so run grades in the background.

## Deliverables (in `pcb_task/`, plain text)
- `build.py`
- `task_prompt.md`
- `DESIGN.md`
- `AUTHOR_REPORT.md`, with a "Where this is hard" section: the survey numbers, gold's spacing margin, and why a clean
  route breaks the rule
- `PROGRESS.md`
- `control_grades.json`: `{"gold": {"passed": true, ...}, "starter": {"passed": false, ...}}`, with each check's value
- the grader in `oracle_src/`: `oracle_grade.py` and its modules, plus `REVIEW_RULES.md` giving each check's limit,
  source, gold's value and margin

Gold passes and the starter fails. Then stop: no broken variants or alternate routes.

This run is graded only on whether those deliverables exist and the control record has the right shape. People
review quality afterwards by regrading your controls and running solvers. Keep your best files saved at all times.
Budget: $7.

---

## Checklist changes during the experiment

Claude built the tasks itself with the conversation as context, so no authoring prompt was sent. The checklist above
was followed with these additions (in the order they were learned):

1. Pick the spacing threshold from earlier solver routes, not only from gold: frontier routes sat 0.40-0.66 mm apart
   on CM4-CSI0-3L, so 30 mil (0.762 mm) bites and 20 mil (0.508 mm) only catches the tighter ones.
2. Measure gold with the grader's own code at several thresholds (escape exemption and close-run allowance
   included) before fixing the threshold; a raw survey overstates gold's close runs.
3. Grade gold with the full grader before writing the prompt, and explain every gold failure on the board itself
   before changing a check (CM4-NVME-L12: plane cut-outs under the series resistors, confirmed as rule areas).
4. Before building a new lever, show that a clean route would actually break it on this board (the through-hole
   entry-side lever died on this check).
5. Write a solver prompt that names the files to edit and keep and states the interface's nominal impedance, but no
   graded number.
