"""Stage 3: multi-turn solver attempts (OpenRouter tool calling) inside isolated sandboxes.

Isolation contract: the solver pod only ever receives task_prompt.md + workspace/. When the attempt ends the
workspace is pulled out, the solver pod is deleted, and grading happens in a *different, fresh* pod that receives
the oracle + the declared submission files only.

Failure definition v1 (full text: docs/FAILURE_DEFINITION.md). An attempt ENDS for exactly one of these reasons,
recorded as attempt["stop_reason"]:
  submitted        the solver called submit
  turn_limit       MAX_SOLVER_TURNS replies used
  token_budget     SOLVER_TOKEN_BUDGET output tokens used (thinking included)
  no_tool_calls    three replies in a row without a tool call
  reply_timeout    a second reply exceeded SOLVER_REPLY_TIMEOUT_S (the first one only costs a turn)
  attempt_timeout  SOLVER_ATTEMPT_TIMEOUT_S of wall clock used
  cost_limit       SOLVER_ATTEMPT_MAX_USD of model spend used by this attempt (0 = no cap). No hand-in turns: the
                   workspace is graded exactly as it stood when the cap was reached (a passing state counts as a pass)
In EVERY one of these cases the workspace is pulled and graded as it stands: the attempt passes iff the grader passes
it. Running out of budget is therefore a solver FAILURE (unless the files already pass), never an infrastructure
error. Only faults outside the model's control (OpenRouter/HTTP errors after retries, pod or grader-pod faults) set
attempt["error"]; those attempts are excluded from the pass rate.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor

from .errors import ReplyTimeout
from .gates import grade
from .sandbox_client import SandboxError

# Version of the solver instructions (prompts/solver_system.md + budget_text and the harness messages below). Stored
# with every attempt; pass rates from different versions must not be pooled. v1: original. v2 (2026-11-21): adds the
# generic "complete first attempt early" hint.
SOLVER_PROMPT_VERSION = 6

WORKSPACE_DIR = "workspace"
SOLVER_TEMPERATURE = 0.8
REASONING_EFFORTS_HIGH_TO_LOW = ["max", "high", "medium", "low"]
LOWEST_REASONING_EFFORT = "low"
MAX_REPLY_TIMEOUTS = 2                    # the second reply timeout ends the attempt
MAX_REPLIES_WITHOUT_TOOL_CALL = 3         # the third text-only reply in a row ends the working phase
REPEATED_CALL_NUDGE_COUNT = 3             # identical call + result this many times in a row -> one nudge
TURNS_LEFT_REMINDER = 5
TOKEN_REMINDER_FRACTION = 0.8
TOKEN_REMINDER_KEY = "tok"                # marks the token reminder as sent, in the set of nudges already given
CHECKSUM_TIMEOUT_S = 20
COLLECT_TIMEOUT_S = 60
SOLVER_FILE_MAX_CHARS = 60000
FAILED_CHECKS_KEPT = 8
GRADER_ERRORS_KEPT = 3
FAILURE_TEXT_CHARS = 2500
ORACLE_OUTPUT_TAIL_CHARS = 600
FINAL_GRADE_ATTEMPTS = 3                  # a grade with no result is retried on fresh pods before the attempt is void
GRADER_NOISE_MARK = "Debug:"              # KiCad debug lines; dropped so the failure text keeps the real error
SOLVED_WITHIN_TURNS = (15, 30, 60)        # "would it have passed with this many turns" milestones
# Graders raise errors starting with this when the grade itself could not run (simulator time-out under pod load,
# a killed process): the attempt is void and rerun, not a failure of the submission.
GRADER_INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"
SNAPSHOT_DIR = "_snap"
FINAL_OUTPUT_DIR = "_out"
COLLECT_SCRIPT_NAME = "_collect.py"

# History shortening (failure definition v1.4)
TRIM_MIN_EXCESS_CHARS = 200               # outputs only a little over the kept length are not worth shortening
SHORTENED_OUTPUT = ("[earlier output shortened by the harness: {total_chars:,} characters, first and last part kept]\n"
                    "{head}\n[...]\n{tail}")

# --- messages the harness sends to the solver (part of SOLVER_PROMPT_VERSION: change only with a version bump) ---
HAND_IN_START = ("Your budget is used up. You have {wrapup_turns} final replies for one purpose only: write your best "
                 "current result into the deliverable now, even if it is incomplete or imperfect. Partial work is "
                 "graded for progress; an untouched deliverable shows none.")
NO_TOOL_CALL_HAND_IN_START = ("You have replied three times in a row without a tool call, so the working phase is "
                              "over. You have {wrapup_turns} final replies for one purpose only: use a tool call to "
                              "write your best current result into the deliverable now, even if it is incomplete or "
                              "imperfect.")
REPLY_TIMEOUT_NOTICE = ("Your last reply was not finished within {timeout_s} seconds and was discarded; it still used "
                        "one turn. Reply promptly with a tool call.")
REPLY_TIMEOUT_TRACE = "(no complete reply within {timeout_s} s — reply discarded)"
THINKING_CUTOFF_NOTICE = "Your previous reply hit the {reply_max_tokens:,}-token thinking limit before emitting a tool call."
EMPTY_REPLY_NOTICE = "Your previous reply was empty."
ACT_NOW_SUFFIX = " Keep reasoning brief and emit a tool call immediately."
THINKING_CUTOFF_TRACE = "(reply cut off: the per-reply token limit was used up by thinking)"
EMPTY_REPLY_TRACE = "(empty reply: no text and no tool call)"
EMPTY_ASSISTANT_PLACEHOLDER = "(no output)"       # some providers reject an empty assistant message
NO_TOOL_CALL_IN_HAND_IN = "No tool call again. Use a tool call to write the deliverable."
NO_TOOL_CALL_NUDGE = ("Your reply contained no tool call. Nothing happens in the workspace unless you call a tool: use "
                      "the tools now, and call submit when the workspace is final.")
REPEATED_CALL_NUDGE = ("You have made the same tool call three times and got the same result each time. Repeating it "
                       "will not help; change your approach.")
BUDGET_REMINDER = ("Budget reminder: {turns_left} turns and about {tokens_left:,} output tokens are left. Make sure the "
                   "deliverable is in its best known state.")
# Pods were evicted mid-run when a solver kept many 30-60 MB board copies in /tmp (Kimi, 12-03); every solver is
# told the same limits (deploy/overlays/local/kustomization.yaml).
DISK_LIMIT_TEXT = (" Disk is limited: /sandbox (which holds the workspace) at most 2 GB and /tmp at most 1 GB; going over "
                   "either wipes the container and every file in it, so keep few copies of large files and delete "
                   "scratch copies you no longer need.")
INVALID_ARGUMENTS_RESULT = "error: tool arguments were not valid JSON"
INVALID_ARGUMENTS_TOOL = "bad_json"

TOOLS = [
    {"type": "function", "function": {"name": "bash", "description": "Run a shell command in the workspace directory (no network). Returns exit code, stdout, stderr.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "Create or overwrite a file (path relative to the workspace).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "submit", "description": "Declare the workspace final. Call once you have verified your solution.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": []}}},
]
WORKSPACE_TOOLS = ("bash", "write_file")      # the tools that change the workspace (replayed on resume)
FULL_OUTPUT_ARGUMENT = "full_output"          # bash argument: the solver asks for one command's output in full
FULL_OUTPUT_MARK = "(full output, kept whole in the history)"
# Told on the first line of a result whose stdout was cut, so the option is found when it is needed (12-04: DeepSeek
# read the option in its budget paragraph but never used it over six attempts while 6 outputs in one were cut).
CUT_NOTE = ("[stdout cut to its last {shown_chars:,} of {total_chars:,} characters; add {argument}=true to the bash call "
            "to see up to {full_chars:,}]")
FULL_OUTPUT_DESCRIPTION = ("Set true to see up to {full_chars:,} characters of stdout (default: the last {tail_chars:,}) "
                           "and keep this output whole in the conversation history. Use it to read a whole file once "
                           "instead of in slices; it adds that much to every later turn's context.")


def solver_tools(cfg):
    """The tool list sent to the solver: bash offers full_output when SOLVER_FULL_OUTPUT_MAX_CHARS is above 0."""
    if cfg.SOLVER_FULL_OUTPUT_MAX_CHARS <= 0:
        return TOOLS
    bash_tool = json.loads(json.dumps(TOOLS[0]))
    description = FULL_OUTPUT_DESCRIPTION.format(full_chars=cfg.SOLVER_FULL_OUTPUT_MAX_CHARS,
                                                 tail_chars=cfg.SOLVER_STDOUT_MAX_CHARS)
    bash_tool["function"]["parameters"]["properties"][FULL_OUTPUT_ARGUMENT] = {"type": "boolean", "description": description}
    return [bash_tool] + TOOLS[1:]


def budget_text(cfg):
    """The budget paragraph appended to the solver's system prompt."""
    text = (f"\n\nBudget for this attempt: at most {cfg.MAX_SOLVER_TURNS} replies (turns) and "
            f"{cfg.SOLVER_TOKEN_BUDGET:,} output tokens in total, thinking included; at most "
            f"{cfg.SOLVER_REPLY_MAX_TOKENS:,} output tokens per reply. A shell command is killed after "
            f"{cfg.SOLVER_CMD_TIMEOUT_S} s. When the budget runs out the workspace is graded exactly as it "
            "stands, so keep the deliverable in its best known state and call submit when it is final.")
    text += DISK_LIMIT_TEXT
    if cfg.SOLVER_WRAPUP_TURNS:
        text += f" After the budget you get {cfg.SOLVER_WRAPUP_TURNS} extra replies only to write down your current result."
    if cfg.SOLVER_HISTORY_FULL_TURNS > 0:
        text += (f" To keep the conversation short, the output of commands older than about "
                 f"{cfg.SOLVER_HISTORY_FULL_TURNS} turns is cut to its first and last part; run a command again if "
                 "you need its full output.")
    if cfg.SOLVER_FULL_OUTPUT_MAX_CHARS > 0:
        text += (f" A bash call with {FULL_OUTPUT_ARGUMENT}=true shows up to {cfg.SOLVER_FULL_OUTPUT_MAX_CHARS:,} "
                 "characters of stdout and is never cut from the history.")
    return text


def history_view(messages, cfg):
    """What is sent to the model this turn; the transcript itself is never changed (failure definition v1.4).
    Command output of the newest SOLVER_HISTORY_FULL_TURNS turns goes out in full. Output of older turns is cut to
    its first and last part; the model's own commands and scripts are always kept. The cut moves in steps of
    SOLVER_HISTORY_TRIM_BATCH turns, so between steps the start of the conversation is byte-identical and a
    provider's prompt cache can be reused."""
    first_full_message_index = _first_untrimmed_message_index(messages, cfg)
    if first_full_message_index is None:
        return messages
    keep_chars = cfg.SOLVER_HISTORY_KEEP_CHARS
    view = []
    for index, message in enumerate(messages):
        output = message.get("content") or ""
        if (index < first_full_message_index and message["role"] == "tool" and not _is_kept_whole(output)
                and len(output) > keep_chars + TRIM_MIN_EXCESS_CHARS):
            message = dict(message, content=_shorten(output, keep_chars))
        view.append(message)
    return view


def _first_untrimmed_message_index(messages, cfg):
    """Index of the first assistant message whose following tool output is still sent in full; None = trim nothing."""
    full_turns, trim_batch = cfg.SOLVER_HISTORY_FULL_TURNS, max(1, cfg.SOLVER_HISTORY_TRIM_BATCH)
    assistant_indexes = [index for index, message in enumerate(messages) if message["role"] == "assistant"]
    trimmed_turns = (len(assistant_indexes) - full_turns) // trim_batch * trim_batch if full_turns > 0 else 0
    return assistant_indexes[trimmed_turns] if trimmed_turns > 0 else None


def _is_kept_whole(output):
    """True for a bash result the solver asked to see in full (its first line carries FULL_OUTPUT_MARK)."""
    return FULL_OUTPUT_MARK in output.split("\n", 1)[0]


def _shorten(output, keep_chars):
    head_chars = keep_chars // 3
    return SHORTENED_OUTPUT.format(total_chars=len(output), head=output[:head_chars],
                                   tail=output[-(keep_chars - head_chars):])


def run_tool(sandbox, name, arguments, cfg):
    """Execute one solver tool call in the solver pod and return the text result shown to the model."""
    if name == "bash":
        wants_full_output = arguments.get(FULL_OUTPUT_ARGUMENT) in (True, "true")
        return _run_bash(sandbox, str(arguments.get("command", "")), cfg, wants_full_output)
    if name == "write_file":
        path = str(arguments.get("path", "")).lstrip("/")
        if not path or ".." in path.split("/"):
            return "error: invalid path"
        sandbox.push({path: str(arguments.get("content", ""))}, WORKSPACE_DIR)
        return f"wrote {path}"
    return f"error: unknown tool {name}"


def _run_bash(sandbox, command, cfg, wants_full_output=False):
    """Run one command in the workspace; the result shows the tail of stdout and stderr (all of stdout, up to
    SOLVER_FULL_OUTPUT_MAX_CHARS, when the solver asked for full output and the option is on)."""
    is_full = wants_full_output and cfg.SOLVER_FULL_OUTPUT_MAX_CHARS > 0
    stdout_chars = cfg.SOLVER_FULL_OUTPUT_MAX_CHARS if is_full else cfg.SOLVER_STDOUT_MAX_CHARS
    result = sandbox.exec(command, cwd=WORKSPACE_DIR, timeout=cfg.SOLVER_CMD_TIMEOUT_S)
    text = f"exit_code={result['exit_code']}" + (" (timed out)" if result["timed_out"] else "")
    text += " " + FULL_OUTPUT_MARK if is_full else ""
    if cfg.SOLVER_FULL_OUTPUT_MAX_CHARS > 0 and len(result["stdout"]) > stdout_chars and not is_full:
        text += "\n" + CUT_NOTE.format(shown_chars=stdout_chars, total_chars=len(result["stdout"]),
                                       argument=FULL_OUTPUT_ARGUMENT, full_chars=cfg.SOLVER_FULL_OUTPUT_MAX_CHARS)
    if result["stdout"]:
        text += "\n--- stdout ---\n" + result["stdout"][-stdout_chars:]
    if result["stderr"]:
        text += "\n--- stderr ---\n" + result["stderr"][-cfg.SOLVER_STDERR_MAX_CHARS:]
    return text


# Runs inside the pod. Copies the deliverables, and for the final "_out" directory also up to 80 of the solver's own
# small files (its scripts), into a side directory, skipping large or binary field dumps.
COLLECT_SCRIPT = r"""
import os, shutil, sys
keep, out, n = set(sys.argv[2:]), sys.argv[1], 0
for d, _, fs in os.walk('.'):
    for f in sorted(fs):
        p = os.path.join(d, f)[2:]
        small = os.path.getsize(p) < 200000 and not f.endswith(('.h5', '.vtr', '.vtp', '.vtk', '.bin', '.pyc'))
        if p in keep or (out.endswith('_out') and small and n < 80):
            dst = os.path.join(out, p)
            os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
            shutil.copy(p, dst)
            n += p not in keep
"""


def _quoted_paths(paths):
    return " ".join("'" + path.replace("'", "") + "'" for path in paths)


def collect_files(sandbox, submission_files, dest):
    """Copy the deliverable files (and, for dest '_out', the solver's own small text files such as its scripts) out
    of the workspace into a side directory and pull only that. A simulation workspace can hold hundreds of MB of
    field dumps, so the workspace itself is never downloaded."""
    sandbox.push({COLLECT_SCRIPT_NAME: COLLECT_SCRIPT}, "")
    sandbox.exec(f"rm -rf ../{dest}; mkdir -p ../{dest}; python3 ../{COLLECT_SCRIPT_NAME} ../{dest} "
                 f"{_quoted_paths(submission_files)}", cwd=WORKSPACE_DIR, timeout=COLLECT_TIMEOUT_S)
    return sandbox.pull(dest)


# --- progress curve ------------------------------------------------------------------------------------------------

PROGRESS_BUDGET_S = 600     # total grading time for the progress curve; slow graders get fewer snapshots
MAX_PROGRESS_SNAPSHOTS = 12


def grade_progress(grading_sandbox, bundle, cfg, snapshots, final_grade, final_grade_seconds=None):
    """Deterministic progress curve: grade up to 12 evenly spaced workspace snapshots with the task's own grader (in
    the grading pod, after the solver pod is gone; never shown to the solver, never part of pass/fail).
    Returns (curve, label). Label rule:
      no_candidate  no snapshot ever differed from the starter
      converging    best score in the last third of the snapshots > best score in the first third
      regressing    final score < best score seen earlier
      stuck         otherwise (a candidate exists, score did not improve)
    score = checks passed / most checks reported by any snapshot (graders stop early on broken files)."""
    if not snapshots:
        return [], "no_candidate"
    curve = [_grade_snapshot(grading_sandbox, bundle, cfg, turn, files)
             for turn, files in _pick_snapshots(snapshots, final_grade_seconds)]
    most_checks = max([point["n"] for point in curve] + [len((final_grade or {}).get("checks", [])), 1])
    for point in curve:
        point["score"] = round(point["ok"] / most_checks, 4)
    return curve, _progress_label(curve)


def _pick_snapshots(snapshots, final_grade_seconds):
    """Evenly spaced snapshots, always including the last. A grader that takes minutes (e.g. Analog Design Bench:
    5-15 min each) would spend hours on 12 snapshots, so the count is cut to fit PROGRESS_BUDGET_S, estimating each
    grade's time from the final one."""
    if final_grade_seconds:
        most = max(1, min(MAX_PROGRESS_SNAPSHOTS, int(PROGRESS_BUDGET_S // max(final_grade_seconds, 1))))
    else:
        most = MAX_PROGRESS_SNAPSHOTS
    stride = max(1, -(-len(snapshots) // most))          # ceiling division
    picked = snapshots[::stride]
    if snapshots[-1] not in picked:
        picked = picked + [snapshots[-1]]
    return picked[-most:] if len(picked) > most else picked


def _grade_snapshot(grading_sandbox, bundle, cfg, turn, files):
    snapshot_grade = grade(grading_sandbox, bundle, bundle.submission(files), f"snap{turn}", cfg.GRADE_TIMEOUT_S)["grade"] or {}
    checks = snapshot_grade.get("checks", [])
    failing_values = {check["name"]: check["value"] for check in checks
                      if isinstance(check.get("value"), (int, float)) and not check.get("passed")}
    return {"turn": turn, "passed": bool(snapshot_grade.get("passed")),
            "ok": sum(bool(check.get("passed")) for check in checks), "n": len(checks), "values": failing_values}


def _progress_label(curve):
    scores = [point["score"] for point in curve]
    third = max(1, len(scores) // 3)
    if len(scores) > 1 and max(scores[-third:]) > max(scores[:third]):
        label = "converging"
    elif scores[-1] < max(scores):
        label = "regressing"
    else:
        label = "stuck"
    if curve[-1]["passed"] and len(scores) == 1:
        label = "converging"
    return label


# --- one solver attempt --------------------------------------------------------------------------------------------

def has_usable_grade(grade_result):
    """A grade that says something about the design: present and not an infrastructure error."""
    return grade_result is not None and not is_infrastructure_void(grade_result)


def grader_output_tail(raw):
    """The end of the grader's output without KiCad debug lines, with its exit code and time-out flag."""
    lines = [line for line in (raw.get("stdout", "") + raw.get("stderr", "")).splitlines()
             if line.strip() and GRADER_NOISE_MARK not in line]
    return (f"exit={raw.get('exit_code')} timed_out={raw.get('timed_out')} seconds={raw.get('seconds')}: "
            + "\n".join(lines)[-ORACLE_OUTPUT_TAIL_CHARS:])


def is_infrastructure_void(grade):
    """True when the grader reported that it could not run (its errors carry GRADER_INFRASTRUCTURE_MARK)."""
    if not grade or not grade.get("oracle_exception"):
        return False
    return any(GRADER_INFRASTRUCTURE_MARK in str(error) for error in grade.get("errors", []))


def rollout(pool, llm, bundle, cfg, system, model, idx, on_turn=None, prior=None):
    """One solver attempt -> {"idx","passed","reward","turns","failure","grade","trace","transcript", ...}.
    `trace` is the human-readable log: per turn the model's reasoning, message, tool calls and results.
    `on_turn(attempt)` is called after every turn so the trace can be persisted while the attempt runs.

    Resume: every turn end stores a checkpoint (message count + counters) and the transcript, which on_turn
    persists. Given `prior` (a saved attempt): one that ended properly is returned unchanged; one that was cut off
    (process killed, outage, infra error) is continued from its last checkpoint. The pod is gone, so the workspace
    is rebuilt by re-running the logged tool calls in a fresh pod, while the model is shown the ORIGINAL results.
    Limits: commands that are random or depend on timing (background jobs) may rebuild slightly different files;
    `resumed_at_turn` marks such attempts so they can be audited."""
    if prior and prior.get("stop_reason") and not prior.get("error") and not prior.get("live"):
        return prior
    return SolverAttempt(pool, llm, bundle, cfg, system, model, idx, on_turn, prior).run()


def new_attempt_record(idx, model):
    """The attempt record saved to rollouts/<step>_<idx>.json (keys are part of the on-disk format)."""
    return {"idx": idx, "model": model, "passed": False, "reward": 0.0, "turns": 0, "failure": None, "grade": None,
            "trace": [], "live": True, "cost_usd": 0.0, "tokens_in": 0, "tokens_cached": 0, "tokens_out": 0,
            "stop_reason": None, "reply_timeouts": 0, "prompt_version": SOLVER_PROMPT_VERSION, "label": None,
            "final_files": None, "solver_files": None, "progress": [], "progress_label": None, "solved_within": {},
            "wrapup_from_turn": None}


class SolverAttempt:
    """State of one attempt while it runs: the record being built, the conversation, the budget caps, and the
    counters that drive the harness's nudges."""

    def __init__(self, pool, llm, bundle, cfg, system, model, idx, on_turn, prior):
        self.pool, self.llm, self.bundle, self.cfg, self.model, self.on_turn = pool, llm, bundle, cfg, model, on_turn
        self.record = new_attempt_record(idx, model)
        self.started_at = time.time()
        self.is_untouched = True                  # deliverable still equal to the starter files
        self.checkpoint = (prior or {}).get("checkpoint") if (prior or {}).get("transcript") else None
        self.prior = prior
        if self.checkpoint:
            self._restore_counters()
        self.messages = self._initial_messages(system)
        self.record["transcript"] = self.messages   # same list object: persisted live by on_turn, needed to resume
        self.replies_without_tool_call = 0
        self.call_history = []                      # (tool, arguments, result) of every call, in order
        self.nudges_given = set()                   # repeated calls already nudged about, and TOKEN_REMINDER_KEY
        self.reasoning_effort = cfg.SOLVER_REASONING  # one step lower after an empty reply, restored after a tool call
        self.turn_cap, self.output_token_cap = cfg.MAX_SOLVER_TURNS, cfg.SOLVER_TOKEN_BUDGET
        self.hand_in = None                         # (stop reason, turn it started at) once the hand-in replies began
        self.submission_files = bundle.meta["submission_files"]
        self.snapshots = []                         # (turn, files) whenever the deliverable changed
        self.deliverable_checksum = None

    def run(self):
        try:
            with self.pool.claim() as sandbox:
                self.sandbox = sandbox
                self._prepare_workspace()
                while self.record["stop_reason"] is None:
                    self._play_turn()
                final_files = collect_files(sandbox, self.submission_files, FINAL_OUTPUT_DIR)
            self._keep_final_files(final_files)
            self._grade_final_files()
        except Exception as e:      # infra/LLM error: recorded, never counted as a solver pass
            self.record["failure"] = f"rollout_error: {type(e).__name__}: {e}"
            self.record["error"] = True
        return self._finalized_record()

    # --- setup ---

    def _restore_counters(self):
        prior, checkpoint = self.prior, self.checkpoint
        self.record.update({key: prior[key] for key in ("reply_timeouts",) if key in prior})
        self.record.update(turns=checkpoint["turns"], cost_usd=checkpoint["cost_usd"],
                           tokens_in=checkpoint["tokens_in"], tokens_out=checkpoint["tokens_out"],
                           trace=prior["trace"][:checkpoint["turns"]], resumed_at_turn=checkpoint["turns"],
                           wrapup_from_turn=checkpoint.get("wrapup_from_turn"))

    def _initial_messages(self, system):
        if self.checkpoint:
            return self.prior["transcript"][:self.checkpoint["n_msgs"]]
        bundle = self.bundle
        task_message = (bundle.files["task_prompt.md"] + "\n\nThe workspace files are in the current directory: "
                        + ", ".join(sorted(bundle.workspace)) + ". Files you must deliver: "
                        + ", ".join(bundle.meta["submission_files"]) + ".")
        return [{"role": "system", "content": system + budget_text(self.cfg)},
                {"role": "user", "content": task_message}]

    def _prepare_workspace(self):
        """Upload the starter files; on resume, rebuild the workspace and the budget state from the checkpoint."""
        self.sandbox.push(self.bundle.workspace, WORKSPACE_DIR)
        if self.checkpoint:
            self._replay_logged_tool_calls()
            self._restore_hand_in_state()
        self.deliverable_checksum = self._checksum_deliverables()

    def _replay_logged_tool_calls(self):
        """Re-run the workspace-changing tool calls of the saved turns; their output is discarded."""
        for turn in self.record["trace"]:
            for call in turn.get("calls", []):
                if call["tool"] not in WORKSPACE_TOOLS:
                    continue
                try:
                    run_tool(self.sandbox, call["tool"], json.loads(call["args"] or "{}"), self.cfg)
                except json.JSONDecodeError:
                    pass

    def _restore_hand_in_state(self):
        hand_in_turn = self.checkpoint.get("wrapup_from_turn")
        if hand_in_turn is None:
            return
        fallback_reason = "turn_limit" if hand_in_turn >= self.cfg.MAX_SOLVER_TURNS else "token_budget"
        self.hand_in = (self.checkpoint.get("wrapup_reason") or fallback_reason, hand_in_turn)
        self.turn_cap = hand_in_turn + self.cfg.SOLVER_WRAPUP_TURNS
        self.output_token_cap = self.record["tokens_out"] + self.cfg.SOLVER_WRAPUP_TURNS * self.cfg.SOLVER_REPLY_MAX_TOKENS

    # --- one turn ---

    def _play_turn(self):
        """One model reply and its tool calls, or the end of the attempt."""
        if not self._budget_allows_another_turn():
            return
        if time.time() - self.started_at > self.cfg.SOLVER_ATTEMPT_TIMEOUT_S:
            self.record["stop_reason"] = "attempt_timeout"
            return
        self.record["turns"] += 1
        trace_step = {"turn": self.record["turns"], "t": time.time(), "reasoning": "", "content": "", "calls": []}
        self.record["trace"].append(trace_step)
        try:
            reply = self._ask_model()
        except ReplyTimeout:
            self._handle_reply_timeout(trace_step)
            return
        self._account_for_reply(reply, trace_step)
        tool_calls = reply.get("tool_calls") or []
        if not tool_calls and not (reply.get("content") or "").strip():
            self._handle_empty_reply(reply, trace_step)
        elif not tool_calls:
            self._handle_text_only_reply()
        else:
            self._run_tool_calls(tool_calls, trace_step)

    def _budget_allows_another_turn(self):
        """Check the turn, token and cost caps. A spent turn or token budget starts the hand-in replies (once);
        any later cap, or the cost cap, ends the attempt with the original reason."""
        reason = self._exhausted_budget()
        if not reason:
            return True
        if self.hand_in is None and self.cfg.SOLVER_WRAPUP_TURNS > 0 and reason != "cost_limit":
            # Hand-in turns (failure definition v1.1): the budget is spent, the stop reason is fixed, but the solver
            # gets a few replies to write down whatever it has, so a failure shows how far it got.
            self._start_hand_in(reason, HAND_IN_START)
            return True
        self.record["stop_reason"] = self.hand_in[0] if self.hand_in else reason
        return False

    def _exhausted_budget(self):
        record, cfg = self.record, self.cfg
        if record["turns"] >= self.turn_cap:
            return "turn_limit"
        if record["tokens_out"] >= self.output_token_cap:
            return "token_budget"
        cost_cap_on = self.hand_in is None and cfg.SOLVER_ATTEMPT_MAX_USD > 0
        if cost_cap_on and (record.get("cost_usd") or 0) >= cfg.SOLVER_ATTEMPT_MAX_USD:
            return "cost_limit"
        return None

    def _start_hand_in(self, reason, notice_template):
        cfg, record = self.cfg, self.record
        self.hand_in = (reason, record["turns"])
        record["wrapup_from_turn"], record["wrapup_reason"] = record["turns"], reason
        self.turn_cap = record["turns"] + cfg.SOLVER_WRAPUP_TURNS
        self.output_token_cap = record["tokens_out"] + cfg.SOLVER_WRAPUP_TURNS * cfg.SOLVER_REPLY_MAX_TOKENS
        self.messages.append({"role": "user", "content": notice_template.format(wrapup_turns=cfg.SOLVER_WRAPUP_TURNS)})

    def _ask_model(self):
        cfg = self.cfg
        providers = [provider.strip() for provider in cfg.SOLVER_PROVIDER.split(",") if provider.strip()]
        max_price = [float(price) for price in cfg.SOLVER_MAX_PRICE.split(",")] if cfg.SOLVER_MAX_PRICE.strip() else None
        return self.llm.chat(self.model, history_view(self.messages, cfg), tools=solver_tools(cfg), temperature=SOLVER_TEMPERATURE,
                             max_tokens=cfg.SOLVER_REPLY_MAX_TOKENS, tag="solver", reasoning=self.reasoning_effort,
                             deadline=cfg.SOLVER_REPLY_TIMEOUT_S, retry_timeouts=False, allow_empty=True,
                             provider=providers, max_price=max_price)

    def _handle_reply_timeout(self, trace_step):
        """The first timed-out reply costs its turn; the second ends the attempt."""
        timeout_s = self.cfg.SOLVER_REPLY_TIMEOUT_S
        self.record["reply_timeouts"] += 1
        trace_step["content"] = REPLY_TIMEOUT_TRACE.format(timeout_s=timeout_s)
        if self.record["reply_timeouts"] >= MAX_REPLY_TIMEOUTS:
            self.record["stop_reason"] = "reply_timeout"
        else:
            self.messages.append({"role": "user", "content": REPLY_TIMEOUT_NOTICE.format(timeout_s=timeout_s)})
        self._save_checkpoint()

    def _account_for_reply(self, reply, trace_step):
        """Add the reply's cost and tokens to the attempt, note its host, and append it to the conversation."""
        record = self.record
        record["cost_usd"] = round(record["cost_usd"] + reply.get("_cost", 0.0), 5)
        record["tokens_in"] += reply.get("_tokens_in", 0)
        record["tokens_cached"] += reply.get("_tokens_cached", 0)
        replies_by_host = record.setdefault("providers", {})
        host = reply.get("_provider") or "?"
        replies_by_host[host] = replies_by_host.get(host, 0) + 1
        record["tokens_out"] += reply.get("_tokens_out", 0)
        trace_step.update(reasoning=reply.get("_reasoning") or "", content=reply.get("content") or "")
        tool_calls = reply.get("tool_calls") or []
        self.messages.append({"role": "assistant", "content": reply.get("content") or "",
                              **({"tool_calls": tool_calls} if tool_calls else {})})
        if self.reasoning_effort != self.cfg.SOLVER_REASONING:
            trace_step["reasoning_effort"] = self.reasoning_effort

    def _handle_empty_reply(self, reply, trace_step):
        """No text and no tool call. With finish_reason "length" the whole per-reply allowance went to thinking.
        Either way this is a pacing slip, not "the model stopped working": it costs the turn and the tokens, the
        solver is told, and the attempt goes on until the turn or token budget ends (hand-in replies included). To
        make the next reply more likely to act, it is asked for with the reasoning effort one step lower; the
        configured effort returns after a tool call."""
        record = self.record
        hit_thinking_limit = reply.get("_finish") == "length"
        counter = "thinking_cutoffs" if hit_thinking_limit else "empty_replies"
        record[counter] = record.get(counter, 0) + 1
        trace_step["content"] = THINKING_CUTOFF_TRACE if hit_thinking_limit else EMPTY_REPLY_TRACE
        self.messages[-1]["content"] = EMPTY_ASSISTANT_PLACEHOLDER
        self._lower_reasoning_effort()
        notice = (THINKING_CUTOFF_NOTICE.format(reply_max_tokens=self.cfg.SOLVER_REPLY_MAX_TOKENS)
                  if hit_thinking_limit else EMPTY_REPLY_NOTICE)
        self.messages.append({"role": "user", "content": notice + ACT_NOW_SUFFIX})
        self._save_checkpoint()

    def _lower_reasoning_effort(self):
        effort = self.reasoning_effort
        if effort in REASONING_EFFORTS_HIGH_TO_LOW and effort != LOWEST_REASONING_EFFORT:
            self.reasoning_effort = REASONING_EFFORTS_HIGH_TO_LOW[REASONING_EFFORTS_HIGH_TO_LOW.index(effort) + 1]

    def _handle_text_only_reply(self):
        """Text without a tool call. Three in a row end the work phase; the solver then still gets the hand-in
        replies, so that whatever it has is written down before grading. The checkpoint is saved before the nudge
        is added, so a resumed attempt re-sends it."""
        self._save_checkpoint()
        self.replies_without_tool_call += 1
        if self.hand_in is not None:            # already in the hand-in replies: the turn is used up
            self.messages.append({"role": "user", "content": NO_TOOL_CALL_IN_HAND_IN})
            return
        if self.replies_without_tool_call < MAX_REPLIES_WITHOUT_TOOL_CALL:
            self.messages.append({"role": "user", "content": NO_TOOL_CALL_NUDGE})
            return
        if self.cfg.SOLVER_WRAPUP_TURNS > 0:
            self._start_hand_in("no_tool_calls", NO_TOOL_CALL_HAND_IN_START)
            return
        self.record["stop_reason"] = "no_tool_calls"

    def _run_tool_calls(self, tool_calls, trace_step):
        """Execute the reply's tool calls, add any harness reminders, snapshot a changed deliverable."""
        self.reasoning_effort = self.cfg.SOLVER_REASONING
        self.replies_without_tool_call = 0
        for tool_call in tool_calls:
            self._run_tool_call(tool_call, trace_step)
        reminders = self._reminders()
        if reminders and self.record["stop_reason"] is None:
            self.messages.append({"role": "user", "content": " ".join(reminders)})
        self._snapshot_if_deliverable_changed()
        self._save_checkpoint()

    def _run_tool_call(self, tool_call, trace_step):
        name = tool_call["function"]["name"]
        arguments_text = tool_call["function"].get("arguments") or ""
        try:
            arguments = json.loads(arguments_text or "{}")
        except json.JSONDecodeError:
            arguments, name = {}, INVALID_ARGUMENTS_TOOL
        if name == "submit":
            self.record["stop_reason"], result = "submitted", "submitted"
        elif name == INVALID_ARGUMENTS_TOOL:
            result = INVALID_ARGUMENTS_RESULT
        else:
            result = run_tool(self.sandbox, name, arguments, self.cfg)
        self.messages.append({"role": "tool", "tool_call_id": tool_call["id"], "content": result})
        trace_step["calls"].append({"tool": name, "args": arguments_text, "result": result})
        self.call_history.append((name, arguments_text, result))

    def _reminders(self):
        """Harness notes for this turn: one nudge per repeated identical call, and the budget reminder (5 turns
        left, or once at 80 % of the output tokens)."""
        reminders = []
        recent_calls = self.call_history[-REPEATED_CALL_NUDGE_COUNT:]
        if (len(recent_calls) == REPEATED_CALL_NUDGE_COUNT and len(set(recent_calls)) == 1
                and recent_calls[-1] not in self.nudges_given):
            self.nudges_given.add(recent_calls[-1])     # one nudge per repeated call; the turn limit bounds the rest
            reminders.append(REPEATED_CALL_NUDGE)
        turns_left = self.cfg.MAX_SOLVER_TURNS - self.record["turns"]
        token_threshold_reached = (self.record["tokens_out"] >= TOKEN_REMINDER_FRACTION * self.cfg.SOLVER_TOKEN_BUDGET
                                   and TOKEN_REMINDER_KEY not in self.nudges_given)
        if turns_left == TURNS_LEFT_REMINDER or token_threshold_reached:
            if turns_left != TURNS_LEFT_REMINDER:
                self.nudges_given.add(TOKEN_REMINDER_KEY)
            tokens_left = max(0, self.cfg.SOLVER_TOKEN_BUDGET - self.record["tokens_out"])
            reminders.append(BUDGET_REMINDER.format(turns_left=turns_left, tokens_left=tokens_left))
        return reminders

    def _checksum_deliverables(self):
        command = "md5sum " + _quoted_paths(self.submission_files) + " 2>&1"
        return self.sandbox.exec(command, cwd=WORKSPACE_DIR, timeout=CHECKSUM_TIMEOUT_S)["stdout"]

    def _snapshot_if_deliverable_changed(self):
        checksum = self._checksum_deliverables()
        if checksum != self.deliverable_checksum:
            self.deliverable_checksum = checksum
            self.snapshots.append((self.record["turns"], collect_files(self.sandbox, self.submission_files, SNAPSHOT_DIR)))

    def _save_checkpoint(self):
        """End of a turn: the messages are consistent here, so this is a resume point."""
        record = self.record
        record["checkpoint"] = {"n_msgs": len(self.messages), "turns": record["turns"], "cost_usd": record["cost_usd"],
                                "tokens_in": record["tokens_in"], "tokens_out": record["tokens_out"],
                                "wrapup_from_turn": record["wrapup_from_turn"],
                                "wrapup_reason": record.get("wrapup_reason")}
        if self.on_turn:
            self.on_turn(record)

    # --- after the solver pod is gone ---

    def _keep_final_files(self, final_files):
        """Keep what was handed in, plus the solver's own small files (scripts), for inspection afterwards."""
        bundle, record = self.bundle, self.record
        record["final_files"] = {path: final_files[path] for path in self.submission_files if path in final_files}
        record["solver_files"] = {path: text[:SOLVER_FILE_MAX_CHARS] for path, text in final_files.items()
                                  if path not in bundle.workspace and path not in self.submission_files}
        self.is_untouched = all(record["final_files"].get(path) == bundle.workspace.get(path)
                                for path in self.submission_files)

    def _grade_final_files(self):
        """Grade in a fresh pod that never ran solver code, then derive pass/fail, the progress curve and the
        solved-within-N-turns milestones."""
        record, cfg = self.record, self.cfg
        for grade_attempt in range(1, FINAL_GRADE_ATTEMPTS + 1):
            with self.pool.claim() as grading_sandbox:
                final = grade(grading_sandbox, self.bundle, self.bundle.submission(record["final_files"]),
                              f"final{grade_attempt}", cfg.GRADE_TIMEOUT_S)
                if has_usable_grade(final["grade"]) or grade_attempt == FINAL_GRADE_ATTEMPTS:
                    break
            record.setdefault("final_grade_retries", []).append(grader_output_tail(final["raw"]))
        record["grade"] = final["grade"]
        self._record_progress(final)
        self._record_solved_within(final["grade"])
        self._record_outcome(final)

    def _record_progress(self, final):
        """Grade the in-between snapshots for the progress curve. It is never part of pass/fail, so a sandbox lost
        here (a half-routed board can need far more memory than the final one) leaves the curve empty, not the run void."""
        record = self.record
        final_seconds = (final.get("raw") or {}).get("seconds")
        try:
            with self.pool.claim() as grading_sandbox:
                record["progress"], record["progress_label"] = grade_progress(
                    grading_sandbox, self.bundle, self.cfg, self.snapshots, final["grade"], final_seconds)
        except SandboxError as e:
            record["progress_failure"] = f"{type(e).__name__}: {e}"

    def _record_solved_within(self, final_grade):
        record = self.record
        for turn_limit in SOLVED_WITHIN_TURNS:
            if record["turns"] <= turn_limit:
                solved = bool((final_grade or {}).get("passed"))
            else:
                points_by_then = [point for point in record["progress"] if point["turn"] <= turn_limit]
                solved = bool(points_by_then and points_by_then[-1]["passed"])
            record["solved_within"][str(turn_limit)] = solved

    def _record_outcome(self, final):
        record, final_grade = self.record, final["grade"]
        if final_grade is None:
            # A grader that prints no result (killed, pod lost, time-out) says nothing about the design.
            record["error"] = True       # excluded from the pass rate; a resume reruns it
            record["failure"] = (f"oracle produced no result on this submission after {FINAL_GRADE_ATTEMPTS} grades "
                                 "(grade void, rerun): " + grader_output_tail(final["raw"]))
            return
        if is_infrastructure_void(final_grade):
            record["error"] = True       # excluded from the pass rate; a resume reruns it
            record["failure"] = ("grader infrastructure error (grade void, rerun): "
                                 + json.dumps(final_grade.get("errors", [])[:GRADER_ERRORS_KEPT]))[:FAILURE_TEXT_CHARS]
            return
        record["passed"] = bool(final_grade.get("passed"))
        record["reward"] = float(final_grade.get("reward") or 0.0)
        if not record["passed"]:
            failed_checks = [check for check in final_grade.get("checks", []) if not check.get("passed")]
            record["failure"] = json.dumps({"failed_checks": failed_checks[:FAILED_CHECKS_KEPT],
                                            "errors": final_grade.get("errors", [])[:GRADER_ERRORS_KEPT],
                                            "stop_reason": record["stop_reason"]})[:FAILURE_TEXT_CHARS]

    def _finalized_record(self):
        """Coarse automatic label ("candidate_failed" attempts still need a human to name the engineering
        mistake), wall time, and the full transcript."""
        record = self.record
        if record.get("error"):
            record["label"] = "infra_error"
        elif record["passed"]:
            record["label"] = "pass"
        elif not record["final_files"] or self.is_untouched:
            record["label"] = "no_candidate"
        else:
            record["label"] = "candidate_failed"
        record["live"] = False
        record["seconds"] = round(time.time() - self.started_at, 1)
        record["transcript"] = self.messages
        return record


def probe(pool, llm, bundle, cfg, system, model, k, on_turn=None, prior=None):
    """k attempts in a small thread pool. `prior` = {idx: saved attempt} to keep or resume (see rollout)."""
    parallel_attempts = max(1, min(cfg.MAX_CONCURRENCY // 2, k))
    with ThreadPoolExecutor(max_workers=parallel_attempts) as executor:
        return list(executor.map(
            lambda idx: rollout(pool, llm, bundle, cfg, system, model, idx, on_turn, (prior or {}).get(idx)),
            range(k)))


def classify(pass_rate, cfg):
    """Band of a pass rate: too_easy, zero, golden (inside BAND_LO..BAND_HI) or easy."""
    if pass_rate >= 1.0:
        return "too_easy"
    if pass_rate <= 0.0:
        return "zero"            # needs the fairness re-audit before it may be called frontier_hard
    if cfg.BAND_LO <= pass_rate <= cfg.BAND_HI:
        return "golden"
    return "easy"                # solvable most of the time: some signal, low discrimination
