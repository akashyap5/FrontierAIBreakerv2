# Failure definition v1 — when does a solver attempt count as failed?

Status: v1, adopted 2026-11-21. Implemented in `orchestrator/solver_runner.py` (`rollout()`), limits in
`orchestrator/config.py`. Change this file and the version number together with the code.

## Principle

A budget is fair when it is

1. **the same for every model**,
2. **independent of how fast a provider happens to serve the model** (the same model can run at 30 or
   150 tokens per second depending on load), and
3. **told to the solver before it starts**.

Wall-clock time fails (2). Turns and output tokens pass all three, because they measure how much work
the model did. So **turns and tokens are the budget; wall-clock limits exist only as safety nets**
against hangs, and are set far above what the budget would normally take.

## The budget (per attempt)

| Limit | Config key | v1 value | Kind |
|---|---|---|---|
| Replies (turns) | `MAX_SOLVER_TURNS` | 30 | budget |
| Output tokens in total, thinking included | `SOLVER_TOKEN_BUDGET` | 150,000 | budget |
| Output tokens in one reply, thinking included | `SOLVER_REPLY_MAX_TOKENS` | 16,000 | budget |
| One shell command | `SOLVER_CMD_TIMEOUT_S` | 90 s | budget (the command is killed, the attempt goes on) |
| One reply, wall clock | `SOLVER_REPLY_TIMEOUT_S` | 900 s | safety net |
| Whole attempt, wall clock | `SOLVER_ATTEMPT_TIMEOUT_S` | 3,600 s | safety net |

The solver is told the turn, token and command limits in its system prompt (`budget_text()`), and is
reminded when 5 turns remain or 80 % of the tokens are used.

900 s per reply: a full 16,000-token reply at a slow 20 tokens/s takes 800 s, so a legitimate reply is
never cut off by the clock. The 150,000-token total is a starting value; it should be reset to about
three times what successful attempts use once there is data.

## How an attempt ends

Exactly one `stop_reason` is recorded:

| `stop_reason` | Meaning |
|---|---|
| `submitted` | the solver called `submit` |
| `turn_limit` | all turns used |
| `token_budget` | all output tokens used |
| `no_tool_calls` | two replies in a row without a tool call (an empty reply counts: the per-reply token limit was spent on thinking) |
| `reply_timeout` | a **second** reply exceeded the reply safety net. The first one is discarded, costs one turn, and the solver is told |
| `attempt_timeout` | the attempt safety net was reached |

## Pass, fail, error

- **In every case above the workspace is pulled and graded exactly as it stands**, in a fresh pod.
- **Pass** = the grader passes those files. An attempt that ran out of budget still passes if its files
  are already correct.
- **Fail** = anything else. Running out of turns or tokens, thinking past the limits, looping, or never
  submitting is a **solver failure**, and it counts in the pass rate.
- **Infrastructure error** = a fault outside the model's control: OpenRouter or HTTP errors that persist
  after 4 retries, or a pod / grading-pod fault. These attempts are marked `error` and **excluded** from
  the pass rate. If more than half of a step's attempts are errors, the step is void and the task gets no
  band.

## Labels and saved submissions

Every attempt stores the deliverable files it handed in (`final_files`) and a coarse `label`:
`pass`, `infra_error`, `no_candidate` (deliverable identical to the starter) or `candidate_failed`
(something was handed in and the grader rejected it — a person still has to name the mistake).

## Solver instruction versions

`SOLVER_PROMPT_VERSION` is stored with every attempt; pass rates from different versions must not be pooled.
v1: original instructions. v2 (2026-11-21): adds one generic hint — "Get a complete first attempt into the
deliverable early, check it with the tools provided, then improve it."

## Hand-in turns (v1.1, 2026-11-22)

When the turn or token budget runs out, the solver gets `SOLVER_WRAPUP_TURNS` (default 3) further replies with one
instruction: write the best current result into the deliverable, even if incomplete. The stop reason stays
`turn_limit` / `token_budget`, pass/fail is unchanged (the files are graded as they stand), and the solver is told
about these replies in advance. Purpose: a failed attempt then shows how far it got (for example connections
still missing) instead of an untouched file. `wrapup_from_turn` records where the hand-in began. Solver prompt
version 3 carries this sentence; do not pool with v2.

## Outages and resume (2026-11-22)

- **Our network drops:** a model call waits up to `NET_OUTAGE_WAIT_S` (default 1 h) for the connection to return
  before it fails, so a short outage pauses an attempt and does not end it.
- **The process dies (reboot, kill, long outage):** every turn end is a checkpoint saved in the attempt's
  rollout file. Start the same command again with `--set RESUME_FROM=runs/<run>/tasks/<task>/rollouts`:
  attempts that ended properly are kept unchanged, attempts that were cut off continue from their last
  checkpoint. The old pod is gone, so the workspace is rebuilt by re-running the logged tool calls in a fresh
  pod while the model sees the original results. Commands that are random or depend on timing may rebuild
  slightly different files; `resumed_at_turn` marks such attempts for audit. No tokens are spent on the replay.
- Attempts saved before this date have no checkpoint and cannot be resumed.
- Resume data is kept for the newest `KEEP_RESUME_RUNS` runs (default 20). At the start of each run, older runs
  have the transcript and checkpoint removed from their attempt files (about half the file); the turn-by-turn
  trace, grades and submitted files stay. Pruned attempts are marked `resume_pruned` and cannot be resumed.

## Loops

A loop needs no kill switch: the turn limit bounds it and a looping attempt simply fails. As a courtesy,
when the same tool call returns the same result three times in a row the solver gets one message telling
it so (once per distinct call).

## Changes of 2026-11-23 (v1.2, solver prompt version 4; do not pool with earlier versions)

- **Default budget:** 80 turns, 360,000 output tokens in total, 32,000 per reply, 300 s per command
  (`orchestrator/config.py`; the table above shows the v1 values).
- **A reply cut off by thinking no longer ends the attempt.** When a reply arrives with `finish_reason == "length"`,
  no text and no tool call, the whole per-reply allowance went to thinking. It costs the turn and the tokens, the
  solver is told ("Your previous reply hit the 32,000-token thinking limit before emitting a tool call. Keep
  reasoning brief and emit a tool call immediately."), and the attempt continues until the turn or token budget
  ends, hand-in replies included. `thinking_cutoffs` counts these per attempt. `no_tool_calls` now only means two
  replies in a row that had room to act and did not. This closes the bug found on 2026-11-22 (4 of 10 GLM 5.3
  attempts on `tasks/review` ended that way at turns 16 to 41 of 150).
- **The LLM fairness judge is advisory** (`STAGE2_BLOCKING=0`, the default): its verdict is recorded and never
  rejects a task. Tasks are gated on the deterministic checks of stage 1 (the reference passes, the fail controls
  fail); fairness is signed off by a person after a failure is confirmed.

## Changes of 2026-11-23, second part (v1.3, solver prompt version 5)

Replies without a tool call no longer end an attempt early with nothing written down:

- **Empty reply** (no text, no tool call), whatever its finish reason: costs the turn and the tokens, the solver is
  told, the attempt continues. `thinking_cutoffs` (finish reason `length`) and `empty_replies` count them.
- **Less thinking after an empty reply:** the next reply is requested with the reasoning effort one step lower
  (high, medium, low); the configured effort returns after the next tool call. The same rule for every model;
  the turns affected carry `reasoning_effort` in the trace.
- **Text without a tool call:** the solver is reminded each time. After three in a row the working phase ends and
  the solver gets the hand-in replies (`SOLVER_WRAPUP_TURNS`); the stop reason is `no_tool_calls` and
  `wrapup_reason` records it. Before, two such replies ended the attempt with no hand-in.
- Checked with a scripted model against a real pod (cut-off, empty, tool call, three text replies, hand-in).

## Changes of 2026-12-04 (v1.5: full output on request; do not pool with earlier attempts without noting it)

- The bash tool takes an optional `full_output` flag. With it, the solver sees up to `SOLVER_FULL_OUTPUT_MAX_CHARS`
  (60,000) characters of stdout instead of the last `SOLVER_STDOUT_MAX_CHARS` (6,000), and that result is never
  shortened in the re-sent history. The solver decides per command; the budget paragraph says so. Set
  `SOLVER_FULL_OUTPUT_MAX_CHARS=0` to reproduce the v1.4 harness exactly.
- Why: Ergo authoring with the 6,000-character tail read files in hundreds of small slices (KINTEX-PCIE-TX0: 215
  turns, $7.23); with full output the same task took 37 turns and $0.46. Solvers face the same cost on large boards.
- Attempts started before this change (all 12-04 night Kimi, Muse and DeepSeek runs) used v1.4.
- Same day, later: a result whose stdout was cut now says so on its first line, with the total length and how to ask for all of it. DeepSeek V4 Pro read the option in its budget paragraph but never used it in six attempts (one had 6 cut outputs); its first three tasks (Nano, PCIe-1, Cynthion) are rerun with the note.

## Known limits of v1

- A provider outage that slows one reply past 900 s twice is counted as a solver failure
  (`reply_timeout`), not an error. `reply_timeouts` is stored per attempt so these can be audited.
- Tokens used by a reply that timed out are not counted (the provider reports usage only on completion).
- Input tokens are logged per attempt but are not budgeted.
- The generator and judge are not covered here; their calls retry on timeout and are capped only by
  `MAX_RUN_COST_USD`.
