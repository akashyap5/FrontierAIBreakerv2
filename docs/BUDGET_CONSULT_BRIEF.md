# Consult: what attempt budget is fair for the hand-crafted analog tasks?

You are advising, not running anything. Read only; do not edit files, do not start pods or simulations. Write your
answer to `docs/BUDGET_CONSULT_ASTRA.md` (under 700 words) and end with one line:
"RECOMMENDATION: <dollars> USD, <turns> turns, <wall-clock> per attempt".

## Current convention
- Every model gets the same per-attempt budget: $8.25 (SOLVER_ATTEMPT_MAX_USD) and 80 turns (MAX_SOLVER_TURNS,
  in our harness; outside harnesses - Claude Code for Fable/Opus, agy for Neon, Codex for you - enforce the dollar
  cap and a turn cap through their limits.json). Over budget = FAIL, graded at the moment the cap is reached
  (memory note: the user ruled an attempt past $8.25 a fair budget fail, like running out of turns).
  Origin: $8.25 was sized as about 80 Neon turns on the heaviest benchmark tasks.
- Terminal-Bench and Analog Design Bench treat timeouts / budget exhaustion as failures.

## Evidence
- Past analog runs (SKY130 LDOs GEN-A2..A6, Analog Design Bench variants GEN-B1..B6): table in
  `/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad/budget_data.txt`
  (task | rollout | passed | cost | turns | stop reason | solved_within checkpoints at 15/30/60 turns).
  Neon's passes land at turns 60-82; its fails are mostly turn_limit; GEN-B5 Neon failed at cost_limit ($8.95).
  You solved GEN-A2 in 17 turns for $0.51.
- The four new tasks (each solver writes its own benches; full PVT sweeps take minutes per run in a 2-CPU pod with a
  ~300 s per-command cap): read each `task_prompt.md`, `DESIGN.md` and `PROGRESS.md` under
  `tasks/bgr_startup/`, `tasks/comparator_strongarm/`, `tasks/chargepump_pll/`, `tasks/tia_optical/` (some are
  still being finished). PROGRESS.md shows how many design iterations and sweeps the builder needed; the grader
  runtimes are 100-380 s per design (BGR-1), about 525 s (CMP-1), about 200 s (CP-1).

## Questions
1. Is $8.25 / 80 turns fair for these four tasks? Which limit binds (dollars, turns or wall-clock), for a frontier
   model that is cheap per turn (Neon), expensive per turn (Fable 5.2: about $8/$40 per M in/out), and a cheap
   open-weight model?
2. Estimate the minimum work a competent engineer-agent needs per task (design iterations, corner sweeps, turns)
   from the builders' logs. Does 80 turns leave reasonable slack, or does it turn the task into a pacing test?
3. Should the budget be the same in dollars for every model (cheaper models get more turns), the same in turns, or
   both caps? Which is the cleaner measure of "can the model do the engineering", and which matches how benchmarks
   report? Is a wall-clock cap needed given simulation time?
4. Would you change the budget per task (for example by grader runtime), or keep one budget for all? If the budget
   changes, how should past verdicts at $8.25 / 80 turns be treated?
Be concrete and say where you are unsure.
