# FrontierAIBreaker (EE RLVR Engine)

## Quick start

**Clone and set up.** You need macOS or Linux, Docker Desktop with Kubernetes turned on, and Python 3.11 or newer.

```bash
git clone git@github.com:akashyap5/FrontierAIBreakerv2.git ~/ee-rlvr-project && cd ~/ee-rlvr-project
make venv                 # .venv with requirements.txt
make image deploy         # KiCad worker image and the sandbox pod pool on the docker-desktop context
```

Set these keys in your shell profile (for example `~/.zshrc`). Never put them in the repository.

- `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` and `R2_BUCKET`: run data in Cloudflare R2.
- `OPENROUTER_API_KEY`: Ergo authoring, pinned to the Amazon Bedrock provider.
- `AWS_BEARER_TOKEN_BEDROCK`: Ergo through the pi agent.

Solvers run through their own CLIs, each signed in by you:

| Model | CLI | Note |
|---|---|---|
| Opus / Fable | Claude Code (`claude auth login`) | runs with `ANTHROPIC_API_KEY` unset |
| Astra | Codex CLI | |
| Neon | `agy` | |

`data/runs.db` (the dashboard's database) is not in git. To get it, do one of the following:

- copy it from a backup;
- download `backups/runs.db.<date>` from the bucket;
- rebuild it from fetched run folders with `scripts/index_runs.py`.

**Fetch the task data a run needs.** Task bundles and run folders live in R2:

```bash
.venv/bin/python scripts/run_store_sync.py status
.venv/bin/python scripts/run_store_sync.py fetch tasks/_ergo_night/jetson_erg_any_fix
```

**Start the UI**, which serves http://127.0.0.1:8787:

```bash
make dashboard
```

**Start an authoring run.** In each round, Ergo authors a harder variant of a task and a solver ladder attempts
it. The settings are in `breaker_loop/tasks/*.json`.

```bash
.venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/jetson.json --rounds 1
.venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/jetson.json --dry-run   # bundles only
```

**Run a specific model** on a task that is already packaged. A rung label comes from a solver config's `ladder`
(`NEON_XHIGH`, `ASTRA_XHIGH`, `OPUS_XHIGH`, `OPUS56_XHIGH` in `breaker_loop/tasks/kria_solvers.json`). The
source loop and round name a `breaker_loop/rounds/<loop>/round_<n>/state.json` that points at the bundle.

```bash
cd breaker_loop
env -u ANTHROPIC_API_KEY ../.venv/bin/python helpers/run_single_rung.py \
  tasks/kria_solvers.json my_rerun OPUS56_XHIGH jetson_erg_any_fix 1
```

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
        DASH["orchestrator/dashboard.py<br/>127.0.0.1:8787"]
        RUNS[("runs/ folders<br/>live and recent runs")]
        DB[("data/runs.db<br/>SQLite run store")]
        SYNC["scripts/run_store_sync.py"]
    end

    subgraph K8S["Kubernetes, namespace ee-rlvr (Docker Desktop)"]
        SOLVE["solver sandbox pod<br/>prompt + starter board"]
        GRADE["grader pod<br/>oracle + hand-in only"]
    end

    ERGO["Ergo on Amazon Bedrock<br/>(OpenRouter or pi)"]
    R2[("Cloudflare R2<br/>blobs + manifests")]

    LOOP -->|author prompt| ERGO
    PI --> ERGO
    LOOP --> RUNG
    RUNG --> CLIS
    CLIS -->|tool calls through a bridge| SOLVE
    SOLVE -->|hand-in| GRADE
    GRADE -->|grade.json| RUNS
    RUNS -->|scripts/index_runs.py| DB
    RUNS --> DASH
    DB --> DASH
    RUNS <-->|push / fetch| SYNC
    SYNC <--> R2
```

## Where run data lives

**Run folders.** A live run writes `runs/<run_id>/`, which holds `run.json`, and for each task its
`status.json`, its prompt and bundle, and per-model rollouts with every turn. A breaker loop writes its raw
outputs under `breaker_loop/rounds/<loop>/`. Each round's `state.json`, ledgers, notes and logs stay in git.

**SQLite (`data/runs.db`).** `scripts/index_runs.py` copies each finished run folder into one SQLite file. The
dashboard reads a run from its folder while that folder exists, and from SQLite afterwards; it never calls R2.
The file holds, per run:

- `run.json`;
- each task's status, summary and bundle metadata;
- attempt summaries and rollouts (zlib-compressed JSON);
- the bundle files the dashboard shows;
- gate reports and board renders.

Full boards, transcripts and checkpoints are not stored in it.

**Cloudflare R2.** `orchestrator/r2_store.py` keeps each distinct file once, as a content-addressed object:

| Key | What it holds |
|---|---|
| `blobs/<sha256>.zst` | one zstd-compressed object per distinct file content (KiCad boards compress about 5x, transcripts about 15x) |
| `manifests/<folder path>.json` | one per archived folder: `{"folder", "pushed_at", "files"}`; each file entry is `{"sha256", "size_bytes", "is_executable"}` or `{"symlink": target}` |
| `backups/<name>` | whole files kept as they are, such as a `runs.db` snapshot |

Identical files across runs and bundles are stored once: about 18 GB of distinct content takes about 4 GB.
Empty directories are not recorded.

`scripts/run_store_sync.py` moves folders between disk and R2:

- `push` uploads new blobs and the folder's manifest.
- `verify` downloads every blob back and checks its hash.
- `clean --yes` deletes verified local folders that are unchanged since the push.
- `fetch` restores folders, into their own place or `--into DIR`.

The local ledger `data/r2_sync.db` records what was pushed and verified. The archived folders are:

- every `runs/<run_id>`;
- each breaker loop's raw outputs;
- the task bundles under `tasks/_ergo_night/`;
- the data folders listed in `configs/r2_data_folders.txt`.
