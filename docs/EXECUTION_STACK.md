# Execution stack — a reading guide for code review

Read top to bottom. Sections 0–11 follow one task through the pipeline in the order it actually happens when you run

```bash
.venv/bin/python -m orchestrator.main --mode training --env configs/local.env
```

Sections 12–14 cover what sits around the pipeline: task builders, runs outside our harness (Codex, Claude Code,
Antigravity), and the review questions still open. Line numbers are for the code as of 2026-11-30; function names
are stable if lines drift. About 2,400 lines of Python in `orchestrator/`, `docker/` and `scripts/`.

## 0. The one-screen picture

```
main()                                orchestrator/main.py
 ├─ Cfg.load()                        config.py           env file + --set overrides
 ├─ SandboxPool.claim() → health()    sandbox_client.py   which EE tools the worker image has
 └─ for each task: process_task()     main.py
     ├─ Stage 0  LeverSelector.pick() + TaskGenerator.generate()     generator.py → llm.py
     │           (or --recheck BUNDLE: skip generation, verify an existing bundle)
     ├─ verify()                                                     main.py
     │   ├─ Stage 1  stage1()         gates.py   compile / NOP / oracle, inside a pod
     │   ├─ Stage 2  stage2()         gates.py   static audit + LLM judge
     │   └─ on failure: TaskGenerator.repair(), loop (max MAX_REPAIR_RETRIES)
     ├─ Stage 3  solver ladder        main.py → solver_runner.probe() → rollout()
     │   └─ rollout(): solver pod (prompt + workspace only) → budget/stop rules → pull files
     │                 → solver pod deleted → NEW pod → grade() + progress curve
     ├─ Stage 4  telemetry row        telemetry.py   feeds the lever bandit
     └─ every N tasks: prompt_evolver.evolve()
```

Everything that touches a pod goes through `sandbox_client.py` (orchestrator side) and `docker/sandboxd.py`
(pod side). Nothing else talks to Kubernetes, except `scripts/outside_bridge.py` (section 13), which reuses the
same client.

## 1. Entry point and run loop — `orchestrator/main.py` (368 lines)

| Line | Function | What to check |
|---|---|---|
| 277 | `main()` | Flag parsing (`--mode`, `--env`, `--set`, `--recheck`), the `ctx` dict passed everywhere, the per-task loop, the `finally` that always cleans up pods and writes `run.json`. `STOP_AFTER_VALID` early stop at ~349. |
| 117 | `process_task()` | The whole life of one task. Three exits: rejected, generation-mode export, or the solver ladder. |
| 65 | `verify()` | Stage 1 → Stage 2 → repair loop. Stage 1 and Stage 2 share one retry budget. |
| 181–221 | ladder block in `process_task()` | Steps run in order; the next step runs only if this step's pass rate ≤ `BAND_HI` (or `LADDER_RUN_ALL=1`). Pass rate counts only `good` rollouts (line 202: `error` attempts excluded). The last step that ran decides the band. |
| 229–248 | band decision | `no_valid_grade` failure mode; `unfair_hard` → `rejected_unfair`. |
| 28 | `track()` | Writes `status.json` on every step; the dashboard reads only this for live state. |
| 20 | `REWARD` | Outcome → lever reward table (bandit). |

Review questions: can a task be marked `valid` without passing Stage 1 and Stage 2? (Line 178 guards it.)
Can an infrastructure error count as a solver failure? (No: `good` filters `error` rollouts.)

## 2. Configuration — `orchestrator/config.py` (120 lines)

One dataclass, `Cfg`. Precedence: `--set KEY=VALUE` > real environment variable > env file > default.
`Cfg.ladder` (line 103) parses `SOLVER_LADDER="name=model@k,name=model@k"`.

The settings that decide whether an attempt passes or fails (all at lines 55–72):

| Setting | Default | Meaning |
|---|---|---|
| `MAX_SOLVER_TURNS` | 80 | replies per attempt |
| `SOLVER_TOKEN_BUDGET` | 360,000 | output tokens per attempt, thinking included (runs used 300,000) |
| `SOLVER_REPLY_MAX_TOKENS` | 32,000 | per reply |
| `SOLVER_ATTEMPT_TIMEOUT_S` | 3600 | wall clock per attempt (runs used 7200) |
| `SOLVER_ATTEMPT_MAX_USD` | 0 (off) | model spend per attempt; runs used 8.25 |
| `SOLVER_WRAPUP_TURNS` | 3 | hand-in replies after the turn or token limit (not after the cost cap) |
| `SOLVER_HISTORY_FULL_TURNS` / `_TRIM_BATCH` / `_KEEP_CHARS` | 10 / 5 / 400 | older command output is shortened |
| `GRADE_TIMEOUT_S` | 180 | grader time (Analog Design Bench tasks need 900–1800) |
| `MAX_RUN_COST_USD` | 3.0 | safety cap for the whole invocation, not a fairness limit |

## 3. Sandboxes — `orchestrator/sandbox_client.py` (178 lines) + `docker/sandboxd.py` (123 lines)

This is the security boundary; read it carefully.

| File:line | Function | What it does |
|---|---|---|
| sandbox_client.py:126 | `SandboxPool.claim()` | Waits for a warm pod, then `_try_claim()`. |
| sandbox_client.py:143 | `_try_claim()` | Relabels a pod `pool=warm → claimed` with a `resourceVersion` precondition, so two claimers cannot get the same pod. The Deployment starts a replacement. |
| sandbox_client.py:160 | `release()` | Deletes the pod. Pods are never reused. |
| sandbox_client.py:169 | `cleanup()` | Deletes this run's claimed pods. A killed orchestrator does NOT run it: orphaned pods keep running. |
| sandbox_client.py:55 | `_req()` | All traffic via the API-server pod proxy. Retries a 503 containing "connection refused" for up to ~90 s (a pod restarting under load); other connection errors stop after 4 tries. |
| sandbox_client.py:83–90 | `push` / `pull` / `exec` | tar.gz up, tar.gz down (`read_tar` caps a file at 16 MB), run a command. |
| sandboxd.py:67, 85 | `do_GET` / `do_POST` | Pod side: `/health`, `/upload`, `/download`, `/exec`. `safe()` (line 21) blocks path escapes. |

Pod hardening lives in YAML: `deploy/base/warm-pool.yaml` (non-root, read-only root filesystem, no capabilities, no
service-account token), `deploy/base/sandbox-template.yaml` (deny-egress NetworkPolicy),
`deploy/overlays/local/kustomization.yaml` (iptables egress guard, pinned image tag; `scripts/pin_image.py`).

Local limits that look like model failures (found 2026-11-27): pods are 2 CPU / 2 GB (the SAR ADC verifier is
OOM-killed, so GEN-B3 is blocked); the pod exec server kills any command at ~900 s whatever `GRADE_TIMEOUT_S` says;
an OOM or restart shows up as HTTP 503 "EOF" / "connection refused".

## 4. Stage 0, generation — `orchestrator/generator.py` (125 lines)

| Line | Function | What it does |
|---|---|---|
| 47 | `LeverSelector.pick()` | Thompson sampling over enabled levers in `configs/levers.json`, filtered by `DOMAINS` and the pod's tools. |
| 82 | `sample_theta()` | The random parameter vector θ the generator must derive numbers from. |
| 101 | `TaskGenerator.generate()` | User message = levers + difficulty + domain notes + θ. System prompt `prompts/generator_system.md` or the newest evolved version (`active_prompt()`, line 14). |
| 115 | `repair()` | Sends gate failures back; the model returns only changed files. |

`configs/levers.json` also holds disabled levers with `evidence` from hand-built tasks (the analog difficulty
dial); they are documentation, never sampled. The reply is parsed by `orchestrator/bundle.py`: `parse_files()`
(line 22) splits `<<<FILE path>>> … <<<END>>>` blocks; `Bundle.validate()` (89) checks required files;
`Bundle.submission()` (74) builds "what a solver would hand in" from workspace + overlay.

## 5. Stage 1, deterministic gates — `orchestrator/gates.py:59` `stage1()`

Runs in one fresh pod. In order:

1. **compile** — `meta.sanity_cmd` on the starter and on the reference.
2. **NOP** — the untouched starter, an empty submission and every `trivial_baselines/*` must all FAIL.
3. **oracle** — the reference must PASS, clear every numeric limit by `MIN_REF_MARGIN` (3 %), and grade identically twice.

`grade()` (line 43) is the single place a grader is executed; `parse_grade()` (line 29) reads the last JSON line.
A grade of `None` ("oracle produced no result") is a grader timeout or killed pod, not a failed design.

## 6. Stage 2, fairness — `orchestrator/gates.py:173` `stage2()`

`static_audit()` (line 144): checks that need no LLM (prompt names the deliverable, grader does not read the
reference, no network, no unseeded randomness, prompt does not leak the reference). Then the judge model gets the
whole bundle with `prompts/quality_judge_system.md` and returns `{"fair", "issues", "patch_suggestion"}`. A static
failure overrides a "fair" verdict.

`"fairness"` in `meta.json` switches the judge: `hidden_review` appends `prompts/quality_judge_hidden_review.md`
(see `docs/HIDDEN_REVIEW.md`); `external_benchmark` (a lifted published task) stores the findings without
blocking, and each failed attempt is judged by hand.

## 7. Stage 3, solver rollouts — `orchestrator/solver_runner.py` (397 lines)

Read the header comment first (lines 1–30): the isolation contract and failure definition v1
([FAILURE_DEFINITION.md](FAILURE_DEFINITION.md)).

| Line | Function | What it does |
|---|---|---|
| 33 | `budget_text()` | The budget sentence appended to the solver system prompt. `SOLVER_PROMPT_VERSION` (line 30) is stored with every attempt; pass rates from different versions are not pooled. |
| 46 | `history_view()` | Shortens command output older than `SOLVER_HISTORY_FULL_TURNS`, in batches so the prompt cache survives. |
| 76 | `_tool()` | One tool call in the pod: `bash`, `write_file`, `submit`. |
| 109 | `_collect()` | Copies the deliverable files out of the workspace (final result and snapshots). |
| 122 | `_progress()` | Grades up to 12 deliverable snapshots for the progress curve; total capped by `PROGRESS_BUDGET_S` (600 s, line 119). |
| 158 | `rollout()` | The agent loop, below. |
| 384 | `probe()` | k rollouts in a thread pool (`MAX_CONCURRENCY // 2`). |
| 390 | `classify()` | Pass rate → `too_easy` / `golden` / `easy` / `zero`. |

`rollout()` in order:
- **Resume** (165–181): an attempt cut off by a kill or outage continues from its checkpoint (`RESUME_FROM`).
- **Solver pod** (195): receives only `task_prompt.md` + `workspace/`.
- **Stop rules** (217–237), checked before each turn: `turn_limit`, `token_budget`, `cost_limit`, `attempt_timeout`;
  in the loop: `no_tool_calls` (two replies in a row), `reply_timeout` (second slow reply), `submitted`.
- **Hand-in turns** (222–232): after `turn_limit` or `token_budget` (not `cost_limit`) the solver gets
  `SOLVER_WRAPUP_TURNS` replies to write down its result; the stop reason is already fixed.
- **Spend** (260): `out["cost_usd"]` adds each reply's `_cost` from `llm.py`.
- **Snapshots** (343–346): when the deliverable's md5 changes, keep a copy for the progress curve.
- **Grading** (~350–372): pull the deliverable; solver pod deleted; a fresh pod runs the grader; `failure` lists
  failed checks; `label` = `pass` / `candidate_failed` / `no_candidate` / `infra_error`.

Every stop reason is graded as the workspace stands: a passing state is a pass, a budget stop is a solver failure,
only faults outside the model's control set `error` (excluded from the pass rate).

## 8. Graders' helper library — `docker/eelib.py` (381 lines)

Baked into the worker image; imported by generated `oracle_grade.py` files.

| Line | Function | Used for |
|---|---|---|
| 27, 41 | `ngspice()`, `meas()` | Run a netlist, read `.meas` results. |
| 59–124 | `parse_netlist`, `subckt_ports`, `element_values`, `scaled_netlist`, `audit_netlist` | Continuation-aware netlist parsing, so formatting cannot dodge a grader. |
| 171–292 | `sexpr`, `kicad_board()`, `kicad_drc()`, `kicad_pads()` | Parse a KiCad board, run its rule check, list pads. |
| 318 | `Grader` | `check` (numeric limit), `count` (integer budget), `require` (boolean); `finish()` prints the result JSON. |
| 370 | `guard()` | Any grader exception becomes a graded failure, never a crash. |

Lifted Analog Design Bench tasks do not use `eelib`: their bundle's `oracle_grade.py` calls the benchmark's own
verifier (section 12).

## 9. LLM client — `orchestrator/llm.py` (179 lines)

`chat()` (line 29): streaming request through OpenRouter, retries, waits out our own network outages
(`NET_OUTAGE_WAIT_S`), raises `BudgetExceeded` at `MAX_RUN_COST_USD`. `_stream()` (88) assembles content, tool
calls, reasoning, and per-reply cost and token counts; cost comes from OpenRouter's `usage.cost` (lines 105–107),
0 if the provider omits it. `_cache_marks()` (139) adds prompt-cache markers. `extract_json()` (153) pulls the
judge's verdict out of free text.

## 10. Stage 4, memory — `orchestrator/telemetry.py`, `orchestrator/prompt_evolver.py`

`Telemetry.lever_stats()` (line 77) turns past task rows into per-lever `(n, reward_sum)` for the bandit.
`ArtifactStore` (109) writes run files via fsspec; `prune_resume_data()` (115) keeps transcripts for the newest
`KEEP_RESUME_RUNS` runs. `prompt_evolver.evolve()` (49) rewrites only the EVOLVABLE section of the generator
prompt and rejects candidates that touch the CORE section or grow too much.

## 11. Dashboard — `orchestrator/dashboard.py` (315 lines), `orchestrator/dashboard.html`

Read-only over `runs/` except `POST /api/launch` and `/api/stop`. Binds to 127.0.0.1, refuses cross-origin POSTs.
Not part of the pipeline's correctness, but it decides what the results look like:

- `interrupted()` (line 96): hides runs that ended without any graded attempt. Cut-off attempts in non-live runs
  are shown as void.
- `task_status()` (71): a run listed as `closed` in curation reads "done".
- `runs/curation.json`, read by `state()` (121): `hidden` (runs not shown), `legit` (failure checked as fair),
  `notes` (a note starting `VOID` or `NOT RUN` voids that attempt), `closed`, and `external` (attempts run outside
  our harness, per task title: `model`, `harness`, `passed`, `note`).
- `dashboard.html` `mkey(model, harness)`: one tab per model family **and harness**. Our API-harness runs show as
  the bare family ("Neon"); runs in a provider's own agent show as "Neon + agy", "Astra + Codex",
  "Fable + Claude Code". These are separate results and never pooled.

## 12. Task builders — `tasks/`

Each family writes a bundle directory; `--recheck <bundle>` runs it through the gates and the ladder.

| Path | What to read |
|---|---|
| `tasks/analog_ldo_closure/` | the SKY130 LDO family: `build.py`, `ldo_lib.py`, `spec.json`, `golden_ldo.cir`, controls; each bundle's workspace ships a public checker `check_ldo.py` that solvers may run |
| `tasks/gen_analog_night/make.py`, `make2.py`, `make3.py` | GEN-A1 … A6: LDO variants that change named limits (`spec_over`) with a model-derived reference (`golden_gen_a*.cir`); bundles `bundle_gen_a*`, grade controls `controls_gen_a*` |
| `tasks/adb_lift/build.py` | wraps an Analog Design Bench task and its own verifier into a bundle |
| `tasks/gen_analog_night/make_adb_variant.py` | GEN-B1 … B6: benchmark variants that change named limits (`VARIANTS`), optional reference override (`refs/`); bundles go to the git-ignored `tasks/adb_lift/bundle_gen-*` |
| `tasks/blackout/`, `review/`, `review_gen/`, `eda_lift/`, `pcbworld_lift/`, `hs_route/`, `em_*`, `eco_signoff/`, `design_budget/`, `powerpath_hotloop_direct/` | the board-level and EM families (see `docs/TASKS_AND_PROBLEM_FAMILIES.md`) |
| `scripts/grade_controls.py` | grade a folder of control designs (and any outside attempt) with a bundle's grader in a fresh pod |
| `scripts/sbx.py`, `scripts/regrade.py` | run a directory in a fresh pod; regrade a run's saved submissions |

Benchmark content stays out of git (licence): lifted bundles and their references are git-ignored.

## 13. Runs outside our harness — provider CLIs on the Mac

Used for free frontier probes on subscription plans: Astra via the Codex CLI (ChatGPT plan), Fable/Opus via headless
Claude Code (Claude plan), Gemini (Neon, Flash, Hydrogen) via the Antigravity CLI `agy` (Google AI Pro). Same shape
for all three:

```
 Mac: agent CLI in an empty work dir      ./pod 'cmd' → 127.0.0.1:PORT     sandbox pod (as in section 3)
      TASK.md = task_prompt.md + env text  scripts/outside_bridge.py          no network, starting workspace only
      watchdog + limiter on its events     (logs every command to commands.jsonl)
 end: bridge /finish copies the deliverable out → scripts/grade_controls.py grades it in a fresh pod
```

| Piece | In the repo | Newer working copy (session scratchpad, not yet in git) |
|---|---|---|
| bridge | `scripts/outside_bridge.py` | — |
| Codex runner | `scripts/outside_run_codex.sh` | `run_codex_local.sh` (per-run watchdog patched to its own PID; limiter matches its own session) |
| Claude Code runner | `scripts/outside_run_claude.sh` (paths anonymized) | none left: the variant used for the Fable runs is no longer in the scratchpad |
| agy runner | — | `run_agy_bundle.sh` (model probe + retry, 3 hand-in replies via `agy --conversation`) |
| watchdogs | `scripts/outside_watchdog.py`, `outside_watchdog_claude.py` | `watchdog_eda.py`, `agy_watch.py` (two tiers: hard stop on certain leaks, flags for review otherwise; own `~/.gemini/antigravity-cli/brain/<conversation id>` allowed) |
| limiters | `scripts/outside_limiter.py`, `outside_limiter_claude.py` | `limiter.py`; agy limits live in `agy_watch.py` (replies, output tokens, list-price cost, time) |

Isolation, honestly stated: the agent runs as the user on the Mac. Codex `-s workspace-write` blocks writes outside
the work dir but not reads; `agy --dangerously-skip-permissions` blocks nothing. A read of the repo is detected
by the watchdog and voids the run, it is not prevented. Policy (2026-11-28): these runs are exploratory; each is
audited from `commands.jsonl` + the event stream by the parser plus two model judges (never the run's own model);
results we report are confirmed through our API harness, where the model has no filesystem access.

Results are reported per model and harness (section 11). Neon + agy passed GEN-A6, B2 and B5, which Neon failed in
our harness: see `docs/RESULTS_SUMMARY.md` section G.

## 14. Open review questions

1. **Cost cap did not fire.** Neon's GEN-B5 attempt ran past `SOLVER_ATTEMPT_MAX_USD=8.25` and was graded by hand
   with `stop_reason=cost_limit`. The check (solver_runner.py:220) reads `out["cost_usd"]`, which sums `_cost`, which
   is 0 when OpenRouter's stream omits `usage.cost` (llm.py:107). Unverified; needs a test with a fake stream.
2. **Hand-in turns vs the cost cap.** No hand-in replies after `cost_limit` (by design); the agy runner gives them
   only after the reply or token limit. Confirm this matches the failure definition text.
3. **Progress-curve cap.** `_progress` picks `PROGRESS_BUDGET_S // final_seconds` snapshots: on a grader slower than
   600 s it grades only the final one. Intended, but check the label logic with one snapshot.
4. **Orphaned pods.** `cleanup()` does not run when the orchestrator is killed; pods are deleted by run label by hand.
5. **Outside-harness scripts are not in git.** The working copies (`run_codex_local.sh`, `run_agy_bundle.sh`,
   `agy_watch.py`, `watchdog_eda.py`, `limiter.py`, plus the launch gate and monitor) live in a session scratchpad
   that can be wiped; move them into `scripts/` (PR). The Claude Code variant is already lost.
6. **Grader timeouts vs fails.** `grade is None` is recorded as `failure` text, not `error`: check every consumer
   treats it as infrastructure, not as a failed design.

## What is on disk after a run

```
runs/<run_id>/run.json                         models, ladder, cost, counts
runs/<run_id>/tasks/<task_id>/status.json      live stage + timeline + ladder results
                             /generator_raw/   raw model output (initial + each repair)
                             /gates/attempt_N.json   Stage 1 checks + Stage 2 verdict
                             /bundle/          the task as verified
                             /rollouts/<step>_<i>.json   every solver attempt: trace, stop_reason, cost, grade,
                                                         progress curve, transcript, checkpoint (for resume)
                             /summary.json     final verdict
runs/<run_id>/export/<task_id>/                tasks that ended "valid"
runs/telemetry.db                              SQLite: tasks, rollouts, prompt_versions
runs/curation.json                             hidden / legit / notes / closed / external (section 11)
<scratchpad>/runs/<tag>/work, out/             outside-harness runs: TASK.md, events.jsonl, commands.jsonl,
                                               watchdog.log, FLAGS.jsonl, limits_state.json, grade.json
```
