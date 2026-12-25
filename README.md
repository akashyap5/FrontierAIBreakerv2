# FrontierAIBreaker (EE RLVR Engine)

## Quick start

Start with step 1; it is enough to look at runs, boards and reviews. Add steps 2 and 3 on a machine that also grades,
runs solvers or re-authors tasks. `make check` says at any time what is still missing, feature by feature.

**1. Clone, install, look at runs.** You need macOS or Linux (on Windows: WSL) and Python 3.11 or newer.

```bash
git clone git@github.com:akashyap5/FrontierAIBreakerv2.git ~/ee-rlvr-project && cd ~/ee-rlvr-project
make venv                 # .venv with the pinned packages of requirements.lock
```

The runs live in Cloudflare R2. Put the bucket's four values in your shell profile (for example `~/.zshrc`), never in
the repository, and open a new terminal:

```bash
export R2_ACCOUNT_ID=... R2_ACCESS_KEY_ID=... R2_SECRET_ACCESS_KEY=... R2_BUCKET=...
```

Then start the dashboard and open http://localhost:8787. It gets the list of runs from the bucket by itself; without
the keys the list is empty.

```bash
make dashboard
```

"Explain failure" and the other Claude buttons use this machine's Claude Code login (`claude auth login`).

**2. Grade boards and run solvers.** You need Docker Desktop with Kubernetes turned on (8 GB of memory or more).

```bash
make image deploy         # KiCad worker image (about 5 minutes, 5.6 GB) and the sandbox pods, on the docker-desktop context
make smoke                # one pod: claimed, tools found, network blocked, released
```

The clone has to be at `~/ee-rlvr-project`, because the solver scripts look for it there. Solvers run through their
own CLIs, each signed in by you (`make check` sees whether Codex and `agy` are installed, not whether they are signed in):

| Model | CLI | Note |
|---|---|---|
| Opus / Fable | Claude Code (`claude auth login`) | runs with `ANTHROPIC_API_KEY` unset |
| Astra | Codex CLI | the ChatGPT app's copy, else `codex` on PATH |
| Neon | `agy` | |

**3. Author and re-author with Ergo.** Re-author jobs run Ergo in Docker on Amazon Bedrock; the authoring loop reaches it
through OpenRouter. Set `AWS_BEARER_TOKEN_BEDROCK` for the first and `OPENROUTER_API_KEY` for the second, like the R2 keys.

```bash
make ergo-image           # the worker image plus the pi coding agent; after make image
```

**Fetch task data.** Task bundles and run folders live in R2. A breaker-loop config needs its board, starting grader
and example task; a single bundle can be fetched by its folder:

```bash
make task-data CONFIG=kria_nets                                                  # what breaker_loop/tasks/kria_nets.json needs
.venv/bin/python scripts/run_store_sync.py fetch tasks/_ergo_night/<TASK_FOLDER>
```

For example, `<TASK_FOLDER>` = `jetson_erg_any_fix` restores the fixed JETSON-ERG-1-ANY bundle.
`breaker_loop/rounds/<loop>/round_1/state.json` names the bundle folder a round uses.

**Start an authoring run.** In each round, Ergo authors a harder variant of a task and a solver ladder attempts
it. The settings are in `breaker_loop/tasks/*.json`; fetch the config's task data first (`make task-data`).

```bash
.venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/<TASK_CONFIG>.json --rounds 1
.venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/<TASK_CONFIG>.json --dry-run   # bundles only
```

For example, `<TASK_CONFIG>` = `jetson` authors from the Jetson Orin PCIe task, and `kria_nets` from the Kria
board.

**Run a specific model** on a task that is already packaged:

```bash
cd breaker_loop
env -u ANTHROPIC_API_KEY ../.venv/bin/python helpers/run_single_rung.py \
  tasks/<SOLVER_CONFIG>.json <NEW_LOOP_NAME> <RUNG_LABEL> <SOURCE_LOOP> <ROUND>
```

- `<SOLVER_CONFIG>`: a file in `breaker_loop/tasks/` whose `ladder` contains the rung (see the table).
- `<NEW_LOOP_NAME>`: any new name. The attempt's files go to `breaker_loop/rounds/<NEW_LOOP_NAME>/`.
- `<RUNG_LABEL>`: the model and effort, from the table.
- `<SOURCE_LOOP>` and `<ROUND>`: the packaged task, read from `breaker_loop/rounds/<SOURCE_LOOP>/round_<ROUND>/state.json`.

For example, to run Opus 5.6 at xhigh on the fixed JETSON-ERG-1-ANY task:
`tasks/kria_solvers.json my_rerun OPUS56_XHIGH jetson_erg_any_fix 1`.

| `<RUNG_LABEL>` | Model | Effort | CLI | A `<SOLVER_CONFIG>` that has it |
|---|---|---|---|---|
| `OPUS56_XHIGH` | Claude Opus 5.6 (`claude-opus-5-6`) | xhigh | Claude Code | `kria_solvers`, `cm4_solvers` |
| `OPUS_XHIGH` | Claude Opus 5.5 (`claude-opus-5-5`) | xhigh | Claude Code | `kria_solvers`, `cm4_solvers` |
| `FABLE_XHIGH` | Claude Fable 5.2 (`claude-fable-5-2`) | xhigh | Claude Code | `marble_next_solvers`, `thor_nets_solvers` |
| `ASTRA_XHIGH` | GPT-6.3 Astra (`gpt-6.3-astra`) | xhigh | Codex CLI | `kria_solvers`, `cm4_solvers` |
| `NEON_XHIGH` | Gemini 4 Neon (`gemini-4-neon-xhigh`) | xhigh | agy | `kria_solvers`, `cm4_solvers` |

Older configs also use plain labels (`FABLE`, `NEON`, `ASTRA`, `OPUS`), whose effort differs from config to config.
Read the config's `ladder` for its model, effort and budget caps (`cost_cap_usd`, `max_replies`, `timeout_s`).
Each rung has its own bridge `port`, so two runs at the same time need different ports. For example,
`OPUS56_XHIGH` is 8931 in `kria_solvers` and 8932 in `cm4_solvers`, so those two can run side by side.

## What this is

The repository builds PCB routing tasks that frontier AI models fail for real engineering reasons:

- The tasks are high-speed differential pairs on real open-hardware boards (Jetson Orin, Thor, Kria, CM4,
  Marble and others).
- An authoring model (Amazon Ergo) writes each task: prompt, starter board, gold routing and grader.
- The task is packaged only if the gold routing passes its own grader and the unrouted starter fails it.
- Solver models (Astra, Opus, Fable, Neon) then attempt the task in sandboxed KiCad pods. A fresh pod grades
  each hand-in for connectivity, DRC, impedance, skew, spacing and return paths.
- A local dashboard shows every run, the failing checks, board renders and an expert-review list.

## Architecture

```mermaid
flowchart LR
    subgraph HOST["Host (this machine)"]
        LOOP["breaker_loop/run_breaker_loop.py<br/>author → package → solver ladder → ledger"]
        RUNG["helpers/run_single_rung.py<br/>one model on a packaged task"]
        CLIS["Solver CLIs<br/>Claude Code · Codex · agy"]
        PI["pi agent (Docker)<br/>Ergo fix and authoring jobs"]
        DASH["orchestrator/dashboard.py<br/>localhost:8787"]
        RUNS[("runs/ folders<br/>live and recent runs")]
        CACHE[("data/r2_cache<br/>copies of what was read")]
        SYNC["scripts/run_store_sync.py"]
    end

    subgraph K8S["Kubernetes, namespace ee-rlvr (Docker Desktop)"]
        SOLVE["solver sandbox pod<br/>prompt + starter board"]
        GRADE["grader pod<br/>oracle + hand-in only"]
    end

    ERGO["Ergo on Amazon Bedrock<br/>(OpenRouter or pi)"]
    R2[("Cloudflare R2<br/>blobs, manifests, run summaries, review list")]

    LOOP -->|author prompt| ERGO
    PI --> ERGO
    LOOP --> RUNG
    RUNG --> CLIS
    CLIS -->|tool calls through a bridge| SOLVE
    SOLVE -->|hand-in| GRADE
    GRADE -->|grade.json| RUNS
    RUNS --> DASH
    R2 --> CACHE --> DASH
    RUNS <-->|push / fetch| SYNC
    SYNC <--> R2
```

## How a launch flows through the code

**Authoring round** (`breaker_loop/run_breaker_loop.py`). `main()` calls `run_round()` once per round. Each step
saves its result to `rounds/<loop>/round_<n>/state.json`, and a re-run skips steps that already finished.

1. **`author()`**
   - `build_author_bundle()` gathers the author's inputs into `tasks/_ergo_night/<folder>/bundle`: the master
     rules, the board, the lever ledger and, with `--with-history`, past summaries.
   - `ergo_until_finished()` runs Ergo through `orchestrator.main --recheck` on a sandbox pod, with Ergo called
     through OpenRouter on Bedrock. A void attempt is resumed from its checkpoint, never restarted.
2. **`package()`**
   - `run_package_steps()` uses `package_handin` to extract the hand-in, build the starter and gold boards on a
     pod, assemble `task_bundle/`, and grade gold and the starter.
   - The round continues only if gold passes and the starter fails. `repair_packaging()` gives Ergo up to two tries
     (`MAX_PACKAGE_REPAIRS`) at fixing a failed package.
3. **`run_ladder()`** calls `run_rung()` for each model in the config's `ladder` until one passes (see below). A
   void attempt stops the loop so a person can look at it.
4. **`review()` and `record()`** write summaries and break notes (with history only) and append the round's row
   to the lever ledger.

**One model on one task** (`run_rung()`, also what `helpers/run_single_rung.py` calls).

1. `write_env_file()` writes the solver's budget notes.
2. The rung's `runner` picks a shell runner:
   - `claude`: `helpers/run_claude_64k.sh`, with API keys removed so the plan is used;
   - `codex`: `scripts/outside_run_codex.sh`;
   - `agy`: `helpers/run_agy_bundle.sh`, with agy's memory set aside.
3. The runner (Claude shown; the others are similar):
   - `start_bridge()` launches `scripts/outside_bridge.py`, which claims a pool pod and loads the starter
     workspace. The CLI's commands run on that pod through a local `./pod` wrapper.
   - `run_main_phase()` starts the CLI session together with `limiter.py`, which enforces the turn, token,
     dollar and time caps, and `watchdog_eda.py`, which flags leaks such as reading oracle paths or using the web.
   - `run_handin_phase()` gives a few extra turns to hand in if a cap stopped the main session.
   - `finish_and_grade()` asks the bridge for the deliverable (`/finish`), then runs `scripts/grade_controls.py`.
     That grades the hand-in in a fresh pod holding only the oracle and the submission, and writes `grade.json`.
   - `write_attempt_summary()` records the status, usage and grade.
4. Back in Python, `read_verdict()` and `read_lane_score()` turn `grade.json` into PASS, FAIL or VOID (VOID means
   no grade) and a per-lane score.
5. `scripts/outside_run_to_dashboard.py` keeps `runs/<run_id>/` up to date while the run is live and after it is
   graded.

**Dashboard** (`orchestrator/dashboard.py`).

- `main()` serves `dashboard.html` from a stdlib HTTP server.
- `--site` also serves it to a short list of people over the web, behind an emailed sign-in code; only the owner can use
  the Claude buttons there, including re-authoring and reruns; the run launcher stays on the machine. Setup: [docs/WEBSITE.md](docs/WEBSITE.md).
- The page polls `/api/state` every 3 s. That merges live `runs/` folders with the runs in R2
  (`orchestrator/run_archive.py`) and answers "unchanged" when nothing is new. "All runs" starts with the newest
  `RECENT_RUNS`; `/api/task` returns one task's checks, rollouts and board renders.
- The Board tab of a failed outside run is an interactive viewer (`orchestrator/board_viewer.js`). It groups the
  failing checks into problems; clicking one zooms every layer to it, boxes it and shows the original routing beside
  it.
  - `/api/board` builds the data on first use (`board_view.py`) and keeps it in `data/board_views/`. It measures the
    boards again (`board_copper.py`, `board_measure.py`, `board_problems.py`), because grades keep only the first few
    points of a violation. Files that are only in R2 are downloaded one by one (`board_files.py`).
  - "Explain failure" asks Claude about one problem (`explain_failure.py`, settings `EXPLAIN_*`) on the subscription
    and keeps the answer.
  - Passed runs, and runs whose files were kept outside the repo, show the KiCad plots instead.
  - Only layers with problems are shown at first; "Show all layers" adds the rest. Copper areas (planes) are named, not
    drawn.
  - A review card's re-authored version lists the boards its job graded again, and each failed hand-in opens in the
    same viewer (board id `regrade.<loop>.<control>`).
- The Expert review list is `breaker_loop/expert_review.json`, read and written through `/api/review*` by
  `orchestrator/expert_review.py`.
- Review jobs: `/api/review/job` starts `scripts/review_job.py` in its own process
  (`orchestrator/review_jobs.py`), with progress in the job folder's `job.json`. There are three kinds:
  - a Claude analysis, which starts by itself when a task moves to review (`data/review_jobs/`);
  - an Ergo re-author from the expert's notes, capped at `REVIEW_REAUTHOR_CAP_USD`, followed by a pod regrade of
    gold, the starter and the earlier hand-ins (`breaker_loop/rounds/<loop>_rfix<n>/`, new bundle under
    `tasks/_ergo_night/`);
  - the same plus a rerun with `REVIEW_RERUN_RUNG`.
- `/api/review/chat` is the "Discuss with Claude" panel (`orchestrator/review_claude.py`).
- A re-author adds its loop to the entry's `aliases`, and each alias is one version of the task. The review card's
  drop-down switches between versions (the newest is shown first); a version with no runs yet shows its job's state
  and regrade.

## Where run data lives

**Run folders.** A live run writes `runs/<run_id>/`, which holds `run.json`, and for each task its
`status.json`, its prompt and bundle, and per-model rollouts with every turn. A breaker loop writes its raw
outputs under `breaker_loop/rounds/<loop>/`. Each round's `state.json`, ledgers, notes and logs stay in git.

**Run summaries and the local cache.** Pushing a run to R2 also writes `summaries/<run_id>.json`: its `run.json`, each
task's status and attempt summaries, and the hashes of the files its detail view opens. The dashboard
(`orchestrator/run_archive.py`) reads a run from its folder while that folder exists, and from its summary afterwards.
It keeps copies of what it read in `data/r2_cache/`, which can be deleted at any time. The files of the newest
`RECENT_RUNS` runs are downloaded ahead of time and open at once; an older run's download on the first click. Start the
dashboard from a shell that has the `R2_*` keys; without them it shows what is in the cache.

**Fetch files from R2** on an outside run (or moving its task to Expert review) restores the run's task bundle (starter,
grader, gold) into its own place, so the Files tab can list it (`orchestrator/run_bundle.py`).

**Several machines.** Every machine shows the runs that any of them pushed, within `R2_REFRESH_S`
(`orchestrator/review_sync.py`):

- "Move to review" uploads the task from the machine that has it: bundle, solver outputs, regraded boards, then the
  runs. Later regrades of a task in review are uploaded too. The review card shows "uploading files" meanwhile.
- One machine owns the review list: the last one that started the website (`--site`). It takes over the list as it was
  in R2 and keeps its own earlier list under `data/`. The other machines show a copy that is edited on the website, and
  their "Move to review" sends the owner a request.
- Two machines cannot replace each other's folder of the same name: the second push is refused.

**Cloudflare R2.** `orchestrator/r2_store.py` keeps each distinct file once, as a content-addressed object:

| Key | What it holds |
|---|---|
| `blobs/<sha256>.zst` | one zstd-compressed object per distinct file content (KiCad boards compress about 5x, transcripts about 15x) |
| `manifests/<folder path>.json` | one per archived folder: `{"folder", "pushed_at", "machine", "files"}`; each file entry is `{"sha256", "size_bytes", "is_executable"}` or `{"symlink": target}` |
| `verified/<folder path>.json` | the folder was downloaded back and matched its manifest |
| `summaries/<run_id>.json` | what the run list shows of one run, written after its files |
| `reviews/list/current.json`, `reviews/requests/` | the expert review list with the machine that owns it, and requests to add tasks |
| `backups/<name>` | whole files kept as they are, such as a database snapshot |

Identical files across runs and bundles are stored once: about 18 GB of distinct content takes about 4 GB.
Empty directories are not recorded.

`scripts/run_store_sync.py` moves folders between disk and R2:

- `push` uploads new blobs, the folder's manifest and a run's summary. It leaves out files that hold an API key
  (`orchestrator/key_check.py`): a model that prints its environment writes the key into its log.
- `verify` downloads every blob back and checks its hash.
- `clean --yes` deletes verified local folders whose files are the same as in R2.
- `fetch` restores folders, into their own place or `--into DIR`.
- `summarize` writes missing run summaries from what is in R2.

What was pushed and verified is recorded in R2 itself. The archived folders (`orchestrator/archive_layout.py`) are:

- every `runs/<run_id>`;
- each breaker loop's raw outputs, and each finished re-author round (`*_rfix<n>`) as a whole;
- the task bundles under `tasks/_ergo_night/`;
- the data folders listed in `configs/r2_data_folders.txt`.
