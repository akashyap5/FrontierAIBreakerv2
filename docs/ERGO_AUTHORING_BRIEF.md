# Author a fair, hard PCB routing task from a real open board ({code})

<!-- Ergo authoring brief, evolved 12-04 from the night's five tasks. Fields in single braces are filled per task by
the bundle builder (str.format, so literal braces are doubled). Cost history: round 1 (6000-char output tail,
10-turn history) $7 and 210+ turns per task; this brief with full output $0.35-0.40 and about 37 turns. -->

## How to work (budget $3; most of it is for thinking, not reading)
- Use as few turns as possible. Chain commands in one call, write a whole file in one call, build and grade in one
  call.
- Read each file whole, once (`cat` the full file). Output up to 60,000 characters is shown to you and earlier
  outputs stay in your context: never read in `sed -n` slices and never re-read a file.
- Order: (1) `build.py` for this board, then build gold and the starter; (2) `task_prompt.md` from the build output;
  (3) adapt the grader, grade gold, then the starter, and change the grader only where gold fails or the starter
  passes; (4) `control_grades.json`, `REVIEW_RULES.md`, `DESIGN.md`, `AUTHOR_REPORT.md`, `PROGRESS.md`.
- Temporary files and grading copies go under `/sandbox/scratch` (never `/tmp`, 1 GiB); delete old boards when done.
  `build.py` writes the starter and gold to `$PCB_TASK_OUT` only.

## The design (the only source you may use)
`board/` holds {board_desc}. The original routing is the gold answer. Do not invent board content or use any other
design. `board/TABLES.md` (made by code from the board) lists every target pad, gold's copper per layer, vias, net
classes and the stack-up: use it instead of re-deriving them.

## The target
Black out {target} Keep placement, every other net, zone and plane unchanged.

What makes it hard is several constraints holding at once along the path, as on NANO-HDMI-1 and JETSON-PCIE-1:
layer changes with their return path, AC caps inside the pair, skew and coupling per segment, a reference plane under
every segment, no new DRC errors. Grade each of those the design carries. One short lane on one layer is not enough:
Astra solved such tasks in 30-37 turns and Kimi passed one of them.

The solver's prompt should read close to: "{wording} The board stack-up and initial design have been provided to you;
make sure you follow best practices for signal integrity." End it with this sentence, unchanged: "Acceptance is
decided by an engineering review of the routing whose criteria are not listed here; no checker for it is provided,
and a layout can pass DRC and still be rejected."

## Your prior code
NANO-HDMI-1 is in `prior_task/` and its code is in `pcb_task/`; adapt it. Fix two known bugs as you do:
- skew limits are 0.127 mm where you cite 5 mil (not 0.10);
- a pair is coupled when its edge gap is at most 2x the mean trace width, not within a fixed centre spacing (a fixed
  0.50 mm failed a correct 85 ohm pair with wider traces).
Every limit is one-sided, cited (document, section, value), never within 10 % of gold, and gold passes it.
`notes/AUTHORING_RULES.md` is one page of rules from earlier tasks; read it once at the start.
`notes/LESSONS_FROM_JETSON_PCIE1.md` has KiCad 9 API traps; read it only if an API call fails.

## Deliverables (in `pcb_task/`, plain text)
`build.py`, `task_prompt.md`, `DESIGN.md`, `AUTHOR_REPORT.md`, `PROGRESS.md`, `control_grades.json`
(`{{"gold": {{"passed": true, ...}}, "starter": {{"passed": false, ...}}}}` with each check's value),
`oracle_src/oracle_grade.py`, `oracle_src/si_checks.py`, `oracle_src/zdiff2d.py`, `oracle_src/drc_baseline.py`,
`oracle_src/board_integrity.py`, `oracle_src/REVIEW_RULES.md` (check, limit, source, gold's value, margin to the
limit). Then stop: no broken variants or alternate routes.

This run is graded only on whether those deliverables exist and the control record has the right shape; people
review quality afterwards by regrading your controls and running solvers. Keep your best files saved at all times.
Budget: $3.
