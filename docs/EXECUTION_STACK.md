# Execution stack — a reading guide for code review

Read top to bottom. Each level is "who calls whom" for one task, in the order it actually happens when you run

```bash
.venv/bin/python -m orchestrator.main --mode training --env configs/local.env
```

Line numbers are for the code as of 2026-11-21; function names are stable if lines drift.
About 2,000 lines of Python in total. A sensible review order is the numbered sections below.

## 0. The one-screen picture

```
main()                                orchestrator/main.py
 ├─ Cfg.load()                        config.py           read env file + overrides
 ├─ SandboxPool.claim() → health()    sandbox_client.py   ask a worker pod which EE tools it has
 └─ for each task: process_task()     main.py
     ├─ Stage 0  LeverSelector.pick() + TaskGenerator.generate()    generator.py → llm.py
     ├─ verify()                                                    main.py
     │   ├─ Stage 1  stage1()         gates.py   compile / NOP / oracle, inside a pod
     │   ├─ Stage 2  stage2()         gates.py   static audit + LLM judge
     │   └─ on failure: TaskGenerator.repair(), loop (max MAX_REPAIR_RETRIES)
     ├─ Stage 3  solver ladder        main.py → solver_runner.probe() → rollout()
     │   └─ rollout(): solver pod (prompt + workspace only) → pull files → NEW pod → grade()
     ├─ Stage 4  telemetry row        telemetry.py   feeds the lever bandit
     └─ every N tasks: prompt_evolver.evolve()
```

Everything that touches a pod goes through `sandbox_client.py` (orchestrator side) and
`docker/sandboxd.py` (pod side). Nothing else talks to Kubernetes.

## 1. Entry point and run loop — `orchestrator/main.py`

| Line | Function | What to check |
|---|---|---|
| 255 | `main()` | Flag parsing, builds the `ctx` dict that is passed everywhere, the per-task loop, the `finally` that always cleans up pods and writes `run.json`. |
| 117 | `process_task()` | The whole life of one task. Three exits: rejected, generation-mode export (Gate 4), or the solver ladder. |
| 65 | `verify()` | The Stage 1 → Stage 2 → repair loop. Stage 1 and Stage 2 share one retry budget. |
| ~181 | ladder block inside `process_task()` | Cheapest model first; next step runs only if pass rate ≤ `BAND_HI`. The last step that ran decides the band. |
| 28 | `track()` | Writes `status.json` on every step; this is all the dashboard reads for live state. |
| 20 | `REWARD` | Outcome → lever reward table. |

Review questions: can a task be marked `valid` without passing Stage 1 and Stage 2? (No — line ~166 guards it.)
Can a solver infra error be counted as a solver failure? (No — `good` filters `error` rollouts.)

## 2. Configuration — `orchestrator/config.py` (90 lines)

One dataclass, `Cfg`. Precedence: `--set KEY=VALUE` > real environment variable > env file > default.
`Cfg.ladder` (line 73) parses `SOLVER_LADDER="screen=model@2,pilot=model@4,confirm=model@4"`.

## 3. Sandboxes — `orchestrator/sandbox_client.py` + `docker/sandboxd.py`

This is the security boundary; read it carefully.

| File:line | Function | What it does |
|---|---|---|
| sandbox_client.py:118 | `SandboxPool.claim()` | Waits for a warm pod, then `_try_claim()`. |
| sandbox_client.py:135 | `_try_claim()` | Relabels a pod `pool=warm → claimed` with a `resourceVersion` precondition, so two claimers cannot get the same pod. The Deployment then starts a replacement. |
| sandbox_client.py:152 | `release()` | Deletes the pod. Pods are never reused. |
| sandbox_client.py:75–85 | `push` / `pull` / `exec` | tar.gz up, tar.gz down, run a command. All via the API-server pod proxy — no volume mounts, no `kubectl exec`. |
| docker/sandboxd.py:67, 85 | `do_GET` / `do_POST` | The pod side: `/health`, `/upload`, `/download`, `/exec`. `safe()` (line 21) blocks path escapes. |

Pod hardening lives in YAML, not Python: `deploy/base/warm-pool.yaml` (non-root, read-only root filesystem,
no capabilities, no service-account token), `deploy/base/sandbox-template.yaml` (deny-egress NetworkPolicy),
`deploy/overlays/local/kustomization.yaml` (iptables egress guard, pinned image tag).

## 4. Stage 0, generation — `orchestrator/generator.py` (125 lines)

| Line | Function | What it does |
|---|---|---|
| 47 | `LeverSelector.pick()` | Thompson sampling over `configs/levers.json`, filtered by which tools the pod has. |
| 82 | `sample_theta()` | The random parameter vector θ the generator must derive numbers from. |
| 101 | `TaskGenerator.generate()` | Builds the user message: levers + difficulty text + domain notes + θ. System prompt is `prompts/generator_system.md` (or the newest evolved version). |
| 115 | `repair()` | Sends gate failures back; the model returns only changed files. |

The generator's reply is parsed by `orchestrator/bundle.py`: `parse_files()` (line 22) splits
`<<<FILE path>>> … <<<END>>>` blocks; `Bundle.validate()` (line 89) checks required files;
`Bundle.submission()` (line 74) builds "what a solver would hand in" from workspace + overlay.

## 5. Stage 1, deterministic gates — `orchestrator/gates.py:59` `stage1()`

Runs in one fresh pod. In order:

1. **compile** — `meta.sanity_cmd` on the starter and on the reference; solver error text fails it.
2. **NOP** — the untouched starter, an empty submission and every `trivial_baselines/*` must all FAIL the grader.
3. **oracle** — the reference must PASS, clear every numeric limit by `MIN_REF_MARGIN`, and grade identically twice.

`grade()` (line 43) is the single place a grader is executed; `parse_grade()` (line 29) reads the last JSON line.

## 6. Stage 2, fairness — `orchestrator/gates.py:173` `stage2()`

`static_audit()` (line 144) does the checks that need no LLM (prompt names the file, grader does not read the
reference, no network, no unseeded randomness, prompt does not leak the reference). Then the judge model gets the
whole bundle with `prompts/quality_judge_system.md` and must return `{"fair", "issues", "patch_suggestion"}`.
A static failure overrides a "fair" verdict.

Two kinds of bundle are judged differently, selected by `"fairness"` in `meta.json`:
- `hidden_review`: the judge prompt gets `prompts/quality_judge_hidden_review.md` appended, which replaces
  "every graded rule must be stated" by four tests per unspoken rule (announced, derivable, standard, wide
  margin). See `docs/HIDDEN_REVIEW.md`.
- `external_benchmark`: a task lifted unchanged from a published benchmark. The judge's findings are stored but
  do not block the run; fairness is decided per failed attempt by hand.

## 7. Stage 3, solver rollouts — `orchestrator/solver_runner.py` (125 lines)

| Line | Function | What it does |
|---|---|---|
| 112 | `probe()` | k rollouts in a small thread pool. |
| 38 | `rollout()` | The agent loop: claim pod → push workspace → up to `MAX_SOLVER_TURNS` LLM turns with three tools (`bash`, `write_file`, `submit`) → pull workspace → pod deleted → claim a SECOND pod → `grade()`. |
| 20 | `_tool()` | Executes one tool call in the pod. |
| 117 | `classify()` | Pass rate → `too_easy` / `easy` / `golden` / `zero`. |

When an attempt ends, and what counts as a failure versus an infrastructure error, is defined in
[FAILURE_DEFINITION.md](FAILURE_DEFINITION.md) (v1) and summarised in the comment block at the top of the file.

Isolation to verify by reading: the solver pod receives only `task_prompt.md` text and `bundle.workspace`
(line ~51); the grader and reference never enter it; grading uses a different pod (line ~91).

## 8. Graders' helper library — `docker/eelib.py`

Baked into the worker image; imported by every generated `oracle_grade.py`.

| Line | Function | Used for |
|---|---|---|
| 27, 41 | `ngspice()`, `meas()` | Run a netlist, read `.meas` results. |
| 59–170 | `parse_netlist`, `element_values`, `scaled_netlist`, `audit_netlist` | Continuation-aware netlist parsing so graders cannot be dodged with formatting. |
| 171 | `microstrip()` | openEMS simulation of a straight microstrip. Known issue: impedance is not smooth in width (mesh snapping). |
| 277, 330 | `kicad_board()`, `kicad_drc()` | Parse a board file; run KiCad's rule check. |
| 369 | `Grader` | `check` (numeric limit + margin), `count` (integer budget), `require` (boolean). `finish()` prints the result JSON. |
| 421 | `guard()` | Any grader exception becomes a graded failure, never a crash. |

Routing-geometry helpers (trace length per net, pair skew, spacing) are being added below `kicad_drc()`.

## 9. LLM client — `orchestrator/llm.py` (135 lines)

`chat()` (line 25): streaming request, 4 retries, budget cap (`MAX_RUN_COST_USD`). `_stream()` (line 59)
assembles content, tool calls, reasoning text, cost and token counts from the event stream.
`extract_json()` (line 108) pulls the judge's verdict out of free text.

## 10. Stage 4, memory — `orchestrator/telemetry.py`, `orchestrator/prompt_evolver.py`

`Telemetry.lever_stats()` (line 77) turns past task rows into per-lever `(n, reward_sum)` for the bandit.
`ArtifactStore` (line 109) writes run files via fsspec (local folder or bucket).
`prompt_evolver.evolve()` (line 49) rewrites only the EVOLVABLE section of the generator prompt and rejects a
candidate that changes the CORE section or grows too much.

## 11. Dashboard — `orchestrator/dashboard.py`, `orchestrator/dashboard.html`

Read-only over `runs/` except `POST /api/launch` and `/api/stop`, which start/stop a local process.
Binds to 127.0.0.1 and refuses cross-origin POSTs. Not part of the pipeline's correctness.

## 12. Hand-written task families — `tasks/`

Each family has a `build.py` that writes a bundle directory; `--recheck <bundle>` runs it through the gates.

| Path | What to read |
|---|---|
| `tasks/blackout/build.py`, `blackout_lib.py` | real board with routing removed; grader = semantic fingerprint + pour refill + KiCad DRC |
| `tasks/review/build.py` | hidden design review on a real motor driver board: prompt levels, review spec, control boards |
| `tasks/review/review_lib.py` | the review measurements: `min_cut()` (narrowest copper cross-section on a raster of the net), `ipc2221_rise()`, `isolation_rules()`; `--selftest` checks the reading on known shapes |
| `tasks/eda_lift/build.py`, `vet.py` | wraps an EDA Bench task and its own verifier into a bundle; `vet.py` lists objective defects of a submitted project |
| `scripts/sbx.py`, `scripts/regrade.py` | run a directory in a fresh pod; grade a run's saved submissions again with a bundle's grader |

## What is on disk after a run

```
runs/<run_id>/run.json                         models, ladder, cost, counts
runs/<run_id>/tasks/<task_id>/status.json      live stage + timeline + ladder results
                             /generator_raw/   raw model output (initial + each repair)
                             /gates/attempt_N.json   Stage 1 checks + Stage 2 verdict
                             /bundle/          the task as verified
                             /rollouts/<step>_<i>.json   every solver attempt, turn by turn
                             /summary.json     final verdict
runs/<run_id>/export/<task_id>/                tasks that ended "valid"
runs/telemetry.db                              SQLite: tasks, rollouts, prompt_versions
```
