# Moving the breaker loop to the Windows desktop (128 GB RAM)

Written 12-10 on the Mac, for the session that picks this up on the new machine. Nothing below has been done yet.

## Where things stand
- **Breaker loop, Jetson, round 1:** stopped. The Ergo summary is done ($0.66). Ergo's authoring attempt lost its
  sandbox pod 4 times and never handed in files. The last save is run `20261210-010949-train` (135 turns, $2.41).
  `rounds/jetson_brk/round_1/state.json` marks the author step void. Ergo has spent $3.07 in all, under the $12 cap.
  No solver has run.
- **Pod losses:** the cause is not confirmed. Every loss happened while Ergo ran its own grader in the background,
  after its turn-109 edit that compares the whole 36 MB board as text. One plain board load takes only ~270 MB. Two
  test runs of `helpers/replay_and_measure.py` were invalid (the replay skipped commands that held Ergo's import
  fixes). The third, fixed version was stopped by the move before it finished.
- **Prompt conflicts (needs the user's decision):** the real Antmicro board, as gold, fails the EE rules. Impedance
  is 78.5 ohm on In3 and 97.5 ohm on F.Cu against "within 1% of 85". Skew is 0.22 mm on lane 1 against 0.1%
  (~0.07 mm). Spacing to other signals is probably ~0.2 mm against 2x height (0.40-0.48 mm). Rules 1/5/10 (gold
  passes with 10% room) and 8 (one-sided limits) contradict rules 19/20/23. Ergo dealt with it by silently loosening
  the limits (impedance window 70-121 ohm). The user chooses: I draft rule fixes, or they ask the EE first. Do not
  edit `masterPrompt/` without their word.
- **Nothing is committed.** The working tree has about 460 changed or untracked paths.

## 1. Move the files (the user does this)
- Copy the **whole folder**, untracked files included: `runs/` (13 GB), `tasks/` (5.6 GB), `breaker_loop/`,
  `configs/`. A git clone loses everything uncommitted.
- Put it inside the WSL2 Linux filesystem (e.g. `~/ee-rlvr-project`), not under `/mnt/c`. The bash helpers, the
  `.venv/bin/python` paths and file speed all assume Linux.
- `configs/local.env` holds the OpenRouter key. Copy it privately and never print it.
- Claude's memory for this project is in `~/.claude/projects/-Users-user-ee-rlvr-project/memory/` on the
  Mac. Copy it to the new project's memory folder; the folder name follows the new path, e.g.
  `-home-<user>-ee-rlvr-project`.

## 2. Set up the machine (the user does this, with my help)
- WSL2 (Ubuntu) with Docker and a Kubernetes cluster. `deploy/overlays/desktop/` is already written for "k3s in
  WSL2, 12 warm pods".
- Rebuild the worker image there. The Mac image `ee-worker:local-adb46` is arm64 and will not run on x86. Run
  `make image ENV=desktop`, then `make deploy ENV=desktop CTX=<new context>`.
- Python: recreate `.venv` from the repo's requirements.
- Solver CLIs, each logged in on the subscription (no API keys): Claude Code (Fable), agy (Neon), Codex (Astra).
  Keep `ANTHROPIC_API_KEY` unset; the loop unsets it anyway.
- The kubeconfig credential stays out of chat.

## 3. Code changes (I do these on the new machine)
1. **Hard-coded Mac paths.** Derive the repo root from the file's own location in:
   - `breaker_loop/helpers/run_claude_64k.sh` (REPO_ROOT)
   - `breaker_loop/helpers/run_agy_bundle.sh` (P)
   - `tasks/_ergo_night/learnable/tools/package_handin.py` and `make_learn_bundle.py` (REPO)

   `night_loop.py`, `hang_watchdog.py`, `ergo_round.sh` and `kimi_x3.sh` in the same folder also hold the path, but
   the breaker loop doesn't use them.
2. **Cluster config.** Add `configs/desktop.env` with the new `KUBE_CONTEXT`. Today `KUBE_CONTEXT=docker-desktop`
   is in both `local.env` and `defaults.env`. Turn the loop's `LOCAL_ENV = "configs/local.env"` into a
   `--env` flag or a field in `tasks/jetson.json`.
3. **Saved loop state.** `rounds/jetson_brk/round_1/state.json` stores absolute `/Users/...` bundle paths.
   Rewrite them to relative paths, and make the script save relative paths from now on.
4. **Pod memory (the user decides).** The desktop overlay keeps 3 Gi per pod "so grades match the local cluster".
   With 128 GB, 6-8 Gi per pod costs little and would rule out memory as the cause of the pod losses. Grades of
   old runs were made at 3 Gi.
5. **agy memory set-aside.** `run_agy_bundle.sh` moves agy's memory folder aside during a run. Check that folder's
   location on Linux.
6. **Small bug.** The loop's stop message says "after 2 resumes" but it allows 3 (`MAX_ERGO_RESUMES + 1`). Fix the
   wording or the count.
7. **Prompt-level memory note.** POD_NOTES says 3 GB, but rule 27 and the Jetson starter prompt say 2 GB. Make
   them match the new pod size; rule 27 sits in the user's master file, so ask first.

## 4. Check before spending anything
1. Run `make smoke ENV=desktop` (the harness smoke test).
2. Do a dry run of the loop with `--name jetson_dryrun --dry-run`, run the harness stage-1 gate on both bundles
   (as on 12-09), then delete the dry-run folders.
3. Rerun `breaker_loop/helpers/replay_and_measure.py` (no model calls). It rebuilds Ergo's workspace up to turn
   109 and runs the gold grade while sampling memory. Its run ids and paths assume this repo; it takes ~20-30 min.
   This shows whether Ergo's grader needs more than 3 GB.

## 5. Then, with the user's go-ahead only
- Settle the prompt conflicts first. The current round-1 attempt was building a loosened grader, so resuming it
  would test limits the EE did not ask for. The options: resume it anyway (standing rule: resume void attempts
  rather than restart, but discuss when the result matters), or start a fresh loop name after the prompt is fixed.
- Then run the loop: `.venv/bin/python breaker_loop/run_breaker_loop.py --task breaker_loop/tasks/jetson.json
  --rounds 2`.
