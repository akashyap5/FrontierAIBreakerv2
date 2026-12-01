# Execution stack — a reading guide for code review

Read top to bottom. Sections 0–11 follow one task through the pipeline in the order it actually happens when you run

```bash
.venv/bin/python -m orchestrator.main --mode training --env configs/local.env
```

Sections 12–14 cover what sits around the pipeline: task builders, runs outside our harness (Codex, Claude Code,
Antigravity), and the review questions still open. Line numbers are for the code after the 2026-11-30 readability
refactor (rules in [CLAUDE.md](../CLAUDE.md)); function names are stable if lines drift. About 3,900 lines of Python
in `orchestrator/`, `docker/` and `scripts/`. Magic numbers and harness texts are named constants at the top of each
module, so most "why this value" questions are answered by the constant's comment.

## 0. The one-screen picture

```
main()                                orchestrator/main.py
 ├─ Cfg.load()                        config.py           configs/defaults.env < env file < environment < --set
 ├─ start_run(): claim a pod → health()   sandbox_client.py   which EE tools the worker image has
 └─ run_task_loop() / recheck_bundle() → process_task()      main.py
     ├─ Stage 0  LeverSelector.pick() + TaskGenerator.generate()     generator.py → llm.py
     │           (or --recheck BUNDLE: _load_preset_bundle(), verify an existing bundle)
     ├─ run_quality_gates()                                          main.py
     │   ├─ Stage 1  stage1()         gates.py   compile / NOP / oracle, inside a pod
     │   ├─ Stage 2  stage2()         gates.py   static audit + LLM judge
     │   └─ on failure: _repair_bundle() → TaskGenerator.repair(), loop (max MAX_REPAIR_RETRIES)
     ├─ Stage 3  _probe_with_solver_ladder()   main.py → solver_runner.probe() → rollout() → SolverAttempt
     │   └─ SolverAttempt.run(): solver pod (prompt + workspace only) → budget/stop rules → pull files
     │                           → solver pod deleted → NEW pod → grade() + progress curve
     ├─ Stage 4  telemetry row        telemetry.py   feeds the lever bandit
     └─ every N tasks: prompt_evolver.evolve()
```

One `RunContext` (main.py:62) replaces the old `ctx` dict: everything a run shares across tasks plus the state of
the task in progress (`task_status`, `levers`, `theta`). Exceptions shared across modules are in
`orchestrator/errors.py`.

Everything that touches a pod goes through `sandbox_client.py` (orchestrator side) and `docker/sandboxd.py`
(pod side). Nothing else talks to Kubernetes, except `scripts/outside_bridge.py` (section 13), which reuses the
same client (`SandboxPool.delete_pod()`).

## 1. Entry point and run loop — `orchestrator/main.py` (607 lines)

| Line | Function | What to check |
|---|---|---|
| 487 | `main()` | Parses flags (`parse_args`, 471), then `start_run` (517), `recheck_bundle` (552) or `run_task_loop` (567), and the `finally` → `finish_run` (594) that always cleans up pods and writes `run.json`. |
| 201 | `process_task()` | The whole life of one task, as named steps. Three exits: `_mark_rejected` (284), `_reverify_export` (289, generation mode), or `_probe_with_solver_ladder` (321). Always ends in `_finish_task` (303). |
| 131 | `run_quality_gates()` | Stage 1 → Stage 2 → `_repair_bundle` loop. Stage 1 and Stage 2 share one retry budget. |
| 321–400 | ladder | `_run_ladder_step` (348) runs one step and saves its attempts; `_record_ladder_step` (386) needs at least half the step's attempts error-free, then sets pass rate, band and whether to advance (pass rate ≤ `BAND_HI` or `LADDER_RUN_ALL=1`). The last step that ran decides. |
| 369 | `_load_resumable_attempts()` | `RESUME_FROM`: saved attempts of the same model are kept or continued. |
| 402–445 | `_decide_band()`, `_audit_zero_pass_task()` | `no_valid_grade` failure mode; a zero-pass task gets ceiling attempts and a fairness re-audit; `unfair_hard` → `rejected_unfair`. |
| 91 | `update_task_status()` | Writes `status.json` on every step; the dashboard reads only this for live state. |
| 41 | `LEVER_REWARD_BY_BAND` | Outcome → lever reward table (bandit). |

Review questions: can a task be marked `valid` without passing Stage 1 and Stage 2? (`_passed_quality_gates`, 280,
guards it.) Can an infrastructure error count as a solver failure? (No: `usable_rollouts` excludes `error` attempts.)
Known quirk kept on purpose: if a later ladder step has too many errors, the band comes from the last good step but
`k` and the failure modes from the errored step's usable attempts.

## 2. Configuration — `orchestrator/config.py` (100 lines) + `configs/defaults.env`

Every setting, its default and a comment saying what it does is in `configs/defaults.env`; a setting's type is read
from how its default is written (whole number → int, with a dot → float, else text). Precedence (lowest first):
defaults.env < run env file (`configs/local.env`) < real environment variable < `--set KEY=VALUE`
(`_highest_priority_value`, config.py:93). `Cfg.ladder` (75) parses `SOLVER_LADDER="name=model@k,..."` with
`parse_ladder_step` (48); the name is only a label.

The settings that decide whether an attempt passes or fails:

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

## 3. Sandboxes — `orchestrator/sandbox_client.py` (266 lines) + `docker/sandboxd.py` (172 lines)

This is the security boundary; read it carefully.

| File:line | Function | What it does |
|---|---|---|
| sandbox_client.py:187 | `SandboxPool.claim()` | Takes a concurrency slot, then `_wait_for_warm_pod()` (222) polls `_try_claim()`. |
| sandbox_client.py:233 | `_try_claim()` | Relabels a Ready pod `pool=warm → claimed` with a `resourceVersion` precondition (`_claim_patch`, 246), so two claimers cannot get the same pod (409 = lost the race). The Deployment starts a replacement. |
| sandbox_client.py:196 | `release()` | `delete_pod()` (203) and frees the slot. Pods are never reused. |
| sandbox_client.py:211 | `cleanup()` | Deletes this run's claimed pods. A killed orchestrator does NOT run it: orphaned pods keep running. |
| sandbox_client.py:118 | `Sandbox._request()` | All traffic via the API-server pod proxy. `_retry_wait_s` (138): a 503 "connection refused" (pod restarting under load) is retried for up to `POD_RESTART_WAIT_S` (90 s); other proxy 5xx and connection errors get `SHORT_RETRY_ATTEMPTS` (3) quick retries. |
| sandbox_client.py:87–103 | `health` / `push` / `pull` / `exec` | tar.gz up, tar.gz down (`read_tar` caps a file at 16 MB), run a command. |
| sandboxd.py:134, 147 | `do_GET` / `do_POST` | Pod side: `/health`, `/upload`, `/download`, `/exec` (`run_exec_request`, 80; hard cap `MAX_EXEC_TIMEOUT_S` = 900 s). `resolve_sandbox_path()` (37) blocks path escapes. |

Pod hardening lives in YAML: `deploy/base/warm-pool.yaml` (non-root, read-only root filesystem, no capabilities, no
service-account token), `deploy/base/sandbox-template.yaml` (deny-egress NetworkPolicy),
`deploy/overlays/local/kustomization.yaml` (iptables egress guard, pinned image tag; `scripts/pin_image.py`).
Note: the refactored `docker/` files are behaviour-identical (compared on ~15,000 cases) but the running worker image
was built from the pre-refactor copies until the next `make image`.

Local limits that look like model failures (found 2026-11-27): pods are 2 CPU / 2 GB (the SAR ADC verifier is
OOM-killed, so GEN-B3 is blocked); the pod exec server kills any command at ~900 s whatever `GRADE_TIMEOUT_S` says;
an OOM or restart shows up as HTTP 503 "EOF" / "connection refused".

## 4. Stage 0, generation — `orchestrator/generator.py` (171 lines)

| Line | Function | What it does |
|---|---|---|
| 85 | `LeverSelector.pick()` | Thompson sampling (`_score`, 100) over enabled levers in `configs/levers.json`, filtered by `DOMAINS`/`TOOLS` (`_in_scope`, 65) and the pod's tools. |
| 116 | `sample_theta()` | The random parameter vector θ the generator must derive numbers from. |
| 130 | `TaskGenerator.generate()` | User message (`_generation_request`, 149) = levers + difficulty + domain notes + θ. System prompt `prompts/generator_system.md` or the newest evolved version (`active_prompt()`, 43). |
| 135 | `repair()` | Sends gate failures back; the model returns only changed files. |

`configs/levers.json` also holds disabled levers with `evidence` from hand-built tasks (the analog difficulty
dial); they are documentation, never sampled. The reply is parsed by `orchestrator/bundle.py`: `parse_files()`
(30) splits `<<<FILE path>>> … <<<END>>>` blocks; `Bundle.validate()` (103) checks required files;
`Bundle.submission()` (88) builds "what a solver would hand in" from workspace + overlay.

## 5. Stage 1, deterministic gates — `orchestrator/gates.py:108` `stage1()`

Runs in one fresh pod. In order:

1. **compile** — `check_starter_and_reference_run` (124): `meta.sanity_cmd` on the starter and on the reference.
2. **NOP** — `check_do_nothing_submissions_fail` (149): the untouched starter, an empty submission and every
   `trivial_baselines/*` must all FAIL.
3. **oracle** — `check_reference_passes` (166): the reference must PASS, clear every numeric limit by
   `MIN_REF_MARGIN` (3 %), and grade identically twice.

`grade()` (79) is the single place a grader is executed; `parse_grade()` (64) reads the last JSON line.
A grade of `None` ("oracle produced no result") is a grader timeout or killed pod, not a failed design.

## 6. Stage 2, fairness — `orchestrator/gates.py:255` `stage2()`

`static_audit()` (212): checks that need no LLM (prompt names the deliverable, grader does not read the
reference, no network, no unseeded randomness, prompt does not leak the reference). Then the judge model gets the
whole bundle with `prompts/quality_judge_system.md` and returns `{"fair", "issues", "patch_suggestion"}`
(`_ask_judge`, 281, two tries). A static failure overrides a "fair" verdict (`_finalize_verdict`, 292).

`"fairness"` in `meta.json` switches the judge: `hidden_review` appends `prompts/quality_judge_hidden_review.md`
(see `docs/HIDDEN_REVIEW.md`); `external_benchmark` (a lifted published task) stores the findings without
blocking, and each failed attempt is judged by hand.

## 7. Stage 3, solver attempts — `orchestrator/solver_runner.py` (672 lines)

Read the module docstring first: the isolation contract and failure definition v1
([FAILURE_DEFINITION.md](FAILURE_DEFINITION.md)). Every message the harness sends the solver is a named constant
(lines 62–88); they are part of `SOLVER_PROMPT_VERSION` (32) and change only with a version bump.

| Line | Function | What it does |
|---|---|---|
| 101 | `budget_text()` | The budget paragraph appended to the solver system prompt. `SOLVER_PROMPT_VERSION` is stored with every attempt; pass rates from different versions are not pooled. |
| 117 | `history_view()` | Shortens command output older than `SOLVER_HISTORY_FULL_TURNS`, in batches so the prompt cache survives. |
| 151 | `run_tool()` | One tool call in the pod: `bash`, `write_file` (`submit` is handled by the attempt). |
| 195 | `collect_files()` | Copies the deliverable files out of the workspace (final result and snapshots). |
| 211 | `grade_progress()` | Grades up to 12 deliverable snapshots for the progress curve; total capped by `PROGRESS_BUDGET_S` (600 s, 207). |
| 270 | `rollout()` | Returns a finished saved attempt unchanged, else runs a `SolverAttempt` (295). |
| 655 | `probe()` | k attempts in a thread pool (`MAX_CONCURRENCY // 2`). |
| 664 | `classify()` | Pass rate → `too_easy` / `golden` / `easy` / `zero`. |

`SolverAttempt`, in the order things happen:
- **Resume** (`_restore_counters` 337, `_replay_logged_tool_calls` 363, `_restore_hand_in_state` 374): an attempt cut
  off by a kill or outage continues from its checkpoint (`RESUME_FROM`).
- **Solver pod** (`run`, 320): receives only `task_prompt.md` + `workspace/`.
- **One turn** (`_play_turn`, 385). Stop rules are checked first (`_budget_allows_another_turn` 409,
  `_exhausted_budget` 423): `turn_limit`, `token_budget`, `cost_limit`, then `attempt_timeout`. In the turn:
  `reply_timeout` (second slow reply, 451), empty reply (479: costs the turn, effort lowered one step),
  `no_tool_calls` (third text-only reply in a row, 502), `submitted` (in `_run_tool_call`).
- **Hand-in turns** (`_start_hand_in`, 434): after `turn_limit` or `token_budget` (not `cost_limit`), or after the
  third text-only reply, the solver gets `SOLVER_WRAPUP_TURNS` replies to write down its result; the stop reason is
  already fixed.
- **Spend** (`_account_for_reply`, 462): `cost_usd` adds each reply's `_cost` from `llm.py`.
- **Reminders** (`_reminders`, 548): repeated identical call, 5 turns left, 80 % of output tokens.
- **Snapshots** (571): when the deliverable's md5 changes, keep a copy for the progress curve.
- **Grading** (`_grade_final_files` 598, `_record_outcome` 622, `_finalized_record` 637): pull the deliverable; solver
  pod deleted; a fresh pod runs the grader; `failure` lists failed checks; `label` = `pass` / `candidate_failed` /
  `no_candidate` / `infra_error`.

Every stop reason is graded as the workspace stands: a passing state is a pass, a budget stop is a solver failure,
only faults outside the model's control set `error` (excluded from the pass rate).

## 8. Graders' helper library — `docker/eelib.py` (592 lines)

Baked into the worker image; imported by generated `oracle_grade.py` files. Its public names and return shapes are an
interface (CLAUDE.md rule 13).

| Line | Function | Used for |
|---|---|---|
| 75, 90, 104 | `run()`, `ngspice()`, `meas()` | Run a command or netlist, read `.meas` results. |
| 127–213 | `parse_netlist`, `subckt_ports`, `element_values`, `scaled_netlist`, `audit_netlist` | Continuation-aware netlist parsing, so formatting cannot dodge a grader. |
| 280–480 | `sexpr`, `kicad_board()`, `kicad_drc()`, `kicad_pads()` | Parse a KiCad board, run its rule check, list pads. |
| 537 | `Grader` | `check` (numeric limit), `count` (integer budget), `require` (boolean); `finish()` prints the result JSON. |
| 580 | `guard()` | Any grader exception becomes a graded failure, never a crash. |

Lifted Analog Design Bench tasks do not use `eelib`: their bundle's `oracle_grade.py` calls the benchmark's own
verifier (section 12).

## 9. LLM client — `orchestrator/llm.py` (267 lines)

`LLM.chat()` (49): `_refuse_if_over_budget` (`BudgetExceeded` at `MAX_RUN_COST_USD`), `build_request_body` (187),
`_call_with_retries` (80: `MAX_CALL_ATTEMPTS` = 4, transient errors back off 1/2/4 s), and
`_stream_waiting_out_outages` (102: waits out our own network outages for `NET_OUTAGE_WAIT_S`). `_stream()` (114)
feeds each server-sent event to a `StreamedReply` (133), which assembles content, tool calls, reasoning, and per-reply
cost and token counts; cost comes from OpenRouter's `usage.cost` (`add_event`, 145), 0 if the provider omits it.
The client's counters are `run_spend_usd`, `successful_call_count` and `spend_usd_by_purpose` (by call tag).
`with_cache_breakpoints()` (218) adds Anthropic prompt-cache markers. `extract_json()` (233) pulls the judge's
verdict out of free text.

## 10. Stage 4, memory — `orchestrator/telemetry.py`, `orchestrator/prompt_evolver.py`

`Telemetry.lever_stats()` (telemetry.py:119) turns past task rows into per-lever `(n, reward_sum)` for the bandit.
`ArtifactStore` (150) writes run files via fsspec (`write` 192, `write_bundle` 202); `prune_resume_data()` (158)
keeps transcripts for the newest `KEEP_RESUME_RUNS` runs. `prompt_evolver.evolve()` (65) rewrites only the EVOLVABLE
section of the generator prompt; `_candidate_problems` (101) and the CORE comparison reject candidates that touch
the CORE section or grow too much.

## 11. Dashboard — `orchestrator/dashboard.py` (563 lines), `orchestrator/dashboard.html` (753 lines)

Read-only over `runs/` except `POST /api/launch` and `/api/stop`. Binds to 127.0.0.1, refuses cross-origin POSTs.
Not part of the pipeline's correctness, but it decides what the results look like:

- `interrupted()` (line 234): hides runs that ended without any graded attempt. Cut-off attempts in non-live runs
  are shown as void.
- `task_status()` (162): a run listed as `closed` in curation reads "done".
- `runs/curation.json`, read by `state()` (269; `task_detail()` 285): `hidden` (runs not shown), `legit` (failure checked as fair),
  `notes` (a note starting `VOID` or `NOT RUN` voids that attempt), `closed`, and `external` (attempts run outside
  our harness, per task title: `model`, `harness`, `passed`, `note`).
- Launching: `launch()` (410) validates the form and starts `orchestrator.main` as a `LaunchedRun` (70); `stop()`
  (474).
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
| bridge | `scripts/outside_bridge.py` (a `Bridge` class; deletes a named pod with `SandboxPool.delete_pod`) | — |
| Codex runner | `scripts/outside_run_codex.sh` | `run_codex_local.sh` (per-run watchdog patched to its own PID; limiter matches its own session) |
| Claude Code runner | `scripts/outside_run_claude.sh`; `scripts/run_claude_local.sh` (the Fable 5.2 runner with hand-in phase). Both need `OUTSIDE_HELPERS_DIR` pointing at the watchdog/limiter copies and fail early with a message otherwise | — |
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
   with `stop_reason=cost_limit`. The check (`_exhausted_budget`, solver_runner.py:423) reads `cost_usd`, which sums `_cost`, which
   is 0 when OpenRouter's stream omits `usage.cost` (`StreamedReply.add_event`, llm.py:145). Unverified; needs a test with a fake stream.
2. **Hand-in turns vs the cost cap.** No hand-in replies after `cost_limit` (by design); the agy runner gives them
   only after the reply or token limit. Confirm this matches the failure definition text.
3. **Progress-curve cap.** `_pick_snapshots` (solver_runner.py:230) picks `PROGRESS_BUDGET_S // final_seconds` snapshots: on a grader slower than
   600 s it grades only the final one. Intended, but check the label logic with one snapshot.
4. **Orphaned pods.** `cleanup()` does not run when the orchestrator is killed; pods are deleted by run label by hand.
5. **Outside-harness scripts are not all in git.** `run_claude_local.sh` is now in `scripts/`; the helpers it and the
   other runners call (`watchdog_eda.py`, `limiter.py`, `run_codex_local.sh`, `run_agy_bundle.sh`, `agy_watch.py`,
   the launch gate and monitor) still live in a session scratchpad that can be wiped; move them into `scripts/` (PR).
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
