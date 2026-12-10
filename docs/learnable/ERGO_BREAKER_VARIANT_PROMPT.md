# Build {code}: a ButterStick variant that frontier models fail (variant {variant}, budget ${budget})

We want PCB routing tasks on real open designs that today's frontier models fail while a careful engineer passes.
The earlier task on this board, BUTTERSTICK-SYZYGY2-TX (in `pcb_task/`), routes the four SYZYGY2 transmit pairs and
hides a 30 mil pair-to-pair spacing rule. Results so far: Claude Opus 5.5 high failed it twice (aggressor parallel
length; coupled fraction), Gemini 4 Neon high (Antigravity) failed it twice (aggressor parallel length), and Claude
Fable 5.2 high passed in 32 replies. Build a variant that Opus and Neon both fail; the original already does, so
the variant must fail them for a different reason or by a wider margin (the summaries give their margins).

## Read first (each file whole, once)
1. `notes/summaries/`: the five frontier attempts summarized (grader rows unchanged, turn references) and an
   analysis of what could break them.
2. `notes/variants.md`: earlier variants of this round, their strategy and each model's result. Use a different
   lever from any variant that did not break the models.
3. `notes/CLAUDE_EXPERIMENT_STRATEGIES.md` and `notes/AUTHORING_RULES.md`: what has broken frontier models before
   (30 mil spacing beside copper the solver did not route broke Opus and Fable 4/4 on CM4; 20 mil broke nobody;
   coupled constraints along a long path hold best) and the fairness rules.
4. `pcb_task/`: the earlier task's code (`build.py`, the grader in `oracle_src/` with `REVIEW_RULES.md`, reports).
   Reuse it rather than writing new code.

## Choose
- Targets on this board: the same SYZYGY2 pairs or other real differential pairs, as many as fit the budget below.
  Start from the real design: gold is the original copper, unchanged, and must pass every check.
- One breaker lever per variant, aimed at the margins the summaries report and at what the models missed. Name it in
  `## Levers` of your strategy report with an id (B1, B2, ... new ones get the next free id; a changed setting of an
  earlier one is a sub-version such as B1.1) and a one-line definition.
- Size: each model gets 80 replies (Neon 160), 300,000 output tokens and $8.25 at list prices. A strong model
  should be able to finish the route in about 50 replies if it notices what an engineer would check.

## Keep it fair
- Gold passes every check, and you report its margin on each; the blacked-out starter fails.
- Every limit is one-sided and cited (an interface specification, an application note or a standard), with gold's
  value. Never fit a number to a model's route.
- The review stays hidden, but the prompt states the engineering job fully: the interface, its data rate, the
  stack-up and any fact an engineer needs that is not in the board. Nothing the grader checks may contradict the
  prompt.
- No grader, no checker that computes the verdict and no gold coordinates in the solver's prompt or workspace.
- `build.py` generates the solver's prompt: change the prompt there and check the regenerated `task_prompt.md`.

## Deliverables (in `pcb_task/`; keep these file names and add no new files)
- `LEARNABLE_STRATEGY.md` (used here as the breaker strategy report): `## Levers`, `## Strategy`, `## Targets`
  (nets and why), `## Changes` (each change and the attempt evidence it answers), `## Gold and starter` (gold's margin
  on each check), `## Expected result per model`.
- `build.py`, `task_prompt.md`, `oracle_src/` (`REVIEW_RULES.md` updated), `AUTHOR_REPORT.md`, `DESIGN.md`.
- `control_grades.json`: fresh grades of gold and the starter from the final code, as
  `{{"gold": {{"passed": true, ...}}, "starter": {{"passed": false, ...}}}}` with each check's value.
- `PROGRESS.md`: one line per step.
Then stop: no broken variants, alternate routes or extra checks.

## How to work
- Use as few turns as possible: chain commands, write whole files in one call, build and grade in one call.
- Read each file whole, once (`cat`). Up to 60,000 characters of output are shown and stay in your context.
- Put temporary files under `/sandbox/scratch`, never `/tmp`. `build.py` writes the starter and gold to
  `$PCB_TASK_OUT`.
- `POD_NOTES.md` has the container limits: 300 s per command, so run builds and grades in the background.

This run is graded only on whether the deliverables exist and the control record has the right shape. Afterwards
Opus and Neon each run once on your variant, and the results go into `notes/variants.md` for the next
variant. Budget: ${budget}.
