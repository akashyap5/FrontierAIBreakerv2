# Make {code} learnable for Kimi K3.1 Pro (round {round}, budget ${budget})

{code} is a PCB routing task on a real open design (`board/`). For training we want tasks that a challenger model,
Kimi K3.1 Pro, passes sometimes: a task is useful when Kimi passes 1 or 2 of 3 attempts. On the current version Kimi
passed {passes} of {attempts}. {direction}

## Read first (each file whole, once)
1. `notes/kimi_learnable_strategies.md`: the goal, the rules for this job, what has made tasks learnable so far,
   every earlier round with its strategy and result, and the authoring notes. Follow its rules.
2. `kimi_runs/SUMMARY.md` (each attempt's result and failing checks), then `notes/summaries/`: each attempt
   summarized (grader rows copied unchanged, turn references, where it went wrong, where its turns went) and a
   lever analysis. The raw traces are not supplied. Find where each attempt went wrong.
3. `pcb_task/`: the current task (`build.py`, `task_prompt.md` as Kimi saw it, the grader in `oracle_src/` with
   `REVIEW_RULES.md`, and the reports).

## Choose
Either edit the existing task, or build a new, similar task from the same design (for example a shorter stretch of
the same interface, or another lane). Change ONE lever this round, aimed at failures you found in Kimi's
attempts, so the result can be credited to it. The strategies file lists candidate levers and what earlier rounds learned; prefer a lever that has not
already failed.

To make a task easier, first restore part of the original routing (lever E5): keep the escapes and vias at both
ends, then also the approaches, and black out only the stretch in between. Keep the review hidden; state
criteria or add routing hints only if restoring routing is not enough. Kept copper is fixed: say so in the
prompt, count it in length and skew, and let the board-integrity check treat it as unchanged. Keep only the
ends, so the missing stretch is still a real route.

The lever history in the strategies file is correlation, not cause: each row is one task and three attempts,
often with two levers at once. Use it as hints, not rules. You may invent a new lever; give it the next free id
(E7, E8, ...) and a one-line definition under `## Levers` in your LEARNABLE_STRATEGY.md, so it enters the history. A changed setting of an existing lever is a sub-version: E5.1, E5.2, ... Levers are not tied to a board: define the setting in board-independent terms (for example the share of the target route left blacked out, or the number of layer changes), never in this board's millimetres or net names. The board-specific numbers belong in `## Strategy` and `## Changes`. Give it the next free sub-number and a one-line definition under `## Levers`; the original lever keeps its id and definition.

## Keep it fair
- Gold (the original copper, unchanged) passes every check; the blacked-out starter fails.
- Every limit is one-sided, with a cited source and gold's value. Ease a limit only to the loosest figure a cited
  standard for that interface allows.
- The solver still routes the target nets. No grader, no checker that computes the verdict and no gold coordinates
  in the solver's prompt or workspace.
- `build.py` generates the solver's prompt: change the prompt there and check the regenerated `task_prompt.md`.

## Deliverables (in `pcb_task/`; keep these file names and add no new files)
- `LEARNABLE_STRATEGY.md`, in the format given in the strategies file: the strategy you used, each change and the
  Kimi failure it targets. Write it first as your plan and update it at the end.
- `build.py`, `task_prompt.md`, `oracle_src/` (`REVIEW_RULES.md` updated for any changed check or limit),
  `AUTHOR_REPORT.md`, `DESIGN.md`.
- `control_grades.json`: fresh grades of gold and the starter from the final code, as
  `{{"gold": {{"passed": true, ...}}, "starter": {{"passed": false, ...}}}}` with each check's value.
- `PROGRESS.md`: one line per step.
Then stop: no broken variants, alternate routes or extra checks.

## How to work
- Use as few turns as possible: chain commands, write whole files in one call, and build and grade in one call.
- Read each file whole, once (`cat`). Up to 60,000 characters of output are shown and stay in your context.
- Put temporary files under `/sandbox/scratch`, never `/tmp`. `build.py` writes the starter and gold to
  `$PCB_TASK_OUT`.
- `POD_NOTES.md` has the container limits: 300 s per command, so run builds and grades in the background.

This run is graded only on whether the deliverables exist and the control record has the right shape. Afterwards
Kimi runs 3 times on your version, and the result is logged next to your strategy. Budget: ${budget}.
