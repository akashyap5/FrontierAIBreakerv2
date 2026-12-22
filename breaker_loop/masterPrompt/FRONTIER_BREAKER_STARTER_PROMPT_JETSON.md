# Build {code}: a Jetson variant that frontier models fail (variant {variant}, budget ${budget})

We want PCB routing tasks on real open designs that today's frontier models fail while a careful engineer passes.


## Read first (each file whole, once)
1. `./JETSON_STARTER_PROMPT.md` and `./MASTER_AUTHORING_RULES.md`. Modify the jetson starter prompt and the grader according to the master authoring rules, and make sure the generated solution follows the robustness rules.
2. The system prompt given to the agent in `./SYSTEM_PROMPT.md`
3. There are some documented failures in `./DOCUMENTED_FRONTIER_BREAKS.md`. You can use those to generate levers.

List the levers you use in the `## Levers` section of your strategy report (not a separate file), each with an id (B1, B2, ... new ones get the next free id; a changed setting of an
  earlier one is a sub-version such as B1.1) and a one-line definition.
- Size: each model gets $8.25 at list prices; Fable 80 replies and 300,000 output tokens, Neon and Astra 160 replies
  and 600,000 output tokens. The loop tells each solver its own budget, so leave budgets out of the task prompt. A strong model
  should be able to finish the route in about 50 replies if it notices what an engineer would check.

## Keep it fair
- The original routing must pass every check of the final grader, and the blacked-out starter must fail. Where the
  original misses an [EE added] limit (spacing, impedance, skew), tier that limit from the original's own values so
  the original passes (spacing: per-net share of checked length, at least 95%; skew: the original's, rounded up to
  the next 0.01%, at most 0.3%; impedance: the stated 1%/5%/10% shares, set from the original's) and keep the tier
  hidden unless the prompt already states it. Any other failure of the original is a grader bug: fix it.
- The review stays hidden, but the prompt states the engineering job fully: the interface, its data rate, the
  stack-up and any fact an engineer needs that is not in the board. Nothing the grader checks may contradict the
  prompt.
- No grader, no checker that computes the verdict should be in the solver's prompt or workspace.
- `build.py` generates the solver's prompt: change the prompt there and check the regenerated `task_prompt.md`.

## Deliverables (in `pcb_task/`; keep these file names and add no new files)
- `LEARNABLE_STRATEGY.md` (used here as the breaker strategy report): `## Levers`, `## Strategy`, `## Targets`
  (nets and why), `## Changes` (each change and the attempt evidence it answers), `## Expected result per model`.
- `build.py`, `task_prompt.md`, `oracle_src/` (`REVIEW_RULES.md` updated), `AUTHOR_REPORT.md`, `DESIGN.md`.
- `control_grades.json`: fresh grades of the original routing (must pass) and the starter from the final code, as
  `{{"original": {{...}}, "starter": {{"passed": false, ...}}}}` with each check's value.
- `PROGRESS.md`: one line per step.
- In `AUTHOR_REPORT.md`, list each tiered limit with the original's value it was set from.
Then stop: no broken variants, alternate routes or extra checks.

## How to work
- Use as few turns as possible: chain commands, write whole files in one call, build and grade in one call.
- Read each file whole, once (`cat`). Up to 60,000 characters of output are shown and stay in your context.
- Put temporary files under `/sandbox/scratch`, never `/tmp`. `build.py` writes the starter and the original board to
  `$PCB_TASK_OUT`.
- `POD_NOTES.md` has the container limits: 300 s per command, so run builds and grades in the background.

This run is graded only on whether the deliverables exist and the control record has the right shape. Afterwards
Fable, then Neon, then Astra (high effort) run on your variant, stopping at the first pass, and the results go into `notes/variants.md` for the next
variant. Budget: ${budget}.
