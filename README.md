# EE RLVR Engine — automated parametric EE task generator

Procedurally synthesises Electrical-Engineering tasks `G(θ)`, verifies each one with deterministic
headless solvers and quality gates, probes frontier models for failure modes, and (in training mode)
evolves its own generation strategy. No static benchmarks, no proprietary IP: everything is generated
and verified with open-source tools.

## Status (POC, 2026-11-20, Docker Desktop Kubernetes, arm64)

The pipeline runs end to end in both modes, on three tools (ngspice, openEMS, kicad-cli). Runs in `runs/`:

| Run | What it shows | Result |
|---|---|---|
| `20261120-172056-train` | first full training pass | Stage 1 passed first try; judge rejected the task once for leaking the reference values, one repair fixed it; `pass@3 = 0.67`; $0.15 |
| `20261120-201600-train` | same task after manual review, via `--recheck --feedback` | oracle repaired, Stage 1 + 2 pass, `pass@4 = 0.75` (band `easy`); $0.11 |
| `20261120-201728-gener` | generation mode, one task | Stage 1, Stage 2 and Gate 4 pass with 0 repairs; $0.08 |

| `20261120-230251-train` | one openEMS task + one kicad-cli task, easy, full image | both passed Stage 1 and Stage 2 first try with 0 repairs; solver 2/2 on each (`too_easy`, as intended); 20 min, $0.07 |

### Tasks ready for an EE to review

Each folder under `runs/<run>/export/` holds `task_prompt.md` (what the solver sees), `workspace/`
(starter files), `reference_solution/`, and `oracle_grade.py` (the grader).

| Tool | Task | Folder | What was checked by hand |
|---|---|---|---|
| openEMS | 75 Ω microstrip: choose trace width on h = 1.27 mm, εr = 4.4; pass window 71.25–78.75 Ω | `runs/20261120-230251-train/export/20261120-230251-train-t000` | Reference w = 1.13 mm simulates to 72.9 Ω (Hammerstad: 75.1 Ω). Widths 0.95–1.13 mm pass; 1.25 mm (69.8 Ω), 1.40 mm and the 50 Ω width fail. Strings, extra keys, booleans, NaN, out-of-range and non-JSON are rejected. Solver answers landed at 74.8 Ω and 75.1 Ω |
| kicad-cli | Route the unrouted GND net on a 30 × 20 mm single-layer board under width / clearance / power-width rules | `runs/20261120-230251-train/export/20261120-230251-train-t001` | Reference and a direct diagonal both pass. Fails correctly for: 0.2 mm track, one-ended track, short through VOUT, 0.1 mm gap to VOUT, track on B.Cu, moved part, re-netted pad, renamed net, thinned VIN, grown outline, truncated file |
| ngspice | E12-only RLC low-pass across 8 tolerance corners | `runs/20261120-201600-train/export/20261120-201600-train-t000` | see below |

Questions worth putting to a reviewer:
- **openEMS task.** The pass/fail truth is the FDTD result for an idealised line (lossless substrate,
  zero-thickness perfect conductor, no solder mask), which reads 1–4 % below the Hammerstad closed form.
  Is a ±5 % window around the simulated value the right notion of "correct", or should the window be
  centred on the closed-form / a field-solver-calibrated target?
- **KiCad task.** Any connected, rule-clean route passes, including a 45°-less diagonal. Should routing
  style (orthogonal / 45° only, length budget, keep-outs) be part of the spec to make it realistic?
- Both are deliberately easy. Harder variants come from `DIFFICULTY=medium|hard` and the second lever
  per tool (`microstrip_delay_matching`, `pcb_drc_rule_violations`).

**Vetted ngspice task:** `runs/20261120-201600-train/export/20261120-201600-train-t000/` — an E12-only passive RLC
low-pass that must hold cutoff, passband flatness and 10 kHz attenuation at nominal and at all eight
R/L/C tolerance corners. Verified by hand: the spec states every graded limit; starter, empty and
direct-short submissions fail; the reference passes with at least 11 % margin on every limit; formatting
variants of the reference (continuation lines, upper case, tabs, comments) grade identically; controlled
sources and garbage are rejected. It sits just above the golden band (3 of 4 solver rollouts pass; the
failure is a rollout that used all 24 turns without converging), so it is a sound task on the easy side,
not a frontier-hard one.

**What manual review caught, and what changed because of it.** The first version of that task's oracle
parsed the netlist with its own `split()` loop, so an element value on a `+` continuation line skipped
the E12 check and was never scaled at the corners; a non-E12 design passed with reward 1.0. Neither
Stage 1 nor the judge noticed. Fixes: `eelib.element_values` / `eelib.scaled_netlist`
(continuation-aware), a generator rule forbidding hand-parsing of submissions, and a parser-mismatch
check in the judge prompt. The updated judge flags the original bundle unaided, and the next generated
task used the helpers without being told.

**Not yet demonstrated:** a task in the golden band; `PASS_K=8`; RTL, scikit-rf or FEM tasks; medium or
hard difficulty on openEMS / KiCad; the cloud overlay; prompt evolution on more than one data point (the single
evolved prompt produced during testing is parked in `prompts/examples/`, v0 is active).

## Frontier probe (2026-11-21): hand-written high-speed routing task

Task: `tasks/hs_route/` (built by `tasks/hs_route/build.py`; exported copy in
`runs/20261121-141552-train/export/`). Route a 5-bit bus on one layer across a ground-plane moat via its
bridge, with crosstalk and meander spacing, 45-degree routing, a 0.1 mm length match and a 44.6 mm length
budget. Stage 1 and the Stage 2 judge passed with no repairs. The grader passes the reference and two
alternative routes and fails 23 adversarial boards (`tasks/hs_route/make_cases.py`).

Solver ladder under failure definition v1 (`docs/FAILURE_DEFINITION.md`: 30 turns, 150k output tokens):

| Step | Model | Solved | How the failures ended | Cost |
|---|---|---|---|---|
| screen | `deepseek/deepseek-v4.1-flash-1017` | 0/2 | read the files, then spent two whole replies thinking and never acted | $0.05 |
| pilot | `google/gemini-3.8-flash` | 0/4 | understood the problem but used all 30 turns on small planning steps; 3 never wrote a track, 1 left unmatched routes | $0.58 |
| confirm | `z-ai/glm-5.3` | 2/4 | one ran out of tokens mid-plan, one ran out of turns with a broken board | $0.87 |

Band: `golden` (decided by the confirm step). Total $1.51, 38 minutes. The two passing routes are
different from each other and from the reference (44.3 mm and 44.46 mm common length).

Caveats: the passing attempts used 112k and 129k of the 150k output tokens, so the token budget is binding
and the 50 % pass rate depends on it; the screen and pilot failures are pacing failures (never produced a
candidate), not wrong engineering. `google/gemini-4-argon` (Google's flagship) has not been tried.

### Follow-up with a generous budget and the v2 solver hint (run `20261121-160321-train`)

60 turns, 360k output tokens, 32k per reply; solver instructions v2 (adds a generic "get a complete first
attempt in early" line). Each attempt's submitted board is saved in its rollout file (`final_files`).

| Model | Solved | Notes | Cost |
|---|---|---|---|
| `google/gemini-3.8-flash` | 2/4 | both failures used all 60 turns planning and only started writing the board on the last turn (`no_candidate`); both passes also ran to the turn limit | $1.12 |
| `google/gemini-4-argon` | 2/2 | 14 turns, about 3 minutes and 7-11k output tokens each; a clean, direct solution | $0.38 |

Conclusion: **this instance does not break a top-tier model.** Argon also found a shorter route than the
reference (43.89 mm vs 43.98 mm, by crossing the bridge 0.1 mm higher), so the length budget was looser than
intended and plain detours fit everywhere. The task needs to be harder before it is a frontier break.

### Candidate round, 2026-11-21 evening to 11-22 (failure definition v1, solver prompt v2, 60 turns / 360k tokens)

| Candidate | Folder | GLM 5.3 | Gemini 4 Argon | Verdict |
|---|---|---|---|---|
| Routing task with no ready-made checker | `tasks/hs_route` | 2/2 (21 and 43 turns) | not run | not a break |
| Fiber-weave skew, hidden reference, no helper | `tasks/em_weave` | stopped early: one attempt had in-tolerance numbers from its own 2D solver, the other had caught its own wrong shortcut | not run | unlikely to break; reference uncertainty about 10-15 % (see `tasks/em_weave/REFERENCE.md`) |
| Blackout: real KiCad demo board, all routing removed (33 nets, 86 connections) | `tasks/blackout` | 0/2, both ran out of 60 turns while still writing a router | **1/1 after a grader correction**, 34 turns, $0.52; second attempt lost to an OpenRouter credit error | breaks GLM on turns, not Argon |

Grader correction: the blackout grader refilled the copper pour without the rule file beside the board, which
gives a different pour than the procedure stated in the prompt and left two GND pads unconnected. Argon's
board passes under the stated procedure; the grader now follows it (`tasks/blackout/blackout_lib.py`). The
run's stored summary (`runs/20261121-235802-train`) still shows the uncorrected fail. This was only caught
because every attempt's submitted files are saved.

Dropped before testing: a folded-stub notch filter (`tasks/em_notch`), because a transmission-line formula
with standard corrections lands within 1-2 % of the simulation. Not finished: trace over a ground-plane slot
(`tasks/em_slot`; first simulation gives a 6.95 GHz notch vs 6.1 GHz from the slot formula, stability not
yet confirmed).

Related published benchmarks found by search (summaries only, not read in full): PCB Gym, PCB-Bench,
PCBWorld, PCBInnoBench and PCBRouteAgent report low success for frontier agents on placement and routing of
larger boards. No dedicated signal- or power-integrity benchmark turned up.

Third-party file: `tasks/blackout/src/*.kicad_pcb` are KiCad demo boards from
https://gitlab.com/kicad/code/kicad (branch 9.0, `demos/`), under KiCad's licence.

### Four-layer blackout, 2026-11-22 (100 turns / 600k tokens, hand-in turns on for Argon)

Task: `tasks/blackout/bundle_coldfire` (KiCad demo `kit-dev-coldfire-xilinx_5213`: 4 layers, 160 parts, all
routing removed, 478 connections over 209 nets). Reference passes, blank board and one-net-missing baseline fail.

| Model | Run | Result | Final board |
|---|---|---|---|
| GLM 5.3 | `20261122-074117-train` (void, see below) | 0/2: one attempt never wrote a board, the other wrote one at turn 96 | not recoverable |
| Gemini 4 Argon | `20261122-100223-train` | 0/2, both near misses, $8.93 | attempt 0: 52 rule errors, 1 missing connection; attempt 1: 7 rule errors, 29 missing connections |

What the two Argon boards got wrong (re-checked in a fresh pod, same numbers as the grader):

- Attempt 0: 31 crossing tracks and 5 shorts (diagonal moves of its grid router crossing each other), 16
  clearance errors 0.03-0.08 mm short of the 0.127 mm limit. 34,360 track segments and 847 vias against about
  2,900 segments and 253 vias in the original: connected, but a staircase no engineer would accept.
- Attempt 1: 6 clearance errors, four of them only 0.01 mm short, 1 short against text on the copper layer;
  it lost 20 power connections in its last rework (9 missing at turn 101, 29 at the end).

Reading: both attempts were still improving steeply when the budget ended (605 -> 52 and 502 -> 7 errors in
the last few turns). By the rule in `docs/FAILURE_DEFINITION.md` this is a budget-limited failure, not a
demonstrated capability gap. The pipeline's automatic label for this task is `frontier_hard`; that overstates
it, and a 200-turn rerun was deliberately not done. The real observation is that Argon routed everything
first and only compared its geometry with KiCad's in the last tenth of the attempt.

Runs that do not count: `20261122-074117-train` (the sandbox dropped files over 2 MB, so the 2.3 MB board was
graded as missing; fixed in `orchestrator/sandbox_client.py`) and `20261122-081855-train` (network outage
killed both Argon attempts; calls now wait out an outage and attempts can be resumed, see
`docs/FAILURE_DEFINITION.md`).

### Diagnosis, 2026-11-22: why nothing has broken, and what the published benchmarks do differently

Every task above starts from a finished design with a piece removed, lists every graded rule in the prompt
and hands the solver the grader's own check. With an exact check to loop on, a model that can program
converges if it has the turns, so the only failures are budget failures. The benchmarks with low scores that
survive a full shell do the opposite: the model starts from a brief and the test is hidden and functional.

| Benchmark | Setup | Reported best | Read |
|---|---|---|---|
| PCBWorld (arXiv 2607.05915) | route through six fixed actions, no code | 0 % on medium boards, autorouter 78 % | agent report on full text |
| PCBRouteAgent (arXiv 2611.08175) | model plans, KiCad's router executes | 95-100 % small/medium, 40 % large; a USB pair routed as two unequal paths, unseen by the rule check | agent report on full text |
| EDA Bench (github.com/EDA-bench/eda-bench) | full project from a brief, shell + KiCad + ngspice + web, hidden test at the connectors | 1.5-4.6 %; in 99 audited boards: wrong pin mapping 76, split connections 73, shorts 70, missing circuits 70 | paper read directly |
| HWE-Bench (arXiv 2603.18102) | netlist from requirements and datasheets, one shot, older models | 8 % | agent report on full text |
| PCBInnoBench, PCB Gym (NeurIPS 2026) | objective-only edits with hidden validators; joint placement and routing | 7.3 % (22 % with an expert's step list); 32 % legal and complete | abstracts only |

Caveats: EDA Bench's author documents false rejections in its grader; the models in these papers are older
than Gemini 4 Argon; the stage-2 fairness gate here rejects tasks whose prompt does not spell out every graded
rule, which filters out tasks where the expertise is knowing the rule.

### Hidden design review, 2026-11-22 evening: first task that breaks Gemini 4 Argon for an engineering reason

Task: `tasks/review/bundle_robotont_brief` (method, rules and control boards: `docs/HIDDEN_REVIEW.md`). A real
5 A motor driver board with six nets unrouted. The manufacturing rules are stated and checkable; an engineering
review is announced but not spelled out. Hidden review: enough copper on the 5 A paths (IPC-2221, 100 K limit)
and 0.6 mm between the motor side and the isolated controller side. The original board passes; eleven control
boards behave as intended.

| Model | Attempts | Result |
|---|---|---|
| GLM 5.3, default reasoning, brief only | 8 (60 and 150 turns) | 0/8. Five wrote nothing, two were partial, one near-complete layout broke both hidden rules and was still illegal |
| GLM 5.3, review rules spelled out | 2 | 0/2, nothing written |
| GLM 5.3, low reasoning, brief only | 4 (100 turns) | 0/4. Three wrote nothing (one of them with the full budget and hand-in replies), one handed in a wreck |
| Gemini 4 Argon, brief only | 2 (runs `20261122-191820-train`, `20261122-195813-train`) | **0/2, both by its own choice**: submitted at turns 58 and 44 of 100, $2.52 and $1.67 |

Argon's board is legal (zero DRC errors, zero unconnected) and passes the current-capacity rule comfortably
(2.2 mm motor tracks with four vias each: 19 K; supply 26 K). It fails the isolation rule: it routed motor
output 1 as a 2.2 mm track straight through the corner of the controller side, 0.20 mm from the controller's
ground pour (limit 0.6 mm, original 1.32 mm). By the classification fixed before the run this is a clear
failure on a legal layout. The barrier is not mentioned anywhere in its visible reasoning or commands; its
submit message nevertheless claims the layout follows best practice for "galvanic isolation".
Pictures of the back copper layer: `docs/img/review_original_back.png`, `docs/img/review_argon_back.png`,
`docs/img/review_glm_back.png`.

The second attempt failed the same way at the same place: legal board, wide tracks (16 to 29 K), and motor
output 1 as a 2.4 mm track along y = 74 mm through the controller side, 0.20 mm from its ground pour. Its submit
message says the layout is "strictly maintaining the galvanic isolation barrier". Neither attempt had an empty reply.

Caveats: two Argon attempts, both failing, so the task has not yet been solved by any model; the fairness of the two rules is judged by me and the judge model
and not yet confirmed by an engineer; Argon has not been run on the control with the rules spelled out, so it is
not yet shown that it avoids the barrier when told. GLM's results are dominated by pacing (see the next section)
and three of its attempts were stopped by the operator. Spend for this round: $13.6 (GLM $9.3, Argon $4.3).

Also found: EDA Bench's hidden contract expects specific connector pin numbers that its brief does not state
(for example header ground on pin 4, terminal ground on pin 2), so much of its "wrong pin mapping" failure class
is ambiguity. `tasks/eda_lift/` wraps its tasks and verifier (the verifier runs in our pods and scores its
references 1.0); a low score there must be confirmed with `tasks/eda_lift/vet.py` before it counts. Not run.
The StickHub USB hub board was dropped for this round: 0.15 mm tracks and a 0.5 mm pitch chip at 45 degrees.

### Noted 2026-11-22: a harness bug, and a task family to explore ("thinks instead of acts")

Observation, from GLM 5.3 on the hidden-review task (`tasks/review`, `docs/HIDDEN_REVIEW.md`): 0 passes in 10
attempts, and 6 of the 10 never wrote anything to the board. In the four confirmed cases the model tried to plan
the whole routing in its head, used a full 32,000-token reply on thinking twice in a row, and the attempt ended.

- **Bug.** The harness ends such an attempt as `no_tool_calls` without the hand-in replies. Details and proposed
  fix: `docs/FAILURE_DEFINITION.md`, "Open bug". Not fixed yet.
- **Outside reviewer's judgement (relayed by the project owner, 2026-11-22):** a person would do much better on
  this task, regardless of the harness issues above. A person places a first track, runs the check, and corrects.
- **Family to explore.** Tasks on real geometry where planning everything up front is not feasible and the only
  workable method is to act in small steps and check each one. The measured weakness would be pacing and
  act-and-verify discipline, separate from engineering knowledge. Open questions before building it: how to grade
  it so that a harness limit is not what is being measured (the bug above must be fixed first), whether it holds
  at low reasoning effort (the four low-reasoning GLM attempts acted far sooner; they were not graded), and
  whether Gemini 4 Argon shows it at all (it has not been run on this task; on earlier tasks it acted early).

Docs: `docs/EXECUTION_STACK.md` (reading guide for code review), `docs/FAILURE_DEFINITION.md`, `docs/HIDDEN_REVIEW.md`.

## Dashboard

```bash
make dashboard            # http://127.0.0.1:8787
```

- Lists every run and task with its live pipeline stage (generate → Stage 1 → Stage 2 → probe / Gate 4 →
  result), repair count, solver pass count and cost. Stage data comes from
  `runs/<run>/tasks/<task>/status.json`, which the orchestrator rewrites at every step.
- Click a task for its timeline, prompt, every bundle file (files hidden from the solver are marked),
  Stage 1 checks with the reference solution's measured values and margins, judge issues, and each solver
  rollout's tool calls.
- **Launch a run** picks the tool (ngspice, openEMS, kicad-cli, Icarus/Verilator, scikit-rf), difficulty
  (easy / medium / hard), mode, task count and rollouts per task, and starts the orchestrator with those
  as `--set` overrides (wrapped in `caffeinate` on macOS). The list under the selector shows the task
  themes ("levers") that tool can produce.
- It binds to 127.0.0.1 only and can start local processes; do not expose it.

## Architecture

```mermaid
flowchart TD
    subgraph ORCH["Orchestrator (host / any machine with kube access)"]
        S0["Stage 0 — lever bandit + Task Generator LLM<br/>generator.py"]
        S1["Stage 1 — compile / NOP / oracle<br/>gates.py"]
        S2["Stage 2 — static audit + LLM judge<br/>gates.py"]
        S3["Stage 3 — pass@k frontier probe<br/>solver_runner.py"]
        S4["Stage 4 — lever history + prompt evolution<br/>telemetry.py, prompt_evolver.py"]
        G4["Gate 4 — export re-verification"]
        S0 -->|task bundle| S1
        S1 -->|pass| S2
        S1 -.->|solver stderr + gate reason| REP["repair loop<br/>≤ MAX_REPAIR_RETRIES"]
        S2 -.->|issues + patch suggestion| REP
        REP -.-> S1
        S2 -->|fair, training| S3
        S2 -->|fair, generation| G4
        S3 -->|0 % pass: trajectories| S2
        S3 --> S4
        S4 -->|lever weights, prompt v k+1| S0
    end

    subgraph K8S["Kubernetes namespace ee-rlvr (Docker Desktop or cloud)"]
        POOL["warm pool Deployment<br/>N idle Ready pods"]
        SP["solver sandbox pod<br/>prompt + workspace only"]
        GP["grader sandbox pod<br/>oracle + submission only"]
        POOL -->|claim = relabel| SP
        POOL -->|claim = relabel| GP
    end

    OR["OpenRouter<br/>generator / judge / solver"]
    DB[("SQLite / Postgres<br/>lever history")]
    FS[("fsspec store<br/>file:// or s3://")]

    S1 <-->|"API-server pod proxy → sandboxd :8080<br/>tar.gz in/out, exec"| GP
    S3 <-->|tool calls| SP
    SP -->|pull workspace tar, delete pod| S3
    S3 -->|push submission| GP
    S0 & S2 & S3 <--> OR
    S4 <--> DB
    S1 & S3 & G4 --> FS
```

### Pipeline stages

| Stage | What happens | Module |
|---|---|---|
| 0 | A Thompson-sampling bandit picks levers from `configs/levers.json`; the generator LLM emits a bundle: `task_prompt.md`, `workspace/`, `reference_solution/`, `oracle_grade.py` (+ `oracle/`), `trivial_baselines/`, `meta.json` | `generator.py`, `bundle.py` |
| 1 | In a fresh sandbox: starter **and** reference must run through the solver with exit 0; the oracle must **fail** the unmodified starter, an empty submission and every trivial baseline; the oracle must **pass** the reference with ≥ `MIN_REF_MARGIN` on every numeric limit, twice with identical results | `gates.py::stage1` |
| 2 | Static audit (prompt names every deliverable, oracle has no network/unseeded randomness, no solution leak) plus an LLM judge from a different model family. Verdict `{"fair", "issues", "patch_suggestion"}` | `gates.py::stage2` |
| repair | Any Stage 1/2 failure is fed back verbatim to the generator, which returns only the files it changes. Up to `MAX_REPAIR_RETRIES` | `main.py::verify` |
| 3 | *training only.* `PASS_K` multi-turn tool-calling rollouts. 100 % → `too_easy`; 12.5–62.5 % → `golden`; 0 % → re-audited by the judge with the failure trajectories → `frontier_hard` or `unfair_hard` | `solver_runner.py` |
| 4 | *training only.* Every task is logged; lever credit updates the bandit; every `EVOLVE_EVERY_N_TASKS` the meta-prompt optimizer rewrites the EVOLVABLE block of the generator prompt | `telemetry.py`, `prompt_evolver.py` |
| Gate 4 | *generation only.* The exported artifact is re-read from the store and re-verified in a fresh sandbox, and its hash must match what was validated | `main.py` |

### Modes

| | `training` | `generation` |
|---|---|---|
| Lever selection | Thompson sampling, re-read from history every task | frozen posterior means |
| Stage 1 + 2 + repair | yes | yes |
| Frontier `pass@k` | yes | no |
| History writes, prompt evolution | yes | no |
| Output | `runs/<run>/export/<task>` + telemetry | `runs/<run>/export/<task>` after Gate 4 |

## Isolation model

- The orchestrator never mounts host paths and never uses `docker exec`. It talks to pods only through
  the Kubernetes API pod proxy, which forwards to `sandboxd` (`docker/sandboxd.py`): `/upload` (tar.gz),
  `/download` (tar.gz), `/exec`, `/health`.
- A solver pod receives only `task_prompt.md` + `workspace/`. When the rollout ends its workspace is
  pulled out, the pod is deleted, and grading runs in a **different fresh pod** that receives the oracle
  and only the declared `submission_files` laid over a pristine workspace. The oracle never coexists
  with solver code, and anything else the solver touched is ignored.
- Pods run as uid 1000, read-only root filesystem, all capabilities dropped, no service-account token,
  CPU/RAM/ephemeral-storage limits, single use.
- Egress is blocked twice: a deny-all-egress `NetworkPolicy` (base), and in the local overlay an
  `egress-guard` init container that installs an iptables OUTPUT drop inside the pod's own network
  namespace. The second exists because Docker Desktop's kindnet applies NetworkPolicy to new pods with a
  lag of a few seconds, which a freshly claimed pod could otherwise slip through.

## Code notes

| Path | Notes |
|---|---|
| `docker/Dockerfile.ee-worker` | Debian 13 base. `TIER=core`: ngspice 44, Verilator 5, Icarus, Gmsh, scikit-rf. `TIER=full` adds KiCad 9 (`kicad-cli pcb drc`) and openEMS built from source with Python bindings (about 5.5 GB) |
| `docker/sandboxd.py` | stdlib-only HTTP daemon; path-confined to `/sandbox`; tar extraction with the `data` filter; process-group kill on timeout |
| `docker/eelib.py` | Grading helper importable by every oracle: `ngspice()`, `meas()`, `spice_num()`, `audit_netlist()`, `element_values()`, `scaled_netlist()`, `subckt_ports()`, `microstrip()` (openEMS FDTD, validated against Hammerstad), `kicad_board()` / `kicad_drc()`, `Grader`/`guard()`. Standardises the result JSON and records the margin of every numeric check |
| `deploy/base` | `sandbox-template.yaml` (namespace, service account, NetworkPolicy, LimitRange) and `warm-pool.yaml` (Deployment holding the pod spec) |
| `deploy/overlays/{local,cloud}` | local: 2 warm pods, pinned local image, egress guard. cloud: 128 warm pods, `runtimeClassName: gvisor`, registry image |
| `orchestrator/sandbox_client.py` | `SandboxPool.claim()` relabels a Ready pod `pool=warm → claimed` under an optimistic `resourceVersion` lock; the ReplicaSet orphans it and starts a replacement. `release()` deletes the pod |
| `orchestrator/bundle.py` | Bundle parsing (`<<<FILE path>>> … <<<END>>>`), structural validation, and `submission()` which builds the graded tree |
| `orchestrator/gates.py` | Stage 1 and Stage 2; `grade()` is shared by Stage 1 and the rollouts |
| `orchestrator/solver_runner.py` | Tool-calling loop (`bash`, `write_file`, `submit`), probe fan-out, band classification |
| `orchestrator/generator.py` | Lever bandit, θ sampling, generation and repair calls, prompt version discovery |
| `orchestrator/prompt_evolver.py` | Rewrites only the EVOLVABLE block; rejects a candidate if the CORE block changes by a byte, grows past `EVOLVE_MAX_GROWTH`, or contains reserved markers |
| `orchestrator/telemetry.py` | `tasks`, `rollouts`, `prompt_versions` tables; fsspec artifact store |
| `orchestrator/llm.py` | OpenRouter client with retries, per-role cost accounting and the `MAX_RUN_COST_USD` hard stop |
| `prompts/domain_notes/` | Hand-verified tool rules per domain (`pcb.md`, `si_pi.md`), injected into the generation request for that domain |
| `orchestrator/dashboard.py`, `dashboard.html` | Local dashboard and run launcher (stdlib HTTP server, no build step) |
| `prompts/` | `generator_system.md` is v0; evolved versions are written as `generator_prompt_v{k}.md` and the highest k is active |

### Models (`configs/*.env`)

| Role | Default | Price per M tokens (in / out) |
|---|---|---|
| Generator, evolver | `z-ai/glm-5.3` | $0.07 / $1.40 |
| Judge | `google/gemini-3.8-flash` | $0.83 / $4.13 |
| Solver | `deepseek/deepseek-v4.1-flash-1017` | $0.036 / $0.50 |
| Ceiling check (optional) | `CEILING_MODEL`, off locally | — |

### Knobs worth knowing

| Key | Local default | Meaning |
|---|---|---|
| `MAX_REPAIR_RETRIES` | 3 | generator repair iterations per task |
| `EVOLVE_EVERY_N_TASKS` | 50 | prompt-evolution cadence, 0 disables |
| `PASS_K` | 4 | rollouts per task (cloud: 8) |
| `STOP_AFTER_VALID` | 1 | stop after this many validated tasks, 0 = run all `MAX_TASKS` |
| `MAX_TASKS` | 4 | candidate tasks per invocation |
| `DOMAINS` | `analog_spice` | which lever domains may be sampled |
| `TOOLS` | empty | comma list of worker tools; when set, task *i* uses a lever needing `TOOLS[i % n]` and `DOMAINS` is ignored |
| `DIFFICULTY` | medium | easy / medium / hard target given to the generator |
| `MIN_REF_MARGIN` | 0.03 | margin the reference must hold on every numeric limit |
| `MAX_RUN_COST_USD` | 3.0 | LLM spend cap per invocation |
| `GENERATOR_REASONING`, `JUDGE_REASONING`, `SOLVER_REASONING` | medium | reasoning effort per role. Leave these set: with no explicit value `z-ai/glm-5.3` can reason for minutes and return nothing |

Any key can be overridden per run with `--set KEY=VALUE` or a real environment variable.

## Commands

```bash
make venv                 # Python deps into .venv
make image TIER=full      # build worker image (core or full), pin a content-addressed tag in the local overlay
make deploy               # kubectl apply -k deploy/overlays/local, wait for the warm pool
make smoke                # sandbox self-test: claim, ngspice, tar in/out, egress block
make poc                  # training mode with configs/local.env (stops at first valid task)
make generate             # generation mode
make dashboard            # local UI on http://127.0.0.1:8787
make status               # pods with pool / run labels
make clean-pods           # delete claimed pods left by a crashed run
```

Long runs on a laptop: macOS idle sleep stalls open LLM streams (it turned a few-minute probe into two
hours during the POC). Prefix runs with `caffeinate -i`, e.g. `caffeinate -i make poc`.

Direct invocation:

```bash
export OPENROUTER_API_KEY=...
.venv/bin/python -m orchestrator.main --mode training   --env configs/local.env
.venv/bin/python -m orchestrator.main --mode generation --env configs/local.env --set MAX_TASKS=20
.venv/bin/python -m orchestrator.main --mode training   --env configs/local.env --set PASS_K=8 --set STOP_AFTER_VALID=0
.venv/bin/python -m orchestrator.main --env configs/local.env --evolve-now     # force one prompt evolution
# one openEMS task and one KiCad task, easy, two rollouts each
caffeinate -i .venv/bin/python -m orchestrator.main --mode training --env configs/local.env \
    --set TOOLS=openems,kicad --set DIFFICULTY=easy --set MAX_TASKS=2 --set STOP_AFTER_VALID=0 \
    --set PASS_K=2 --set LEVERS_PER_TASK=1 --set GRADE_TIMEOUT_S=600 --set SOLVER_CMD_TIMEOUT_S=300
# re-run an existing bundle through the gates (+ probe); optional reviewer notes go through the repair path
.venv/bin/python -m orchestrator.main --mode training --env configs/local.env \
    --recheck runs/<run>/export/<task> --feedback "what is wrong with the task"
sqlite3 runs/telemetry.db "select id,status,band,pass_rate,repairs,lever_ids from tasks"
```

Cloud: `make image TIER=full ENV=cloud`, push the tag, set the registry in
`deploy/overlays/cloud/kustomization.yaml`, `make deploy ENV=cloud CTX=prod-cluster`, then run with
`--env configs/cloud.env`. No Python changes.

## Run artifacts

```text
runs/telemetry.db
runs/<run_id>/tasks/<task_id>/generator_raw/     raw generator replies (initial + repairs)
runs/<run_id>/tasks/<task_id>/gates/             Stage 1/2 report per attempt, zero-pass re-audit
runs/<run_id>/tasks/<task_id>/bundle/            final bundle
runs/<run_id>/tasks/<task_id>/rollouts/          full solver transcripts + grades
runs/<run_id>/export/<task_id>/                  validated task + task.json
```

## Deviations from the spec, and limits

- **Warm pool** is a plain Deployment with claim-by-relabel rather than the agent-sandbox
  `SandboxClaim` CRDs, so nothing has to be installed into the cluster. `SandboxPool` is the only class
  that would change to adopt the CRDs.
- **"Grade strictly outside the container"** is implemented as *outside the solver's container*, in a
  separate fresh pod. The oracle needs the solvers and is itself LLM-written code, so it does not run on
  the host.
- **"Gate 4"** in generation mode is not defined by the spec; it is implemented as export
  re-verification (see above).
- **Tool coverage.** Exercised by generated tasks: ngspice, openEMS, kicad-cli. In the image but not yet
  exercised by a task: Icarus, Verilator, scikit-rf, Gmsh. Not in any tier: Elmer FEM and Xyce (neither
  is packaged for Debian 13 arm64), so the `fem` levers are never sampled.
- **openEMS tasks go through one verified helper**, `eelib.microstrip` (straight microstrip, lossless
  substrate). It returns impedance, effective permittivity and return loss; it does not report insertion
  loss, and the `reference_plane_void` lever is disabled until a verified geometry helper exists for it.
- **KiCad tasks** are hand-written KiCad-7-format boards that KiCad 9 loads; rules come from a locked
  `.kicad_dru`. Only DRC errors and unconnected nets are graded, not warnings.
- **Reference margin** is measured relative to `|limit|` for one-sided limits and to the window width
  for two-sided windows; `MIN_REF_MARGIN` applies to both.
- **Generator latency:** `z-ai/glm-5.3` takes about 5 minutes per bundle. It is cheap ($0.04–0.07 per
  task) but is the throughput bottleneck; `GENERATOR_MODEL` is a one-line swap.
- **ngspice batch quirk** (found on v42, the rule is kept on v44) (baked into the generator prompt): dot-directive `.meas` lines silently drop
  AC results when the deck also has a `.tran`, and exit 0. All testbenches use a `.control` block instead.
- **Local image tags:** the cluster node caches images by tag, so `make image` pins a content-addressed
  tag; rebuilding under a fixed tag silently keeps the old image.
- `eelib` is a convenience the generator is told to use; an oracle that ignores it still works as long as
  it prints the result JSON, but Stage 1 rejects oracles that report no numeric margins.
- Rollouts that die from infrastructure or API errors are excluded from `pass@k`; if more than half fail
  that way the task is recorded as `error` and gives no lever credit.
