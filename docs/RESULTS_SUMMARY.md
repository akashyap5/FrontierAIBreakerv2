# Results summary (as of 2026-11-24)

One row per task. Full detail is in `TASKS_AND_PROBLEM_FAMILIES.md` and the root `README.md`.

- Harness runs (GLM, Kimi, Argon, Neon) used medium reasoning effort unless a row says otherwise. From 2026-11-25
  the harness re-sends only the newest 10 turns of command output in full (older output is cut to its first and
  last part) and logs the host and the cached share of input.
- Astra and Opus runs used their makers' own agent tools at high effort, with a leak watchdog and a logged command
  trail. "Clean log" means the trail was checked and nothing outside the workspace was read.
- Stats are passes / attempts. Links marked (local) point to files that are not in git: lifted benchmark content and
  generated bundles.

## A. Tasks that broke GLM 5.3 and Gemini 4 Argon (medium effort)

| Task | Summary | Fairness note | Model stats |
|---|---|---|---|
| **Hidden design review, six nets** on a real 5 A motor-driver board. [Prompt](../tasks/review/bundle_robotont_brief/task_prompt.md) | Route six removed nets. The rule check is given; an engineering review (copper wide enough for 5 A, 0.6 mm isolation gap) is announced but not spelled out. | Own task. Hidden rules judged fair by the judge model and by me, not yet by an engineer. Part of GLM's result was a harness bug (empty replies ended attempts), since fixed. Argon was never rerun at high effort. GLM 5.3 has no "medium" setting, so the true effort of those runs is unknown. GLM and Kimi were served by third-party hosts chosen by OpenRouter, some with more compressed weights than the maker's own; the host is logged from 2026-11-25. | GLM 0/14 at low and "medium" effort, and 0/2 at max effort (2026-11-25: one never routed, one left 9 of 10 connections open). Kimi K3.1 Pro (max effort) 0/1: fully connected, but 5 rule errors and a motor track 0.2 mm from the isolated side. Argon 0/2 (legal layout, motor track through the isolated side). Neon (high) 1/1, $3.09. Astra 1/1 in 13 min. Opus 5.5 1/1 in 14 min. Clean logs. |
| **Four-layer re-route** of a real 160-part board. [Prompt](../tasks/blackout/bundle_coldfire/task_prompt.md) | All routing removed (478 connections); route to zero rule errors. The solver has the rule check. | **Not a fair break.** Both Argon boards were still improving fast when the budget ended, so this is a budget stop. The GLM run is void (the sandbox dropped the 2.3 MB board; since fixed). | Argon 0/2, near misses, $8.93 (52 errors and 1 open; 7 errors and 29 open). GLM 0/2 in the void run. Astra not run; one Opus run was started and stopped by the operator, not counted. |

## B. Tasks that broke weaker or older models and are now solved by Astra and Opus with clean logs

| Task | Summary | Fairness note | Model stats |
|---|---|---|---|
| **Analog Design Bench: capless LDO**, lifted unchanged. [Prompt (local)](../tasks/adb_lift/bundle_sky130-capless-ldo-1v0-20ma-pvt/task_prompt.md) | Transistor-level 1.0 V regulator in SKY130, graded by the benchmark's own verifier over process, voltage and temperature. | Fair: every limit is in the task text. The solver holds the simulator and test benches, so it can run the graded check. Licence: evaluation only. | GLM 0/2. Opus 5.5 2/2 (1,058 s, 893 s). Fable 5.2 2/2. Published, 2 h budget: GPT-6 Astra 148/150 and Opus 5.5 146/150 across the benchmark. |
| **Analog Design Bench: buffer**, lifted unchanged. [Prompt (local)](../tasks/adb_lift/bundle_sky130-buf-ppsf-bs-gain1-sfdr90/task_prompt.md) | Unity-gain buffer with a 90 dB linearity target. | Fair (independent GPT audit agrees). Same checker-in-hand shape. | GLM 0/2 (budget spent thinking, nothing written). Opus 5.5 2/2 (863 s, 391 s). |
| **Analog Design Bench: amplifier**, lifted unchanged. [Prompt (local)](../tasks/adb_lift/bundle_sky130-tia-zt8k-bw750m-noise5p-sfdr70-power5m-pt/task_prompt.md) | Transimpedance amplifier with bandwidth, noise, linearity and power limits. | Fair with one caveat (partial-credit order not disclosed). Needed the benchmark's simulator version; earlier runs on the wrong version are void. | GLM 0/2. Opus 5.5 2/2. Fable 5.2 1/2: the failure stopped at half its time, wrongly believing the budget was used up. **The only valid frontier failure so far.** |
| **EDA Bench: charger board from a brief**, lifted unchanged. [Prompt (local)](../tasks/eda_lift/bundle_bq24295_power_path_board/task_prompt.md) | Design a complete BQ24295 charger board project from a written brief. | **Scoring unfair as a break.** Astra's board had zero rule, connection or schematic-match defects. The low score comes from a hidden profile of the reference design, and the brief allows Astra's different architecture. | Astra: benchmark score 0.05, no objective defect, 1,058 s, $3.57. Not counted as a failure. |
| **PCBWorld: board 0344**, lifted unchanged. [Prompt (local)](../tasks/pcbworld_lift/bundle_mavbridge_mavbridge/task_prompt.md) | Route a real 38-part board (64 connections) to PCBWorld's "clean pass". | Fair: the original routing passes, six control boards grade correctly, the solver holds the whole check. The published zeros are GPT-5.4-class models in PCBWorld's step-by-step tool. | Published: every model 0.00 on this set. Astra 2/2 (115 s, 94 s) by writing its own maze router. |

## C. Our own tasks that did not break the frontier, or were never run

| Task | Summary | Fairness note | Model stats |
|---|---|---|---|
| **Seven hidden faults in a change order.** [Prompt (local)](../tasks/eco_signoff/bundle/task_prompt.md) | A 42-part board as parts list, netlist and datasheets. A change to 24 V systems breaks seven parts the change never mentions; the solver signs off the whole board. | Independently audited: fair after fixes. 24 controls grade correctly. The grader can still mis-score oddly worded answers; both results below were confirmed by reading. | Astra 2/2 in about 80 s each, all seven found. A blind Opus 5.5 audit also found all seven. GLM not run. |
| **Hidden design review, whole board.** [Prompt](../tasks/review/bundle_robotont_brief_all/task_prompt.md) | The six-net task with every net removed (39 connections). | Same two hidden rules, wide margins. | Astra 2/2 (769 s, 740 s). GLM 0/1 plus one void. |
| **Two-layer re-route** of a KiCad demo board. [Prompt](../tasks/blackout/bundle/task_prompt.md) | All routing removed (86 connections); route to zero rule errors. | Fair after a grader correction (the grader had refilled the copper differently from the stated procedure). | GLM 0/2 (ran out of turns). Argon 1/1, 34 turns, $0.52. |
| **High-speed bus routing.** [Prompt](../tasks/hs_route/bundle/task_prompt.md) | Route a 5-bit bus across a ground-plane gap with length matching and spacing rules. | Fair, but the length budget was looser than intended. | GLM 2/4, then 2/2 with more budget. Argon 2/2 in 14 turns. Not a break. GLM 2/2 again on 2026-11-25 with the shortened history (13 and 27 turns, $0.57 in total), which was the check that the harness change does no harm. |
| **Fiber-weave skew.** [Prompt](../tasks/em_weave/bundle/task_prompt.md) | Predict timing skew from the glass weave of the board material. | Reference value uncertain by 10 to 15 %, so not usable as a strict grader. | Stopped early: GLM was already in tolerance with its own solver. |
| **Charger hot loop.** [Prompt](../tasks/powerpath_hotloop_direct/bundle/task_prompt.md) | Route the power stage of a charger board under a loop-inductance limit. | Controls pass. The simulation is a simple proxy. | Never run: the same shape was solved in 13 minutes on the six-net task. |
| **Our own 18-corner LDO.** [Prompt (local)](../tasks/analog_ldo_closure/bundle/task_prompt.md) | Licence-free version of the regulator task with every limit stated. | Controls pass. Solver holds the checker. | Never run. |

## D. Overnight 2026-11-25/26: Kimi K3.1 Pro (max effort, 80 turns) on analog and generated tasks

Kimi ran in our harness with an 80-turn cap. Rows marked budget-bound are tasks Kimi passes in the benchmark paper
with 2 hours (107-308 rounds; Astra needs 29-78), so they show an efficiency gap, not a capability gap. The dashboard's
"Legit failures" tab lists these runs (curation in `runs/curation.json`).

| Task | Summary | Fairness note | Model stats |
|---|---|---|---|
| **Analog Design Bench: amplifier, buffer, capless LDO, folded-cascode OTA**, lifted unchanged. | Same lifts as section B, plus the folded-cascode OTA. | Fair (benchmark's own verifier). Budget-bound: Kimi passes these in the paper with 2 h. | Kimi 0/1 on each, all at the turn cap ($0.6-1.3 each). Opus 5.5 2/2 on the first three (section B). |
| **[GENERATED] GEN-A1: SKY130 LDO, 2.45 V minimum supply.** [Prompt (local)](../tasks/gen_analog_night/bundle_gen_a1/task_prompt.md) | Our own 18-corner LDO task with the supply floor lowered from 2.7 V; generated by Claude from Kimi's analog-run behaviour (closes nominal, never the corner matrix). | All limits stated, solver has the checker, reference passes 18/18 with >= 3 % margin, gates and judge pass. Gemini Neon audit and Claude: fair, failure real. Softer variant: the original reference still passes. | Kimi 0/1: 82 turns, 5/18 corners, legal and stable but load step fails (undershoot 591 mV vs 300) at 30 uA ground current. **Astra 6.2 (high) 1/1: 18/18 corners in 25 turns, 7 min, clean log.** **Rerun with a 200-turn cap: Kimi passed 18/18 in 71 turns ($0.61), so the first failure was run-to-run variance.** A third run (80 turns) failed again (15/18 corners at the turn limit). **Kimi 1/3, Astra 1/1: a learnable task (sometimes solved), not a hard gap.** |
| **[GENERATED] GEN-A2: SKY130 LDO, 330 pF output capacitor.** [Prompt (local)](../tasks/gen_analog_night/bundle_gen_a2/task_prompt.md) | Same task with a 330 pF load capacitor; the original reference fails 10/18 (phase margin), and fixing it couples phase margin, settling and ground current. Reference re-tuned by hand. | As GEN-A1; overshoot and phase-margin limits relaxed to 460 mV / 53 deg so the reference clears 3 %. Gemini Neon and Claude: fair, failure real. | Kimi 0/1: 83 turns, 6/18 corners, over ground-current budget (137 vs 120 uA) and load step fails (undershoot 561 mV). **Astra 6.2 (high) 1/1: 18/18 corners in 18 turns, 5 min, clean log**; its phase margin 53.2 deg clears the relaxed 53 deg limit, not the original 55. A second Kimi run (80 turns) failed again: 13/18 corners, phase margin 48.9 deg, ground current 121 uA. **Kimi 0/2, Astra 1/1.** 2026-11-26, same harness and 80-turn budget for both: **Meta Muse Wonder (max) 0/1: 0/18 corners** ($2.96; cut at our $3 cap after turn 80, resumed from its checkpoint for the wrap-up and graded; does not regulate at -40 C / 3.6 V). **GPT-6.2 Astra via API (high) 1/1: 29/29 checks in 17 turns, $0.51**, after writing its own corner-sweep scripts. Muse on the lifted capless LDO also used all 80 turns and was cut by the cap before grading (not counted). **Mistral Large 4 (max) 0/2: 6/18 and 0/18 corners** ($0.65 and $0.38 per run). Mistral also failed the lifted Analog Design Bench capless LDO 0/2 (3/12 checks; no legal design), about $0.5-0.6 per run. **Gemini 4 Neon (max) run 1: pass, 18/18 at turn 79**, $6.80 (cut twice by our dollar caps and resumed from checkpoints; reached 17/18 at turn 24, redesigned five times, then returned to a passing design). **Neon run 2: pass, 18/18** (turn 78, $5.97; paused at turn 59 to keep the machine quiet, resumed from its checkpoint, ended by the per-attempt time limit with a passing design on disk). **Neon 2/2**: a reliable pass at about 12x Astra's cost and 4-5x its turns. Neon's own designs simulate about 10x slower than Astra's (about 30 s vs 3 s per corner), so its full checks often hit the 300 s command limit. A Claude Fable 5.2 run at max effort was stopped by a $2 rule after 6 turns (one reply spent its whole limit thinking); not counted. |
| **Hidden return-path bus routing (hs_hidden).** | Synthetic board, return-path rule hidden. | **Not a real failure.** Kimi crossed at the bridge (concept right) and missed only an unstated 0.2 mm keep-off; judged unfair. Hidden from the dashboard. | Kimi 0/1 ($0.35). |

## E. Overnight 2026-11-26/27: two harder LDO tasks aimed at Neon (generated by Claude, `tasks/gen_analog_night/make2.py`)

Same harness and 80-turn budget as section D, each run alone or with at most two others (launch gate on load).
Astra ran through Codex (ChatGPT plan). Both tasks passed the gate checks and the fairness judge.

| Task | Summary | Fairness note | Model stats |
|---|---|---|---|
| **[GENERATED] GEN-A3: LDO to a published spec.** [Prompt (local)](../tasks/gen_analog_night/bundle_gen_a3/task_prompt.md) | GEN-A2's LDO with limits from a published 130 nm capacitor-less LDO: ground current <= 60 uA (half of GEN-A2), undershoot <= 300 mV, 10-100 pF; plus output +/-1 %, PM >= 60, GM >= 12 dB. | Reference: Astra's GEN-A2 design with the bias resistor raised 370k -> 900k (29-53 uA). Neon's and Astra's GEN-A2 designs both fail it (88-112 uA). | Astra 1/1 (Codex, about 17 turns, 9.5 min). **Neon 1/1** (62 turns, $3.36). **Muse 1/1** (43 turns, $2.00). Mistral 0/1 (0/18, $0.57). |
| **[GENERATED] GEN-A4: precision LDO, 330 pF.** [Prompt (local)](../tasks/gen_analog_night/bundle_gen_a4/task_prompt.md) | GEN-A2 conditions with output +/-1 %, settling +/-9 mV, GM >= 12 dB, undershoot <= 250 mV, overshoot <= 350 mV. | Reference: Astra's GEN-A2 design unchanged. Calibration showed Neon's own GEN-A2 design already met these limits, so it narrows the search more than it raises the bar. | Astra 1/1 (Codex, about 17 turns, 9 min). **Neon 1/1** (64 turns, $3.87). Mistral 0/1 (0/18, $0.44). **Muse 0/1** (0/18 at the turn limit, $1.80; unstable at 330 pF: phase and gain margin failed in 52 of 72 corner conditions). |

**Did not break Neon.** Both tasks were easier for Neon than GEN-A2 (18/18 by turns 40 and 55, against 79), and
GEN-A3 was easy enough for Muse, which scored 0/18 on GEN-A2. What made GEN-A2 hard was stability with a 330 pF
load; GEN-A3 traded that for a power limit and GEN-A4 only tightened limits a good 330 pF design already meets.
Lead: 330 pF together with 60 uA. Astra's low-power design misses settling at 2 corners there (48 mV late error
vs 18), so a reference must be tuned first. Meta and Mistral keep failing wherever the 330 pF load is present (GEN-A2, GEN-A4) and Muse passes when it is not
(GEN-A3): output-capacitor stability is the cleanest separator between the US frontier and those two. Spend for these
runs: Neon $7.23, Mistral $1.01, Muse $3.80.

Two harness findings: (1) Neon's own designs simulate about 10x slower than Astra's (about 30 s vs 3 s per corner),
so its full checks often hit the 300 s command limit; most of the "slow runs" were this, not machine load.
(2) The Codex leak watchdog stopped every Codex process, not only its own run's; fixed (per-run PID), and a search
that excludes `.codex` is no longer flagged.

## F. 2026-11-27 day: a difficulty dial on the LDO, generated benchmark variants, ladder runs

Same harness (80 turns, 300 s commands). Astra ran through Codex (ChatGPT plan, $0). Ladder runs:
GLM-5.3 x2 -> Kimi K3.1 Pro x2 -> Mistral Large 4 x2 -> Muse x1 -> Neon x1, all at max effort, $20 cap per task; a rung
runs unless the one below passed 2/2. Results still arriving are marked "running".

**LDO difficulty dial** (one SKY130 LDO, one coupled lever added per step; builders `make2.py`, `make3.py`):

| Task | Lever added | Reference | Astra (Codex) | Neon | Muse / Mistral |
|---|---|---|---|---|---|
| GEN-A2 | 330 pF output capacitor (stability) | hand-tuned | 17 turns | pass at turns 78-79 (2/2) | 0/1 / 0/2 |
| **GEN-A5** [Prompt (local)](../tasks/gen_analog_night/bundle_gen_a5/task_prompt.md) | + ground current <= 60 uA (GEN-A2 allowed 120; Neon's GEN-A2 designs drew ~89) | Astra's GEN-A2 design, bias 830k, Miller cap 12 pF, zero resistor 3k (a bias cut alone failed settling) | pass, 48 turns | **pass at turn 80 of 80** ($4.42; 9 commands hit the 300 s limit) | fail ($4.73) / fail ($0.37) |
| **GEN-A6** [Prompt (local)](../tasks/gen_analog_night/bundle_gen_a6/task_prompt.md) | + phase margin >= 60 deg and undershoot <= 260 mV (Neon's GEN-A5 pass had 59.8 deg / 274 mV) | Astra's GEN-A5 design unchanged (63.1 deg / 247 mV) | pass, 57 turns (62.9 deg / 217 mV) | **0/2**: run 1 9/18 corners (undershoot 286.5 mV, overshoot 497, settling 132 mV; $5.32); run 2 10/18 fail on a direct grade (PM 63.5 ok, undershoot 284.5 mV, settling error 306 mV at 10 pF; $4.44; the harness grade itself timed out at the 900 s sandbox cap). Both runs had 7-8 command timeouts during host overload: user and Claude agree these are breaks (failure margins large; Neon passed GEN-A5 with 9 timeouts); third run cancelled. **Fable 5.2 1/1** (Claude Code, 14 turns, 24 min; PM 68.9 deg, undershoot 242.2 mV; a first attempt was void, stopped by a watchdog false positive since fixed). | not run |

**Difficulty levers learned.** Coupled constraints raise difficulty; independent tightening does not. The 330 pF load
(stability) is the lever that separates the US frontier from Muse and Mistral (they fail every task with it, Muse
passed GEN-A3 without it). Adding a bias budget (GEN-A5) and a stability-vs-transient pair (GEN-A6) each raised
Astra's turns (17 -> 48 -> 57) and pushed Neon to the end of its budget. Tightening limits a good design already meets
(GEN-A4) or trading the hard lever away (GEN-A3) made tasks easier for Neon. Calibration before spend: measure
candidate designs with all limits open, apply limit sets offline (scratchpad `calib/analyze.py` method).

**Generated Analog Design Bench variants** (`tasks/gen_analog_night/make_adb_variant.py`; one limit changed where the
published reference has slack, in the task text, the verifier and any public script that repeats it; bundles under
the git-ignored `tasks/adb_lift/`, licence CC BY-NC). Base tasks chosen because published Kimi K3.1 Pro / GLM-5.3 fail them.

| Task | Change | Reference (real verifier) | Ladder so far |
|---|---|---|---|
| GEN-B1 gain-8 sampling OTA | power 10 -> 7 mW | 6.31 mW, pass | GLM 0/2, Kimi 0/2 (attempt 2 near miss: only phase margin 58.8 vs 60 deg and one output-range point failed; its design drew 2.7 mW), Mistral 0/1 (+1 void: paused clock), Muse 0/1 (8.07 mW > 7 mW: the first fail on the new lever), **Neon 1/1 pass** (15/15: 5.71 mW, PM 72.4 deg, settling 7.1 ns; final design written at turn 76 at <= ~$8.10, inside the $8.25 per-attempt rule; $8.63 total). Fable 5.2 pass (14 turns: 4.62 mW, noise 755 uV). Astra 14/15, **not a legitimate fail**: output swing read -inf at sf/1.98 V/85 C because the benchmark's swing bench sweeps only +/-20 uV; its design has 96.3 dB gain there and a real swing of 2.41 V (checked with a +/-100 uV sweep). The window is a hidden ~96 dB gain floor inherited from the benchmark (visible only in the bench file); the gain-1 tasks have it at nominal only. To disclose in later variants. |
| GEN-B2 gain-1 sampling OTA | settling 40 -> 37 ns | 34.3 ns, pass | GLM 0/2, Kimi 0/2 (no working circuit at nominal), Mistral 0/2, Muse 0/1 ($3.18), **Neon 0/1: clean break** (80 turns, $5.13, 3 command timeouts; final design phase margin 47.35 deg vs 60 at nominal, confirmed with the public loop bench; its earlier power and common-mode failures were fixed by the change that broke the phase margin). **Astra 1/1** (Codex, 74 turns, 26 min). Astra's review of the failure: legitimate. **Fable 5.2 1/1** (Claude Code, 15 turns, 17 min; PM 85.5 deg). Note: Neon failed the benchmark's original coupled limits, not the 37 ns change. |
| GEN-B3 6-bit async SAR ADC | power 3 -> 2.3 mW | **not gradable here**: 4 parallel transients exceed the 2 GB pod (OOMKilled); serial takes > 900 s, the sandbox command cap | not run |
| GEN-B4 first-order delta-sigma ADC | SNDR 40 -> 45 dB | 48.5 dB, pass | GLM 0/1, Kimi 0/1 (SNDR 31.7-37.4 dB), Mistral 0/2, Muse 0/1 (SNDR 31-40 dB) (voids from a paused clock not counted). **Neon 1/1 pass** (SNDR 47.4-51.3 dB, 1.56 mW, $7.75; the harness grade produced no output and was redone directly). **Astra 1/1** (80 turns, SNDR 48.9-53.3 dB). |
| GEN-B5 gain-1 sampling OTA | GEN-B2 + power 5 -> 4 mW + the gain-8 task's common-mode recovery limits (100/5/1 mV), mined from today's traps | reference 3.07 mW pass; Astra's and Fable's GEN-B2 designs also pass (3.82, 3.98 mW). Astra fairness review: FAIR 8/10; its fixes applied (settling sampled at 37 ns, nominal gate disclosed) | Mistral 0/2 (sanity passed). **Neon 0/1: budget fail** ($8.25 reached at turn 72; its design at that moment fails settling 50.3 ns vs 37 and static error 0.092 % vs 0.01 % at sf/1.98 V/80 C, the corner it was debugging; power 2.61 mW and CM recovery passed; Astra review: legitimate, no artifact). **Fable 5.2 0/1** (14/15: static error 0.0146 % vs 0.01 % at the same corner; it cut power to 2.49 mW and stopped itself at turn 14 of 80). **Astra 1/1** (60 turns, $2.19: kept power at 3.16 mW and met static error 0.0071 % at the hot corner, where Fable and Neon had cut power to about 2.5 mW and lost loop gain; two earlier Astra runs were void from limiter and watchdog bugs, both fixed). |
| GEN-B6 gain-8 sampling OTA | power <= 5 mW and noise <= 850 uV together (coupled), swing sweep window stated; reference = Fable 5.2's GEN-B1 design (the published one draws 6.31 mW) | Fable's design passes (4.62 mW, 755 uV); Neon's and the published GEN-B1 designs fail the nominal gate (power), Astra's fails power and noise. Astra fairness: FAIR 8/10, text fixes applied | Mistral 0/2 (sanity passed). Neon not run (stopped at the user's request) |

The four lifted originals were started and stopped at the user's request (generated tasks only); those runs are hidden.

**Harness fixes today.** (1) Dashboard hides any run that ended without a graded attempt (killed, crashed, pod error);
cut-off attempts in kept runs count as void. (2) Sandbox client retries up to ~90 s when the API proxy reports
"connection refused" (a pod restarting under load; the request never arrived). (3) The progress curve graded up to 12
workspace snapshots with the full grader after each attempt: hours on Analog Design Bench tasks; now capped at ~600 s
total (`PROGRESS_BUDGET_S`). (4) An orphaned pod kept simulating for a killed run; killing an orchestrator does not
release its pods. (5) Resource monitor and launch gate (at most 4 jobs, load < 6) used for every launch.

**Spend.** OpenRouter total $156.63 of the $250 limit at 12:40 on 2026-11-27 ($93.37 left); GEN-A5 about $9.50,
ladders so far about $25. Astra runs $0 (ChatGPT plan).

## G. 2026-11-28: the harness is part of the result (Neon vs Neon + agy)

Results are reported per model **and harness**. "Neon" is Gemini 4 Neon through OpenRouter in our own harness
(`orchestrator`); "Neon + agy" is the same model in Google's Antigravity CLI (Google AI Pro plan). The dashboard shows
them as separate tabs; so are "Astra + Codex" (Codex CLI) and "Fable + Claude Code" (headless Claude Code).

| Task | Neon (our harness) | Neon + agy | Neon + agy replies, list-price cost |
|---|---|---|---|
| GEN-A6 (60 deg PM, 260 mV undershoot) | 0/2 | 1/1: PM 66.1 deg, undershoot 241.5 mV | 37, $1.74 |
| GEN-B2 (gain-1 OTA, 37 ns) | 0/1 | 1/1: PM 70.9 deg, 23 ns, 4.79 mW | 64, $4.65 |
| GEN-B5 (gain-1 OTA, 4 mW, CMFB) | 0/1 (cost cap) | 1/1: static 0.0085 %, 3.24 mW | 80 (reply limit; final upload on reply 80), $5.74 |

Same task text, pod, grader and budget (80 replies, 300k output tokens, $8.25 at OpenRouter list prices, 2 h).
One attempt each. Also GEN-A1: Gemini 3.8 Flash + agy 1/1 (46 replies).

**Outside evidence.** Google's Neon model card (via [The New Stack](https://thenewstack.io/gemini-neon-antigravity-harness/)),
SWE-sweep, provider harness vs the shared mini-SWE harness: Neon 12.8 % -> 39.0 % (Antigravity), Claude Opus 5.5
3.6 % -> 10.1 % (Claude Code), GPT-6.2 Sol 11.6 % -> 8.3 % (Codex). So a large harness gain is confirmed for Neon and
also reported for Claude Opus; the GPT model did not gain. No public figure for Astra or Fable. Our only like-for-like
point: Astra passed GEN-A2 both in our harness and in Codex (an easy task for it).

**agy setup notes.** `run_agy_bundle.sh` + `agy_watch.py` (scratchpad): hard stop only on certain leaks, other unusual
actions flagged for review; a run may read only its own `~/.gemini/antigravity-cli/brain/<conversation id>`; web,
browser, subagent and knowledge tools blocked; 3 hand-in replies after the reply limit (resume with
`agy --conversation`). Four Flash and two Neon attempts were void from watchdog false stops before these rules.

## Leads

Nothing broke GPT-6.2 Astra or Claude Opus 5.5. Every task they were given had the same property: the answer could be
checked from files in the workspace, by running a simulator, a rule check or a calculation, and they checked. The one
valid frontier failure is behavioural: Claude Fable 5.2 stopped an analog task at half its time because it believed the
budget was spent, and in all four of its valid analog runs it left scored test points unsimulated. One outside signal
is worth a question to an engineer: on PCBBench every GPT-6 family model failed the single "excess sleep current"
fault-finding task that both Claude models passed, though that benchmark publishes neither the task nor the reason.
Three areas were never tested and are the natural place for a seed built on a known industry problem: work too large
to review or route in a few commands, faults that must be computed from copper shapes (a person sees them at a glance
in a layout viewer), and problems whose deciding information is not in any file, such as bench measurements,
part availability or what the customer really needs.
