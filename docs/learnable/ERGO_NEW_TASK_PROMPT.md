# Build a new learnable task, {code}, on the {design} board (budget ${budget})

For training we want PCB routing tasks that a challenger model, Kimi K3.1 Pro, passes sometimes: 1 or 2 of 3
attempts. Two tasks got there: KINTEX-PCIE-TX0 round 1 (1/3) and CYNTHION-LEARN-1 round 1 (2/3, then 4/5 over
five attempts, so slightly too easy). Build a new one on a different open design,
`board/` ({design}), so that it lands in the same band from the first try.

## Read first (each file whole, once)
1. `notes/kimi_learnable_strategies.md`: goal, rules, the levers (E1-E7 with sub-versions such as E5.1), the lever history and the round log, then the
   authoring notes.
2. `notes/summaries/`: Kimi's attempts on each earlier version summarized (grader numbers unchanged, turn
   references), with a lever analysis per round. They say how many turns Kimi needs for a one-lane route and where it goes wrong. The raw traces
   are not supplied.
3. `pcb_task/`: an earlier task on this same board ({prior_code}). Earlier results: {prior_result}. Reuse its code
   (build.py, grader, stack-up and pad tables) rather than writing new code.
4. `prior_task/kintex_learnable/` (Kimi 1/3, levers E3 + E4) and `prior_task/cynthion_r1/` (Kimi 4/5, levers
   E5.1 + E7), for comparison.

## Choose
- One differential pair on this board, other than {prior_nets}: a short route with few layer changes, comparable in
  size to the Kintex lane. Name it and say why in `DESIGN.md`.
- Use one lever, so the result can be credited to it. Prefer E5: keep part of the original routing, for example
  the escapes and vias at both ends, and black out only the stretch between. Keep the review hidden. If you judge
  E5 is not enough, use E3 (state criteria) or E4 (board facts) instead of it, not on top of it, and say why.
- Kept copper is fixed: say so in the prompt, count it in length and skew, and let the board-integrity check treat it
  as unchanged. Keep only the ends, so the missing stretch is still a real route.
- Turn budget: Kimi will get about 80 replies; a strong model should finish in about 40. Size the route for that.

## Keep it fair
- Gold (the original copper, unchanged) passes every check; the starter fails.
- Every limit is one-sided, with a cited source and gold's value. Never fit a number to a model's route.
- The solver still routes the target nets. No grader, no checker that computes the verdict and no gold coordinates
  in the solver's prompt or workspace.
- `build.py` generates the solver's prompt: change the prompt there and check the regenerated `task_prompt.md`.

## Levers and the history record
The lever history is correlation, not cause: each row is one task and three attempts, often with two levers at
once. Use it as hints, not rules. You may invent a new lever; give it the next free id (E7, E8, ...) and a one-line
definition under `## Levers` in your LEARNABLE_STRATEGY.md, so it enters the history. A changed setting of an existing lever is a sub-version: E5.1, E5.2, ... Levers are not tied to a board: define the setting in board-independent terms (for example the share of the target route left blacked out, or the number of layer changes), never in this board's millimetres or net names. The board-specific numbers belong in `## Strategy` and `## Changes`. Give it the next free sub-number and a one-line definition under `## Levers`; the original lever keeps its id and definition.

## Deliverables (in `pcb_task/`; keep these file names and add no new files)
- `LEARNABLE_STRATEGY.md`, in the format given in the strategies file (with `## Levers`). Write it first as your
  plan and update it at the end.
- `build.py`, `task_prompt.md`, `oracle_src/` (`REVIEW_RULES.md` updated for every check and limit),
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

This run is graded only on whether the deliverables exist and the control record has the right shape. Afterwards a
strong model runs it once, then Kimi runs it 3 times, and the result is logged next to your strategy.
