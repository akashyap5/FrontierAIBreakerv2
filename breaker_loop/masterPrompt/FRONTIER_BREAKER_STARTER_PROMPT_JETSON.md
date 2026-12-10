# Build {code}: a Jetson variant that frontier models fail (variant {variant}, budget ${budget})

We want PCB routing tasks on real open designs that today's frontier models fail while a careful engineer passes.


## Read first (each file whole, once)
3. `./JETSON_STARTER_PROMPT.md` and `./MASTER_AUTHORING_RULES.md`. Modify the jetson starter prompt and the grader according to the master authoring rules, and make sure the generated solution follows the robustness rules.
4. The system prompt given to the agent in `./SYSTEM_PROMPT.md`
5. There are some documented failures in `./DOCUMENTED_FRONTIER_BREAKS.md`. You can use those to generate levers.

Create a levers file if it's not already here.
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
- You can also do an analysis based on our master authoring rules to see if something can be improved in gold.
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
