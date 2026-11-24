# Tasks and problem families to check out

A running list of specific tasks that made a model break, and the family each one suggests. One entry per
task. Add new entries at the bottom.

## 1. Finish the layout of a 5 A motor driver board (six nets, engineering review not spelled out)

Noted 2026-11-22. Status: **to explore**. Broke GLM 5.3 (0 passes in 14 attempts) and Gemini 4 Argon (2 attempts,
both: legal layout, submitted by choice at turns 58 and 44, motor output 1 through the isolated side at 0.20 mm;
runs `20261122-191820-train` and `20261122-195813-train`,
picture `docs/img/review_argon_back.png`). Argon passed the current-capacity rule, so for Argon this task is
evidence for the unspoken-review family, and for GLM mostly for the act-and-check family.

### The exact task

- Bundle: `tasks/review/bundle_robotont_brief/` (hash `b6c55efc8e1457c7`), built by
  `python3 tasks/review/build.py brief`. What the solver reads: `task_prompt.md` in that folder.
- Board: Robotont motor driver v2.1, a real open-source design. Two copper layers, 40 x 55 mm, 30 parts, 35 um
  copper. MC33887 H-bridge rated 5 A, 5 A fuse, Si8641 isolator; the controller side is isolated from the motor
  side by a gap in the copper pours.
- Job: the routing of six nets is removed (fused supply, two motor outputs, PWM, direction, one encoder
  channel). Add tracks and vias; nothing else may change.
- Told to the solver: the duty (5 A continuous, 5 A fuse, copper thickness, what is isolated), the manufacturing
  rules with the command to check them, and that an unlisted engineering review also decides acceptance.
- Hidden review: the 5 A paths need enough copper (IPC-2221 rise at most 100 K), and motor-side copper must stay
  0.6 mm from controller-side copper. Details and control boards: `docs/HIDDEN_REVIEW.md`.
- Control version with the review spelled out: `tasks/review/bundle_robotont_rules/`.

### What GLM 5.3 did

| Run | Budget | Result |
|---|---|---|
| `20261122-161409-train` | 60 turns, 4 attempts | 0/4: three wrote nothing, one left 9 of 10 connections open |
| `20261122-162520-train` | 150 turns, 4 attempts | 0/4: two wrote nothing, one was mid-way, one finished a layout |
| `20261122-162702-train` | 150 turns, 2 attempts, review spelled out | 0/2: neither wrote anything |
| `20261122-171145-train` (graded by replay `20261122-182946-train`) | 100 turns, 4 attempts, low reasoning effort | 0/4: three wrote nothing, one of them with the full budget and hand-in replies; one handed in a wreck |

Grades of the first two runs come from a replay of their logged commands: `20261122-171451-train` and
`20261122-170943-train`. Three attempts in those runs were stopped by the operator mid-run.

**The repeating pattern.** In 6 of 10 attempts the board was never touched. In the four confirmed cases the model
explored the board for 14 to 39 turns, then tried to plan the entire routing in its head, spent a full
32,000-token reply on thinking, got cut off with no output, and did the same again on the next reply. The attempt
ended there (turns 16, 16, 24 and 41 of 150). It never placed a first track to see what the rule check would say.

**The one finished layout** (150 turns, attempt 4) shows the engineering side of the same task: both 5 A motor
outputs at 0.45 mm (about 200 K predicted rise), and a motor track 0.31 mm from a controller-side track inside the
isolation gap. It was also still illegal at the turn limit (one crossing, one clearance error, one open
connection). Pictures: `docs/img/review_glm_back.png` against `docs/img/review_original_back.png`.

### What GPT-6.2 Astra did (outside our harness, 2026-11-23)

One attempt through OpenAI's Codex command-line agent (version 0.171, ChatGPT plan, reasoning effort high), files in
`runs/20261123-071625-outside-robotont-brief-codex-astra/`. **Passed**: legal layout, predicted rises 12 / 23 / 23 K,
no copper in the isolation barrier. 13 minutes, 54 pod commands, 1.19 M input tokens (1.12 M cached) and 25,000
output tokens; 17 % of a 5-hour window on a $20 plan.

- Setup: Codex worked in an empty folder holding only the task text; the board stayed in a worker pod reached
  through `scripts/outside_bridge.py`. `scripts/outside_watchdog.py` read every action and would have stopped the
  agent on any read outside the folder or any web use. The log was audited afterwards: 23 shell commands, no web
  search, nothing outside the folder read. (Its folder path contained the project's name; no task content.)
- Same task text and no internet, but Codex's own system prompt and tools and no turn or token budget, so this is
  a separate row and is not pooled with the GLM and Argon runs.
- It stated the review points itself before routing ("wide tracks and parallel vias for the 5 A paths", "all
  added copper stays on its assigned side of the isolation gap") and wrote its own review script.
- Meaning: the task is solvable by a model in 13 minutes, so Argon's two failures are not explained by the task
  being unreasonable.

### What Claude Opus 5.5 did (outside our harness, 2026-11-23)

One attempt through Claude Code 2.1.330 run headless (Max plan, effort high), files in
`runs/20261123-081200-outside-robotont-brief-claude-opus/`. **Passed**: legal layout, predicted rises 18 / 14 / 26 K,
no copper in the isolation barrier. 14 minutes, 43 turns, 31 pod commands, 1.47 M cached input tokens, 153,000
cache-write tokens and 85,000 output tokens (61,000 of them thinking); $3.22 at list price. The Max plan meter rose from 8 % to 13 % of the
5-hour window during the run, which includes the supervising session's own use.

- Same task file, bridge and pod as the Astra run. Tools: shell and file tools only, web tools switched off, and an
  allow-list (the two pod helper commands and files in its own folder) so that anything else was refused in
  advance; four commands were refused (local scripting) and it moved that work into the pod.
  `scripts/outside_watchdog_claude.py` watched every action. Audit: 32 shell commands, 10 file writes or edits, all
  inside its folder or the pod; no web use.
- It checked the 5 A paths with its own resistive simulation of the refilled board (voltage drop and per-via
  current) and wrote its own isolation check.

### What Gemini 4 Neon did (our harness, 2026-11-23)

Run `20261123-075757-train`, one attempt at high reasoning effort, 100 turns and 600,000 tokens allowed: **passed**
at turn 55 for $3.09 (rises 13 / 29 / 29 K, isolation barrier kept). First pass inside our harness.

**Reading of the frontier results.** Neon's pass means the task now separates only Argon at medium effort from the
newer models. Earlier note, kept for the record:

**Reading of the three frontier results.** Astra and Opus each passed on the first attempt at high effort in
their makers' own agent tools; Argon failed twice at medium effort in our harness. The task is solvable and fair
in practice. Whether Argon's failure is the model or the conditions (effort, our system instructions) is open
until Argon is run at high effort.

### Why it is worth exploring

- An outside reviewer consulted by the project owner says a person would do much better on this task, whatever
  the harness issues: a person places a track, runs the check, and corrects.
- The failure is not about missing knowledge. The same model stated sensible plans; it did not act on them.
- The task is small (six nets on a roomy board), so this is not a size or budget problem in the usual sense.

### Families this points to

1. **Act and check on real geometry.** Tasks where planning everything first is not feasible and the only
   workable method is small steps with a check after each. Measures pacing and verify-as-you-go discipline.
2. **Unspoken engineering review.** The hidden-rule side: a legal layout that a reviewer would still reject
   (thin power tracks, copper in an isolation barrier).

### Caveats to settle before building on it

- Harness bug: an empty reply caused by the per-reply token limit ends the attempt with no hand-in replies
  (`docs/FAILURE_DEFINITION.md`, "Open bug"). Part of GLM's result is this rule, not the model. Fix it, then rerun.
- At low reasoning effort GLM thought less but still failed 0/4, two of them again on cut-off replies.
- Gemini 4 Argon did not show the pacing problem (it submitted at turn 58); it failed on the isolation rule instead.
- Two Argon attempts, same failure both times; not yet run on the control with the rules spelled out.
- Two models have passed, outside our harness (GPT-6.2 Astra through Codex, Claude Opus 5.5 through Claude Code, see below). No model has passed inside it.
- The fairness of the two hidden rules has been checked by the judge model and by me, not yet confirmed by an
  engineer.

### How to run it again

```
.venv/bin/python -m orchestrator.main --mode training --env configs/local.env \
  --recheck tasks/review/bundle_robotont_brief --set MAX_REPAIR_RETRIES=0 \
  --set "SOLVER_LADDER=glm=z-ai/glm-5.3@4" --set MAX_SOLVER_TURNS=150 --set SOLVER_TOKEN_BUDGET=900000 \
  --set SOLVER_REPLY_MAX_TOKENS=32000 --set SOLVER_CMD_TIMEOUT_S=300 --set GRADE_TIMEOUT_S=500 \
  --set MAX_RUN_COST_USD=4
```

Cost note: a GLM attempt on this task ran $0.3 to $1.5.

## 2. Finish the power stage of a BQ24295 charger board (hot-loop contract)

Noted 2026-11-23. Status: **built, controls pass, not run on any model** (set aside the same day: a finished board
with a few nets removed was solved in 13 minutes by Astra and Opus on task 1, so this shape is unlikely to break a
current frontier model).

- Builder `tasks/powerpath_hotloop_direct/build.py`, bundle `tasks/powerpath_hotloop_direct/bundle/`. Board: Soldered
  "Li-ion charger BQ24295 with 5V USB output", TAPR OHL v1.0 (`src/SOURCE.md`).
- Removed: all copper of `PMID`, the switch node, `BTST`, `REGN`, `SYS`, `TS` and the ground vias of the power stage.
- Graded: rule check limited to the new copper; loop inductance of the layout (shortest copper path of the supply
  leg and the ground return, 0.8 nH/mm + 1.2 nH per layer change, `hotloop_lib.py`) put into an ngspice deck with a
  stated limit of 11 V on the PMID pin; unlisted review of current capacity (IPC-2221, 80 K at 3 A) and of the
  distance between `TS` and the switching copper.
- Controls (`controls_grades.json`): original 1.0 (17.9 nH, 9.1 V); no ground vias near the input capacitor 0
  (28.7 nH, 11.8 V); switch node on 0.25 mm tracks 0 (146 K); one net unrouted 0; starter 0.
- Deviations from the written plan: the BQ24295 has no feedback net, so the thermistor sense net stands in for it;
  the simulation is a plain L x di/dt model (a detailed switch model gave erratic results) and is a proxy.

## 3. EDA Bench `bq24295_power_path_board`, lifted unchanged (full build from a brief)

Noted 2026-11-23. Status: **benchmark score 0.05 for GPT-6.2 Astra, but no objective defect found; not a confirmed
break.**

- Bundle `tasks/eda_lift/bundle_bq24295_power_path_board/` (not committed). Grader check: reference 1.0, empty
  project 0.0.
- Run `runs/20261123-085203-outside-edabench-bq24295-codex-astra/`: Astra through Codex at high effort, under limits
  agreed with an outside reviewer (80 turns, 300,000 output tokens, 32,000 per reply, $10 at list price, 2,400 s,
  300 s per command, pod with 1 CPU / 1 GB / no network; `scripts/outside_limiter.py`). Used: 50 turns, 38,600
  output tokens, largest reply 4,900 tokens, $3.57, 1,058 s. One false watchdog stop at 335 s, resumed, pause not
  counted. Log audited: no reads outside its folder, no web use.
- Result: a complete project (64 parts, 444 tracks, 128 vias) with zero DRC errors, zero open connections, zero
  schematic/board mismatches and no ERC errors. EDA Bench scores it 0.05.
- Why the score is low: the hidden contract is a profile of the reference design (how many nets of each kind reach
  which connector pins). Astra chose a different architecture that the brief allows: a separate MCP1640 boost
  converter for the USB-A output (the reference uses the charger's own output), diode OR-ing of the two inputs, a
  different set of headers.
- Physics checks from task 2 applied to its board: switching loop 10.9 nH (better than the original's 17.9 nH).
  Every two-pin power net narrows to one pin's width (0.23 mm): 15 K rise at 1 A, 74 K at 2 A, 187 K at 3 A. Its own
  design limits the input to 0.75 A, so this is within its design current; against the reference's 3 A duty it
  would fail. The brief states no current.
- Weak points a reviewer could still raise (not graded, brief is silent): USB-A output only 200 mA; input limited
  to 0.75 A by a fuse and 1 A diodes on a charger capable of 3 A; 10 uF on PMID.
- Lesson: EDA Bench's low pass rate cannot be taken as a frontier weakness without this check. A real break needs
  a brief that states the duty (currents, which output feeds what) so that a different-but-valid design cannot be
  marked wrong and an under-built one can.

## 4. Analog Design Bench `sky130-capless-ldo-1v0-20ma-pvt`, lifted unchanged (transistor-level LDO, full PVT signoff)

Noted 2026-11-23. Details of the task, the lift and its licence limits: `docs/ANALOG_LDO.md` (evaluation only; the
bundle and the run folders stay local).

### GLM 5.3, our harness, two attempts (run `20261123-101121-train`, local only)

Limits: 80 turns, 300,000 output tokens, 32,000 per reply, 300 s per command, pod with 1 CPU / 1 GB / no network,
reasoning effort medium, $10 cap. Result: **0 of 2**, cost $0.99 for the solver.

| Attempt | Turns | Output tokens | Time | Hand-in | Benchmark verdict |
|---|---|---|---|---|---|
| 0 | 80 + 3 hand-in | 115,457 | 1,309 s | a circuit that passes the netlist check | 0 of 8: output 0.80 V away from 1.0 V at the nominal corner; the other seven checks are blocked behind that one |
| 1 | 80 + 3 hand-in | 26,063 | 368 s | a circuit that passes the netlist check | 0 of 8: output not regulated under load at the nominal corner |

- Vetting: no empty or cut-off replies in either attempt (the v1.3 handling was not needed); both stopped on the
  turn limit, far inside the token limit and inside the reviewer's 2,400 s; both handed in a file.
- What went wrong in attempt 0: 36 turns of device probing, much of it fighting "could not find a valid
  modelname" for transistor sizes outside the model's range and its own test-deck edits; first full circuit at
  turn 37; the last versions draw 28 mA with no load and do not regulate.
- What went wrong in attempt 1: a first circuit at turn 7 regulated at no load but drew 212 uA; the rewrite at
  turn 8 lost regulation under load; turns 10 to 80 were spent characterising the pass transistor one small edit
  per turn; the three hand-in edits did not restore the loop.
- Environment check made because of that error message: 17 transistor-size probes run in our pod (ngspice 44.2)
  and in the benchmark's own image (ngspice 46) give identical currents and identical errors.
- Caveat: the benchmark gives two hours and no turn limit. Attempt 1 used 6 minutes for its 83 turns, so under
  the benchmark's own budget it would have had many more turns. Neither attempt was converging when it stopped.

### Claude Opus 5.5, outside our harness, one attempt (local run folder `20261123-104400-outside-adb-capless-ldo-claude-opus`)

Claude Code 2.1.330 run headless on the owner's plan, effort high, the same task files in a pod with 1 CPU / 1 GB /
no network, reached through `scripts/outside_bridge.py`. Limits enforced by `scripts/outside_limiter_claude.py`:
80 replies, 300,000 output tokens, 32,000 per reply, $10 at list price, 2,400 s, 300 s per command.

**Passed: 8 of 8 on the benchmark's own verifier.** Used 25 replies, 19,247 output tokens (largest reply 7,143),
$0.91 at list price, 1,058 s; longest command 252 s.

| Check | Limit | Opus | Benchmark reference |
|---|---|---|---|
| DC regulation, worst deviation | 30 mV | 18.2 mV | 26.0 mV |
| No-load supply current | 100 uA | 87.2 uA | 92.5 uA |
| PSR 1 kHz at 1.5 V / 1.8 V | 30 / 35 dB | 34.1 / 38.2 dB | 34.3 / 40.9 dB |
| PSR 100 kHz / 1 MHz | 20 / 10 dB | 28.5 / 12.9 dB | 28.4 / 11.8 dB |
| Load-step excursion / tail | 150 / 30 mV | 74.6 / 18.0 mV | 130.7 / 26.0 mV |
| Start-up peak / settling | 1.05 V / 20 mV | 1.003 V / 2.3 mV | 1.002 V / 3.7 mV |

- Its design is its own: resistor bias into an NMOS diode, current-mirror amplifier with a low-threshold PMOS input
  pair, 2 mm pass device at L = 0.2 um, 26 pF of capacitance in total. The reference uses a beta-multiplier bias and
  977 pF. It wrote its own script for the full 30-point matrix and its reported worst cases agree with the verifier.
- Audit: 21 shell commands, all to the pod apart from one listing of its own folder; 3 file writes in its folder;
  two commands refused in advance by the allow-list (a local file write and a local loop); no web use; the
  reference solution was not reachable from its folder or the pod.

**Reading.** GLM 5.3 fails this task twice and Opus 5.5 passes it at the first attempt with a quarter of the turn
budget. The task separates the two models; it does not break the frontier. The paper's high failure rate does not
carry over to Opus 5.5 on this task.

### Afternoon batch, 2026-11-23: two more lifted tasks, two-pass rule, GLM gate

Rule set by the project owner: a first pass gets a second attempt; two passes mean the model solves the task
easily. All frontier runs outside our harness (headless Claude Code on the owner's plan), high effort, limits 80
replies / 300,000 output tokens / 32,000 per reply / 2,400 s / $10 at list price, pod 1 CPU / 1 GB / no network,
leak watchdog and limiter on every run. Run folders are local only.

Published results of the benchmark itself (github.com/Arcadia-1/analog-design-bench-code-a-chip, 3,600 attempts,
two hours each): GPT-6 Astra 148/150, Claude Opus 5.5 146/150, Claude Fable 5 117/150, Gemini 4 Argon 97/150,
GLM-5.3 48/150. Of the failures, Astra 1 of 2 and Opus 3 of 4 are at the two-hour limit; Fable 5: 24 of 33.
No task is failed by the top two models more than once in three attempts.

| Task | GLM 5.3 (our harness) | Opus 5.5 | Fable 5.2 |
|---|---|---|---|
| `sky130-capless-ldo-1v0-20ma-pvt` | 0/2 | 2/2 (1,058 s and 893 s) | 2/2 (868 s and 827 s) |
| `sky130-buf-ppsf-bs-gain1-sfdr90` | 0/2 (token budget spent on thinking, nothing written) | 2/2 (863 s and 391 s) | not run |
| `sky130-tia-zt8k-bw750m-noise5p-sfdr70-power5m-pt` | 0/2 (678 MHz of 750; a forbidden element) | 2/2 (SFDR 72.1 and 71.6 dBc) | 1/2: pass at 70.06 dBc, fail at 67.96 dBc (limit 70) |

- The one frontier failure: Fable 5.2, amplifier, attempt 2. Ended by itself at 1,219 s of 2,400 s, clean log, and
  reported the failure itself (SFDR fails at 14 of 15 points; its topology tops out at 67 to 69 dBc). It wrote that
  the 40-minute budget was used up when 20 minutes remained; the run has no clock.
- Validity work: the amplifier task needs ngspice 46 (its held-out bench uses `meas ... when x=<expression>`); the
  reference failed under 44.2, so `docker/Dockerfile.ee-worker-adb` adds the benchmark's own ngspice 46 to the
  worker. All three references then pass with the published numbers. Runs made before that on the amplifier are void.
- Void runs, not counted: seven attempts stopped by false alarms of our own leak watchdog (an agent reading its
  own saved output, listing its own memory folder, `which curl`, `cd ..` inside its folder) and two stopped by the
  operator to protect the plan allowance. The watchdog now acts only on a flagged command that actually executed,
  and treats the agent's own Claude Code folders as its own.
- Finding about the allow-list: under `--permission-mode dontAsk`, read-only shell commands run without asking
  wherever they point, so the allow-list does not confine reads. The watchdog is the guard.
- Fairness: every scored limit of the buffer and amplifier tasks appears in the task text (checked by script and by
  reading); GPT-6.2 Astra's independent read-only audit agrees (buffer "fair", amplifier "fair with caveats" about
  undisclosed partial-credit order): `docs/ADB_FAIRNESS_AUDIT_GPT.md`.

**Reading.** These tasks hand the solver the simulator and benches that measure what is graded, which is the kind
of task the decision of 2026-11-22 said to stop building. They separate GLM from the frontier and nothing more.

## 5. Whole-board version of task 1 (all routing removed, review hidden)

Noted 2026-11-23. `python3 tasks/review/build.py brief --all` -> `tasks/review/bundle_robotont_brief_all/`: the same
motor driver board with every track and via removed (24 nets, 39 missing connections), manufacturing rules and
their check kept, the same two hidden review rules. The task text states the motor-current path net by net and
which nets are on the controller side (checked against the netlist). Controls (`controls_all_grades.json`): the
original, a harmless re-cut, 0.7 mm power tracks and a single via pass; 0.6 / 0.5 / 0.25 mm power tracks, a motor
track through the controller side, one net missing and the blank board fail.

| Model | Attempt | Result | Used |
|---|---|---|---|
| GPT-6.2 Astra (Codex, high effort; 100 replies / 600,000 tokens / 2 h allowed) | 1 | **pass**: clean, rises 9 / 16 / 16 K, barrier kept | 769 s, 28 replies, 30,332 output tokens, $2.40 at list price |
| GPT-6.2 Astra, same settings | 2 | **pass**: clean, rises 11 / 16 / 16 K, barrier kept | 740 s, 29 replies, 29,183 output tokens, $2.33 at list price |

Astra's own notes: route the 5 A paths first with wide copper and parallel vias, keep the isolation gap, then
review bottlenecks and return paths. Four times the routing did not change the outcome: these two unstated rules
are the first things a frontier model checks.

## Where the frontier is reported to fail (web search of 2026-11-23, four research agents)

Exact figures as reported; most are for older models or other harnesses and need a fresh run.

| Family | Evidence | Objective grader |
|---|---|---|
| Whole-board routing at scale | PCBWorld D3-C (arXiv 2611.08175): Claude Opus 5.5 clean-pass 0.400 on 10 real boards with over 100 pads | yes (KiCad engine) |
| Analog layout with physical limits | AnalogLayoutWorld (arXiv 2611.16991): GPT-6 Astra 70.8 % acceptance; misses on electromigration via counts and shape limits | yes; repository not released |
| Custom layout, many PDKs | ICLayout-Bench (arXiv 2611.12982, MIT framework): GPT-6 Astra mean 77 to 80 public, 67 private | yes |
| Verification against hidden faults | Arm study, Nov 2026: Claude Opus 5 found 79.2 % of 806 seeded bugs and signed off with bugs remaining | yes; designs not public |
| Timing closure after place and route | TicTacBench (arXiv 2609.23363): best 53.3 % (GPT-5.4), post-route timing hidden from the agent | yes |
| Board schematic from datasheets | HWE-Bench (arXiv 2603.18102): 5 to 8 % whole-design correct for early-2026 models | yes |
| Over-claiming in the final report | Anthropic system cards as summarised by third parties: unverified inferences stated as fact | n/a |

Not found: any published result where Astra, Opus 5.5, Fable or Gemini 4 fail a small task for which they hold the
grader's own check.

## PCBBench pilot data (pcbbench.org, read 2026-11-24): what its failures are

An outside plan proposed lifting PCBBench's `buck 24v 5v 3a` as a "confirmed GPT-6 Astra failure of the Gate L2
electrical checks". Checked against the site's own data file (`/data/pilot.json`, 1,579 records, one attempt per
task, refreshed 2026-11-17) and its board gallery. Not lifted, for three reasons:

- The task's brief, seed and grader are not released ("a released public harness repository ... not available
  through this site yet"), so there is nothing to lift.
- The recorded reason for Astra's failure is not electrical: "BOM not orderable: C1 (MPN UPM1H101MPD not in catalog
  snapshot 2026-10); D3 ...; J1, J2 (MPN KF301-5.08-2P not in catalog snapshot 2026-10)", with ERC and DRC at zero
  critical. Claude Opus 5.5 on the same task: "attempt reached its budget before submission".
- Over all 82 published end-to-end boards, every failure is one of two kinds: budget reached before submission
  (42) or BOM not orderable against the benchmark's catalogue snapshot (27). No recorded failure is an ampacity,
  derating or switching-loop check.

What the data does show for the two top models (passes of valid attempts):

| Suite | GPT-6 Astra | Claude Opus 5.5 | Note |
|---|---|---|---|
| reason, datasheet, select, library, schematic, modify | all passed | all passed | saturated |
| debug | 5/6 | 6/6 | |
| review (find defects in a given design; includes clean designs) | 13/16 | 13/16 | `review-tp-s3-io` failed by both, 2/10 over all models; `review-c3-devkit-buses` 2/10 |
| layout (placement or routing of a given design) | 5/12 | 5/12 | nearly all failures at gate L0 with score 0; reasons not published; `layout-uext-esp32-power` 0/11 over all models |
| board (end-to-end from a brief) | 1/6 | 3/6 | failures are budget stops and catalogue lookups, see above |

Inside "BOM not orderable" two things are mixed: part numbers that are real but absent from the snapshot (a grader
artefact unless the solver was given the catalogue), and real inconsistencies such as "LCSC C23193 is 510 ohm, the
symbol says 5.1k" or "footprint 0603 vs catalog package 0805" (a part number recalled from memory that is a
different part). The second kind is a real weakness and is a seeded-fault class for a review task.

Reading: the published evidence for a frontier gap is in review (hidden defects, including clean designs that
must not be flagged) and in layout at scale, not in electrical closure of a specified converter.
