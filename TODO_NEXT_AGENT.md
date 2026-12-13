# TODO for the next Claude agent (Windows desktop, written 2026-12-10 on the Mac)

The machine: Windows, 4 TB disk, 128 GB RAM. The work moves from a MacBook (arm64, Docker Desktop Kubernetes,
7.75 GiB cluster) to this desktop. Read this file first, then `breaker_loop/WINDOWS_MOVE_PLAN.md` (the detailed plan
for the breaker loop). Work in short visible steps: tell the user what you are about to do, run one cheap check,
report. The user is not an EE expert and reads plain status notes.

## 0. What came over and what did not
- [ ] The repo was cloned from GitHub (private `akashyap5/FrontierAIBreaker`, commit `5de6775` "Snapshot of all work
      before moving..."). It holds code, docs, tasks and the run folders (`runs/`).
- [ ] **Paths were scrubbed.** In committed files the Mac username was replaced by `user`, so old paths read
      `/Users/user/ee-rlvr-project/...`. They point nowhere on this machine; section 3 fixes the ones that matter.
      Paths inside old run logs are history: leave them.
- [ ] **Not in git (ask the user to copy by hand if wanted):**
  - `third_party/` (1.8 GB benchmark clones: Analog Design Bench, EDA Bench, PCBWorld). Licence limits: never commit.
  - Lifted-benchmark run folders and bundles (ignored in `.gitignore`). Keep it that way.
  - `.venv/` (recreate).
  - The OpenRouter key. It lives in the user's shell environment (`OPENROUTER_API_KEY`), not in any repo file. The
    user sets it; never print it, never write it into a tracked file.
  - Claude's memory folder from the Mac (`~/.claude/projects/<mac-project-key>/memory/`, 40 notes). If the user
    copies it, put it in this machine's project memory folder (its name follows the new path, e.g.
    `-home-<user>-ee-rlvr-project`). If not, section 1 below has the rules that matter most.

## 1. Standing rules (from the user; follow without being asked)
- **Privacy in commits:** commit with `-c user.name="akashyap5" -c user.email="akashyap5@users.noreply.github.com"`.
  Before each commit, grep the staged diff for the user's real name/username/email and for key patterns. Commit and
  push only when the user asks.
- **Secrets:** never print the OpenRouter key or the kubeconfig credential in chat.
- **Claude and Neon run locally only, never via API:** Claude (Opus/Fable) through the headless Claude Code CLI on the
  user's subscription with `ANTHROPIC_API_KEY` unset; Neon only through Google's Antigravity CLI (`agy`), never on
  OpenRouter. Astra through the Codex CLI on the ChatGPT subscription. Other models (Ergo, Kimi, GLM, DeepSeek) go
  through OpenRouter.
- **Budgets:** $8.25 per solver attempt is the fair budget for every model; going over is a budget FAIL, as is running
  out of turns ("pacing is a failure"). The run cap (`MAX_RUN_COST_USD`) is only a safety limit. Keep reply/turn
  limits high enough that dollars bind first (Neon needs ~2x Fable's replies). Report cost with every result.
- **Void attempts** (pod lost, API error, grader printed no result) are resumed with `RESUME_FROM`, never rerun from
  scratch. Discuss with the user first when the result matters.
- **Task design:** tasks start from real public designs (name the source first). Never hand the solver a grader or
  checker for the graded verdict. Authoring checks are only: gold passes, blacked-out starter fails, plus the harness
  stage-1 gate. No broken-variant controls.
- **Don't start runs (anything that spends money) the user didn't ask for.** Stop only processes you started.
- **Don't edit `breaker_loop/masterPrompt/`** (the user's master prompt and rules) without their word.
- **Code rules:** `CLAUDE.md` applies to all non-task code (descriptive names, no magic numbers, short functions,
  docstrings). Refactors need a sanity run.
- **Parked by the user (do not resume without their go-ahead):** ButterStick learnable task (Kimi 3/4, no 5th attempt
  yet); task generation in general was stopped on 12-02 except what the user starts explicitly.

## 2. Set up the machine (with the user; they run anything needing their password or logins)
- [ ] **WSL2 + Ubuntu.** Keep the repo in the Linux filesystem (e.g. `~/ee-rlvr-project`), not under `/mnt/c`: the
      bash helpers and `.venv/bin/python` paths assume Linux, and `/mnt/c` is slow for 19 GB of small files.
- [ ] **Give WSL the hardware.** By default WSL2 takes only half the RAM. Suggest a `%UserProfile%\.wslconfig` with
      `memory=110GB`, `processors=<all cores>`, `swap=16GB`, then `wsl --shutdown`. Check the result with `free -g` and
      `nproc`. Check the WSL virtual disk can grow past the repo plus images (`df -h ~`); 4 TB is plenty.
- [ ] **Run Claude Code inside WSL** so bash scripts and paths work. Find out how the desktop app on Windows opens a
      WSL folder; if it can't, use the `claude` CLI installed inside WSL.
- [ ] **Kubernetes.** `deploy/overlays/desktop/` is already written for "k3s in WSL2", image `ee-worker:desktop`,
      12 replicas, 3Gi per pod. Install k3s (or Docker + kind) in WSL. Note the new kube context name.
- [ ] **Worker image.** The Mac image `ee-worker:local-adb46` is arm64 and will not run here. Rebuild for x86:
      `make image ENV=desktop`, then `make deploy ENV=desktop CTX=<new context>`. With k3s, the image must be
      imported into k3s's containerd (or pushed to a local registry); check what the Makefile's `image` target does
      and adjust. KiCad 9 and the other EDA tools come from the Dockerfile.
- [ ] **Size the pool for this machine.** Each pod asks for 2 CPU. Replicas ~ `nproc / 2`, memory per pod x replicas
      must fit in WSL's RAM. Pod memory is a user decision (section 3, item 4).
- [ ] **Python:** recreate `.venv` (`python3 -m venv .venv` and install the repo's requirements).
- [ ] **Solver CLIs, each signed in by the user on their subscription (no API keys):**
  - Claude Code (Fable/Opus). The Mac scripts call the app-bundled binary under `~/Library/Application Support/...`;
    on Linux use the `claude` on PATH.
  - Codex CLI (Astra). The Mac scripts call `/Applications/ChatGPT.app/.../codex`; on Linux install the Codex CLI and
    sign in with ChatGPT.
  - Antigravity `agy` (Neon, user has Google AI Pro). Install the Linux build inside WSL with Google's installer
    (`curl -fsSL https://antigravity.google/cli/install.sh | bash`, goes to `~/.local/bin/agy`; docs:
    antigravity.google/docs/cli/install), not the Windows build. The user signs in with Google on first run. Its data
    folder was `~/.gemini/antigravity-cli/` on the Mac; check the Linux location for `run_agy_bundle.sh`.
- [ ] `OPENROUTER_API_KEY` set in the user's WSL shell profile (they do it).

## 3. Code changes (you do these; small commits only when the user asks)
1. [ ] **Mac paths in scripts the next runs use.** Derive paths from the script's own location or from PATH:
   - `breaker_loop/helpers/run_claude_64k.sh` (REPO_ROOT and the Claude binary), `breaker_loop/helpers/run_agy_bundle.sh`
     (P), `breaker_loop/helpers/agy_watch.py`, `breaker_loop/helpers/watchdog_eda.py`
   - `tasks/_ergo_night/learnable/tools/package_handin.py` and `make_learn_bundle.py` (REPO); also `ergo_round.sh`,
     `kimi_x3.sh`, `night_loop.py`, `hang_watchdog.py` in the same folder
   - `scripts/run_claude_local.sh`, `scripts/outside_run_claude.sh`, `scripts/outside_run_codex.sh`,
     `scripts/outside_watchdog.py`, `orchestrator/diagnose.py`, `Makefile`
   - Find the rest with: `git grep -l -E '/Users/user/|/Applications/|Library/Application Support|/private/tmp/claude-501|open -a Docker' -- ':!runs' ':!*.md' ':!*.json' ':!*.log'`
     (task folders' `verify*.py` and `tasks/analog_launch/helpers/` copies are older one-offs: fix only if used.)
2. [ ] **Cluster config.** `KUBE_CONTEXT=docker-desktop` sits in `configs/defaults.env` and `configs/local.env`. Add
   `configs/desktop.env` with the new context, namespace and concurrency. Make `breaker_loop/run_breaker_loop.py`
   take the env file from a `--env` flag (today it is the constant `LOCAL_ENV = "configs/local.env"`).
3. [ ] **Saved loop state** `breaker_loop/rounds/jetson_brk/round_1/state.json` holds absolute Mac bundle paths.
   Rewrite them relative to the repo, and make the script save relative paths from now on.
4. [ ] **Pod memory (ask the user).** Pods have 3Gi on the Mac and in the desktop overlay ("so grades match the local
   cluster"). With 128 GB, 6-8Gi per pod is cheap and would rule out memory as the cause of the Jetson pod losses.
   Old grades were made at 3Gi. `/sandbox` (2Gi) and `/tmp` (1Gi) emptyDir limits evicted pods on 27-36 MB boards
   before; consider raising those too.
5. [ ] **Small loop bug:** the stop message says "after 2 resumes" but the loop allows 3 (`MAX_ERGO_RESUMES + 1`).
6. [ ] **Memory statements disagree:** POD_NOTES says 3 GB; rule 27 and the Jetson starter prompt say 2 GB. Make them
   match the new pod size; rule 27 is in the user's master file, so ask first.
7. [ ] **Host-kill guard.** Claude Code solver agents have `kill`/`pkill`/`killall` denied
   (`scripts/run_claude_local.sh`); agy and Codex runners don't. On the Mac an agent's `pkill -f cat` once took down
   Docker and every job. Worth adding the same guard to the agy/Codex launchers.

## 4. Checks before any money is spent
1. [ ] `make smoke ENV=desktop` (harness smoke test).
2. [ ] Dashboard loads old runs (`orchestrator/dashboard.py`).
3. [ ] Breaker loop dry run: `--name jetson_dryrun --dry-run`, then the harness stage-1 gate
   (`orchestrator.gates.stage1`) on both dry-run bundles; delete the dry-run folders afterwards.
4. [ ] `breaker_loop/helpers/replay_and_measure.py` (no model calls, ~20-30 min): rebuilds Ergo's round-1 workspace up
   to turn 109 and runs the gold grade while sampling pod memory. Tells whether Ergo's grader needs more than 3 GB.
   Its run ids are in the repo; check its paths after section 3.

## 5. Open decisions for the user (ask; do not decide)
- [x] **DECIDED 2026-12-10: no gold.** The user (on a friend's advice: the EE limits are industry standard, so a human
  can meet them) dropped the gold-pass requirement for breaker tasks. New recipe: black out the pairs, grade by the EE
  rules, the starter must fail, nothing has to pass beforehand; loosen a limit a little only if every model fails.
  Work this needs (draft, show the user, they approve before `masterPrompt/` changes):
  - Prompt/rules: drop the gold-must-pass parts of rules 1/5/10 and the rule-8 conflict; forbid the author from
    loosening the EE numbers; state how impedance is computed (stack-up from the board file + the named 2-D field
    solver; 1% is a calculation target, not a fab tolerance); add a breakout-zone exemption for 2x-height spacing near
    connector/BGA pins; reword rule 15 so the grader does not load/compare the whole board as text (memory).
  - Replace the lost grader-bug check with a calibration report on the original routing (not pass/fail): pair
    lengths match KiCad / Antmicro's portal (e.g. PCIE1_TX0 73.300 / 73.288 mm), connectivity/clearance/return-via
    checks pass, and it fails only on the known EE rules.
  - DONE 12-11 on the Mac: the loop's authoring check and package gate no longer need a gold pass (starter must
    fail; the original routing is graded as calibration). The harness needed no change. `--env` flag added;
    `package_handin.py` / `make_learn_bundle.py` find the repo themselves; resume message fixed. The loop now also
    runs an Ergo review after the ladder that writes break write-ups into `DOCUMENTED_FRONTIER_BREAKS.md`.
  - When every model fails: check why before loosening. One rule failed by tiny margins at the same pin field means
    the rule is infeasible there; varied real mistakes mean a genuine break (have the EE look at one or two boards).
- [ ] *(Background for the decision above.)* **EE rules vs the real board.** The real Antmicro Jetson board, used as gold,
  fails the EE expert's rules: impedance 78.5 ohm (In3) / 97.5 ohm (F.Cu) against "within 1% of 85"; lane-1 skew
  0.22 mm against 0.1% (~0.07 mm); spacing ~0.2 mm against 2x height (0.40-0.48 mm). Rules 19/20/23 also contradict
  rules 1/5/10 (gold passes with 10% room) and 8 (one-sided limits). Ergo quietly loosened the limits (70-121 ohm).
  Options: (a) you draft rule fixes in a copy for the user to approve, (b) the user asks the EE whether 1% and 0.1%
  are hard limits, (c) a rerouted gold that meets them (beyond Ergo's budget). Details in
  `breaker_loop/rounds/jetson_brk/summaries/` and `breaker_loop/WINDOWS_MOVE_PLAN.md`.
- [ ] **Pod memory** (section 3, item 4).
- [ ] **Round 1 of the Jetson loop:** resume the void author attempt (run `20261210-010949-train`, 135 turns, $2.41;
  Ergo total $3.07 of the $12 cap) or start a fresh loop name once the prompt is fixed. Resuming builds the loosened
  grader. Run command when approved:
  `.venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/jetson.json --rounds 2`
  (ladder Fable high -> Neon high -> Astra high; Ergo $1.5 summary + $4 author per round).
- [ ] Older unanswered offers: install KiCad on the host; ButterStick 5th Kimi attempt.

## 6. Where to read up
- `breaker_loop/WINDOWS_MOVE_PLAN.md` - the breaker-loop move plan (same facts, more detail).
- `breaker_loop/masterPrompt/` - the user's master prompt and authoring rules (read-only for you).
- `breaker_loop/run_breaker_loop.py` + `breaker_loop/tasks/jetson.json` - the deterministic loop and its config.
- `breaker_loop/rounds/jetson_brk/` - round-1 log, ledger, Ergo's summaries and lever analysis.
- `docs/AUTHORING_RULES.md`, `docs/learnable/` - authoring rules and the Kimi learnable-task strategy file.
- `CLAUDE.md` - code rules.
