"""Show an outside-harness attempt (Codex CLI or Antigravity CLI) in the dashboard.

  python scripts/outside_run_to_dashboard.py OUT_DIR --title "TASK GROUP TITLE" [--step astra] [--follow]

OUT_DIR is an outside run's out/ folder (events.jsonl, limits_state.json, grade.json, start_epoch, pid; the
solver's work/ folder sits next to it). The attempt is written as an ordinary run folder under runs/ (run.json,
tasks/<id>/status.json, bundle/task_prompt.md, rollouts/<step>_0.json with a per-turn trace), so the dashboard
shows its turns without any change to how it reads runs. With --follow the folder is rewritten every few seconds
while the agent runs, so the turns appear live, and once more after the attempt has been graded.

It also reads the histories each CLI keeps on its own (a Claude Code session transcript, a Codex session rollout, an
agy conversation database), which scripts/import_outside_history.py uses for runs whose out/ folder has no events.
"""
import argparse, glob, json, os, re, shlex, sqlite3, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render_board
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS_DIR = os.path.join(PROJECT_ROOT, "runs")
AGY_CONVERSATIONS_DIR = os.path.expanduser("~/.gemini/antigravity-cli/conversations")
CLAUDE_PROJECTS_DIR = os.path.expanduser("~/.claude/projects")
CODEX_SESSIONS_DIR = os.path.expanduser("~/.codex/sessions")

# ---- files in an outside run's out/ folder and in the dashboard's run layout --------------------------------
EVENTS_FILE, LIMITS_STATE_FILE, LIMITS_FILE = "events.jsonl", "limits_state.json", "limits.json"
GRADE_FILE, START_EPOCH_FILE, PID_FILE, SOLVER_PROMPT_FILE = "grade.json", "start_epoch", "pid", "TASK.md"
BOARD_RENDER_DIR = "board_render"          # per-task folder the dashboard serves board images from
RUN_INFO_FILE, TASK_STATUS_FILE, PROMPT_FILE, META_FILE = "run.json", "status.json", "task_prompt.md", "meta.json"
RUN_ID_FORMAT = "%Y%m%d-%H%M%S"             # time.strftime format of the run folder's timestamp
RUN_ID_TEMPLATE = "{stamp}-outside-{tag}"   # matches the hand-copied outside runs already under runs/
TASK_ID_SUFFIX = "-t000"
RUN_MODE = "outside"
FINISHED_TASK_STATE, LIVE_TASK_STATE = "valid", "running"
SELF_STOP_REASON = "submitted"              # the agent ended on its own (no limit stopped it)
TEMP_FILE_PREFIX = ".outside-import-"
# Same convention as orchestrator/solver_runner.py: a grade whose errors carry this mark could not run, so it is void.
GRADER_INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"
INFRA_ERROR_LABEL = "infra_error"
LEAK_FILE = "LEAK.txt"                      # written by the watchdog when it stops the agent
WATCHDOG_STOP_PREFIX = "stopped by watchdog: "

# ---- follow mode -------------------------------------------------------------------------------------------
FOLLOW_INTERVAL_S = 5
GRADE_WAIT_S = 1800                         # the runner grades after the agent exits; KiCad grading takes minutes

# ---- harness log formats -----------------------------------------------------------------------------------
CODEX_FIRST_EVENT = "thread.started"
HARNESS_LABELS = {"codex": "Codex", "agy": "agy", "claude": "Claude Code"}   # as curation.json's entries name them
CLAUDE_FIRST_EVENT_TYPE = "system"          # Claude Code's stream-json starts with a system/init event
CLAUDE_HANDIN_EVENTS_FILE = "events_handin.jsonl"   # the hand-in session, when a turn/token limit stopped the main one
CLAUDE_NOTICE_SUBTYPE = "task_notification" # a background command finished
SHELL_WRAPPER_PATTERN = re.compile(r"^/bin/(?:ba|z)?sh -lc ")   # Codex runs every command through a login shell
LOGIN_SHELL_WORD_COUNT = 3                  # shell, "-lc", script
SHELL_TOOL = "bash"                        # the dashboard prints a bash call's "command" argument as plain text
AGY_STEP_USER_INPUT, AGY_STEP_REPLY, AGY_STEP_SYSTEM, AGY_STEP_TOOL = 14, 15, 101, 132
AGY_RUN_COMMAND_TOOL, AGY_COMMAND_ARG = "run_command", "CommandLine"
AGY_WRITE_FILE_TOOL, AGY_EDIT_FILE_TOOL = "write_file", "edit_file"
AGY_EDIT_SUMMARY_FORMAT = "# {path}\n--- replace ---\n{old}\n--- with ---\n{new}"
AGY_NOTICE_TOOL = "notice"                  # background-command notices agy inserts between replies
# protobuf field paths inside agy's step_payload blobs (decoded without a schema)
AGY_STEP_META, AGY_META_CREATED, AGY_TIMESTAMP_SECONDS = 5, 1, 1
AGY_REPLY, AGY_REPLY_TEXT, AGY_REPLY_THINKING, AGY_REPLY_CALL = 20, 1, 3, 7
AGY_CALL_NAME, AGY_CALL_ARGS = 2, 3
AGY_TOOL_RESULT, AGY_TOOL_RESULT_BODY, AGY_TOOL_RESULT_TEXT = 140, 2, 1
AGY_NOTICE, AGY_NOTICE_TEXT, AGY_NOTICE_DETAIL, AGY_NOTICE_TITLE = 114, 1, 2, 1
PROTOBUF_VARINT, PROTOBUF_FIXED64, PROTOBUF_LENGTH_DELIMITED, PROTOBUF_FIXED32 = 0, 1, 2, 5
FIXED64_BYTES, FIXED32_BYTES = 8, 4

# ---- histories the CLIs keep themselves --------------------------------------------------------------------
CLAUDE_PROJECT_NAME_PATTERN = re.compile(r"[/_.]")  # Claude Code names a project folder after its path, these -> "-"
CODEX_SESSION_GLOB = os.path.join("*", "*", "*", "rollout-*-{session_id}.jsonl*")   # YYYY/MM/DD/rollout-<time>-<id>
ZSTD_SUFFIX = ".zst"                        # Codex compresses older session rollouts
ZSTD_DECOMPRESS_COMMAND = ["zstd", "-dc"]
CODEX_RESPONSE_END_RECORD = "token_usage_record"   # Codex logs one after each model response
CODEX_ITEM_RECORD = "response_item"
CODEX_CALL_TYPES = ("custom_tool_call", "function_call", "local_shell_call")
CODEX_OUTPUT_TYPES = ("custom_tool_call_output", "function_call_output")
CODEX_COMMAND_TOOL = "exec_command"
# Codex's JavaScript tool running a shell command: text(await tools.exec_command({cmd:"...", ...}))
CODEX_COMMAND_CALL = "tools.exec_command("
CODEX_COMMAND_PATTERN = re.compile(
    r'tools\.exec_command\(\{\s*cmd:\s*(?P<quote>["`])(?P<command>(?:\\.|(?!(?P=quote)).)*)(?P=quote)\s*[,}]', re.S)
CODEX_SCRIPT_PREAMBLE = re.compile(r"^Script completed\nWall time [\d.]+ seconds\nOutput:\n$")
SETTLED_OUTPUT_SEPARATOR = "\n\n----- next command's output -----\n\n"   # between Promise.allSettled outputs
JSON_STRING_QUOTE = '"'

# ---- recovering the task text a solver read ----------------------------------------------------------------
TASK_READ_COMMAND = "cat " + SOLVER_PROMPT_FILE
LISTING_START_PATTERN = re.compile(r"^(?:total \d+|\.:)$", re.M)   # where `ls -la` / `ls -laR` output begins
READ_TOOL_LINE_PREFIX = re.compile(r"^\d+\t", re.M)               # Claude Code's Read numbers each line "N<tab>"
CLAUDE_READ_TOOL = "Read"


# ---- entry point -------------------------------------------------------------------------------------------
def main():
    """Convert one outside run (once, or repeatedly with --follow)."""
    args = parse_args()
    out_dir = os.path.abspath(args.out_dir)
    run_id = args.run_id or default_run_id(out_dir)
    if not args.follow:
        write_dashboard_run(out_dir, run_id, args.title, args.step, is_live=False)
        print(render_hand_in(out_dir, run_id))
        return print(f"wrote runs/{run_id}")
    follow(out_dir, run_id, args.title, args.step)


def parse_args():
    """Command-line options."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir", help="the outside run's out/ folder")
    parser.add_argument("--title", required=True, help="task title; equal titles share one card on the dashboard")
    parser.add_argument("--step", default=None, help="rollout name prefix (default: the model's short name)")
    parser.add_argument("--run-id", default=None, help="run folder name under runs/ (default: from start time)")
    parser.add_argument("--follow", action="store_true", help="keep updating while the agent runs")
    return parser.parse_args()


def default_run_id(out_dir):
    """'<start time>-outside-<run tag>' from the run's start_epoch and its folder name."""
    started_at = float(read_text(os.path.join(out_dir, START_EPOCH_FILE)) or time.time())
    tag = os.path.basename(os.path.dirname(out_dir))
    return RUN_ID_TEMPLATE.format(stamp=time.strftime(RUN_ID_FORMAT, time.localtime(started_at)), tag=tag)


def follow(out_dir, run_id, title, step):
    """Rewrite the run while the agent is alive, then wait for its grade and write the final version."""
    while is_agent_alive(out_dir):
        write_dashboard_run(out_dir, run_id, title, step, is_live=True)
        time.sleep(FOLLOW_INTERVAL_S)
    grade_deadline = time.time() + GRADE_WAIT_S
    while not os.path.exists(os.path.join(out_dir, GRADE_FILE)) and time.time() < grade_deadline:
        write_dashboard_run(out_dir, run_id, title, step, is_live=True)
        time.sleep(FOLLOW_INTERVAL_S)
    write_dashboard_run(out_dir, run_id, title, step, is_live=False)
    print(render_hand_in(out_dir, run_id))
    print(f"wrote runs/{run_id} (final)")


def render_hand_in(out_dir, run_id):
    """KiCad renders of the handed-in board's added copper into the task folder (valid, graded hand-ins only)."""
    task_dir = os.path.join(RUNS_DIR, run_id, "tasks", run_id + TASK_ID_SUFFIX)
    dest_dir = os.path.join(task_dir, BOARD_RENDER_DIR)
    try:
        gold_path = gold_board(out_dir)
        if gold_path:
            return "board render: " + render_board.render_attempt_with_gold(out_dir, dest_dir, gold_path)
        return "board render: " + render_board.render_attempt(out_dir, dest_dir)
    except (OSError, subprocess.SubprocessError) as e:
        return f"board render failed: {e}"


def gold_board(out_dir):
    """The original routing matching the handed-in board's file name, so the dashboard can show it alongside."""
    deliverable_dir = os.path.join(out_dir, render_board.DELIVERABLE_DIR)
    boards = [name for name in os.listdir(deliverable_dir) if name.endswith(".kicad_pcb")] if os.path.isdir(deliverable_dir) else []
    return render_board.reference_board(out_dir, boards[0]) if boards else None


# ---- writing the dashboard run folder ----------------------------------------------------------------------
def write_dashboard_run(out_dir, run_id, title, step, is_live):
    """Write run.json, the task's status and prompt, and the rollout with its trace."""
    model = read_model(out_dir)
    task_id = run_id + TASK_ID_SUFFIX
    task_dir = os.path.join(RUNS_DIR, run_id, "tasks", task_id)
    started_at = float(read_text(os.path.join(out_dir, START_EPOCH_FILE)) or time.time())
    write_json(os.path.join(RUNS_DIR, run_id, RUN_INFO_FILE), run_info(run_id, out_dir, model, started_at, is_live))
    write_json(os.path.join(task_dir, TASK_STATUS_FILE), task_status(run_id, task_id, title, started_at, is_live))
    write_prompt(out_dir, os.path.join(task_dir, "bundle"), title)
    rollout_name = f"{step or short_model_name(model)}_0.json"
    write_json(os.path.join(task_dir, "rollouts", rollout_name), rollout(out_dir, model, is_live))


def run_info(run_id, out_dir, model, started_at, is_live):
    """run.json: a live run names this process (the dashboard checks it is alive); a finished one has an end time."""
    limits_state = read_json(os.path.join(out_dir, LIMITS_STATE_FILE), {})
    return {"run_id": run_id, "mode": RUN_MODE, "pid": os.getpid() if is_live else None, "started": started_at,
            "finished": None if is_live else started_at + float(limits_state.get("elapsed_s") or 0),
            "solver": model, "harness": HARNESS_LABELS[harness_name(out_dir)], "source": out_dir}


def task_status(run_id, task_id, title, started_at, is_live):
    """status.json for the single task of an outside run."""
    return {"task_id": task_id, "run_id": run_id, "mode": RUN_MODE, "title": title, "stage": "done",
            "state": LIVE_TASK_STATE if is_live else FINISHED_TASK_STATE, "started": started_at,
            "lever_ids": [], "tools": [], "repairs": 0, "events": []}


def write_prompt(out_dir, bundle_dir, title):
    """The exact prompt the solver read (its TASK.md) and a meta.json carrying the title."""
    prompt = read_text(os.path.join(os.path.dirname(out_dir), "work", SOLVER_PROMPT_FILE))
    if prompt is not None:
        write_text(os.path.join(bundle_dir, PROMPT_FILE), prompt)
    write_json(os.path.join(bundle_dir, META_FILE), {"title": title})


def rollout(out_dir, model, is_live):
    """The rollout record the dashboard reads: outcome, cost, limits and the per-turn trace."""
    limits_state = read_json(os.path.join(out_dir, LIMITS_STATE_FILE), {})
    grade = (read_json(os.path.join(out_dir, GRADE_FILE), {}) or {}).get("attempt")
    trace = harness_trace(out_dir)
    is_done = not is_live and (grade is not None or stopped_without_grade(out_dir) is not None)
    counted_turns = limits_state.get("turns", limits_state.get("replies"))   # as the run's limiter counted them
    return {"idx": 0, "model": model, "harness": HARNESS_LABELS[harness_name(out_dir)], "live": is_live, "trace": trace, "turns": counted_turns or len(trace), "grade": grade,
            "passed": bool(grade and grade.get("passed")), "reward": (grade or {}).get("reward"),
            "error": is_infrastructure_void(grade), "label": outcome_label(grade, is_done),
            "stop_reason": (limits_state.get("stopped_by") or stopped_without_grade(out_dir) or SELF_STOP_REASON)
                           if is_done else None,
            "cost_usd": limits_state.get("api_equivalent_usd", limits_state.get("list_usd")),
            "tokens_out": limits_state.get("output_tokens"), "seconds": limits_state.get("elapsed_s")}


def outcome_label(grade, is_done):
    """'pass', 'fail' or 'infra_error' once the run is finished and graded; None before."""
    if not (is_done and grade):
        return None
    if is_infrastructure_void(grade):
        return INFRA_ERROR_LABEL
    return "pass" if grade.get("passed") else "fail"


def is_infrastructure_void(grade):
    """True when the grader reported that it could not run (a void grade to rerun, not a failure)."""
    if not grade or not grade.get("oracle_exception"):
        return False
    return any(GRADER_INFRASTRUCTURE_MARK in str(error) for error in grade.get("errors", []))


def stopped_without_grade(out_dir):
    """Why a run ended with no grade (the watchdog's LEAK.txt), or None: such a run is finished, not still going."""
    reason = read_text(os.path.join(out_dir, LEAK_FILE))
    return f"{WATCHDOG_STOP_PREFIX}{reason}" if reason else None


# ---- which harness and model -------------------------------------------------------------------------------
def harness_name(out_dir):
    """'codex', 'claude' or 'agy', from the first event the CLI wrote."""
    first_event = (read_jsonl(os.path.join(out_dir, EVENTS_FILE)) or [{}])[0]
    if first_event.get("type") == CODEX_FIRST_EVENT:
        return "codex"
    if first_event.get("type") == CLAUDE_FIRST_EVENT_TYPE:
        return "claude"
    return "agy"


def harness_trace(out_dir):
    """The per-turn trace, read by the reader for this run's CLI."""
    readers = {"codex": codex_trace, "claude": claude_trace, "agy": agy_trace}
    return readers[harness_name(out_dir)](out_dir)


def read_model(out_dir):
    """The model id from the run's limits.json, with the reasoning effort when one was set."""
    limits = read_json(os.path.join(out_dir, LIMITS_FILE), {})
    model, effort = limits.get("model", "unknown"), limits.get("reasoning_effort")
    return f"{model}-{effort}" if effort and not model.endswith(effort) else model


def short_model_name(model):
    """'gpt-6.2-astra-high' -> 'astra', 'gemini-4-neon-high' -> 'neon': the name the ladder steps use."""
    for word in model.split("-"):
        if word.isalpha() and word not in ("gpt", "gemini", "claude", "high", "medium", "low", "xhigh"):
            return word
    return re.sub(r"\W", "_", model)


# ---- Codex: events.jsonl (codex exec --json) ---------------------------------------------------------------
def codex_trace(out_dir):
    """Turns from Codex's item events: reasoning and messages, closed by each command and its output."""
    turns, pending = [], new_turn(1)
    for event in read_jsonl(os.path.join(out_dir, EVENTS_FILE)):
        item = event.get("item") or {}
        if event.get("type") != "item.completed":
            continue
        if item.get("type") == "reasoning":
            pending["reasoning"] = join_text(pending["reasoning"], item.get("text"))
        elif item.get("type") == "agent_message":
            pending["content"] = join_text(pending["content"], item.get("text"))
        elif item.get("type") == "command_execution":
            pending["calls"].append(shell_call(item.get("command", ""), item.get("aggregated_output", "")))
            turns.append(pending)
            pending = new_turn(len(turns) + 1)
    if pending["reasoning"] or pending["content"]:
        turns.append(pending)
    return turns


def shell_call(command, output):
    """A trace call for one shell command, without the login-shell wrapper."""
    return {"tool": SHELL_TOOL, "args": json.dumps({"command": unwrap_login_shell(command)}), "result": output or ""}


def unwrap_login_shell(command):
    """The script inside `/bin/zsh -lc "..."`, unquoted; the command unchanged when it has no such wrapper."""
    if not SHELL_WRAPPER_PATTERN.match(command):
        return command
    try:
        words = shlex.split(command)
    except ValueError:                      # unbalanced quotes: show the raw command rather than nothing
        return command
    return words[-1] if len(words) == LOGIN_SHELL_WORD_COUNT else command


# ---- Claude Code: stream-json events -----------------------------------------------------------------------
def claude_trace(out_dir):
    """Turns from Claude Code's events: one per assistant message (its blocks arrive as separate events with the
    same message id), with tool results matched to their calls by tool_use_id; the hand-in session follows."""
    turns, turn_by_message_id, call_by_tool_id = [], {}, {}
    for event_file in (EVENTS_FILE, CLAUDE_HANDIN_EVENTS_FILE):
        for event in read_jsonl(os.path.join(out_dir, event_file)):
            if event.get("type") == "assistant":
                add_claude_blocks(event.get("message") or {}, turns, turn_by_message_id, call_by_tool_id)
            elif event.get("type") == "user":
                attach_claude_results(event.get("message") or {}, call_by_tool_id)
            elif event.get("subtype") == CLAUDE_NOTICE_SUBTYPE and turns:
                turns[-1]["calls"].append(claude_notice(event))
    return turns


def claude_transcript_trace(transcript_path):
    """Turns from a Claude Code session transcript (~/.claude/projects/<work dir>/<session id>.jsonl). It holds the
    same assistant and user records as stream-json, each with its time, among bookkeeping records."""
    turns, turn_by_message_id, call_by_tool_id = [], {}, {}
    for record in read_jsonl(transcript_path):
        if record.get("isSidechain"):       # a subagent's conversation, not the solver's own turns
            continue
        if record.get("type") == "assistant":
            add_claude_blocks(record.get("message") or {}, turns, turn_by_message_id, call_by_tool_id,
                              iso_to_epoch(record.get("timestamp")))
        elif record.get("type") == "user":
            attach_claude_results(record.get("message") or {}, call_by_tool_id)
    return turns


def claude_transcript_paths(work_dir):
    """Every session transcript Claude Code kept for a run started in `work_dir`, oldest first."""
    project_dir = os.path.join(CLAUDE_PROJECTS_DIR, CLAUDE_PROJECT_NAME_PATTERN.sub("-", work_dir))
    return sorted(glob.glob(os.path.join(project_dir, "*.jsonl")), key=os.path.getmtime)


def add_claude_blocks(message, turns, turn_by_message_id, call_by_tool_id, started_at=None):
    """Add an assistant message's thinking, text and tool calls to its turn (created on its first block, at
    `started_at` when the log records times)."""
    message_id = message.get("id") or f"message-{len(turns)}"
    if message_id not in turn_by_message_id:
        turn_by_message_id[message_id] = new_turn(len(turns) + 1)
        turn_by_message_id[message_id]["t"] = started_at
        turns.append(turn_by_message_id[message_id])
    turn = turn_by_message_id[message_id]
    for block in message.get("content") or []:
        if block.get("type") == "thinking":
            turn["reasoning"] = join_text(turn["reasoning"], block.get("thinking"))
        elif block.get("type") == "text":
            turn["content"] = join_text(turn["content"], block.get("text"))
        elif block.get("type") == "tool_use":
            call = claude_call(block.get("name", ""), block.get("input") or {})
            call_by_tool_id[block.get("id")] = call
            turn["calls"].append(call)


def claude_call(tool_name, tool_input):
    """A trace call in the argument names the dashboard prints (Bash as a shell command, Write as path + content)."""
    if tool_name == "Bash":
        return shell_call(tool_input.get("command", ""), "")
    if tool_name == "Write":
        arguments = {"path": tool_input.get("file_path", ""), "content": tool_input.get("content", "")}
        return {"tool": AGY_WRITE_FILE_TOOL, "args": json.dumps(arguments), "result": ""}
    if tool_name == "Edit":
        summary = AGY_EDIT_SUMMARY_FORMAT.format(path=tool_input.get("file_path", ""),
                                                 old=tool_input.get("old_string", ""), new=tool_input.get("new_string", ""))
        return {"tool": AGY_EDIT_FILE_TOOL, "args": json.dumps({"summary": summary}), "result": ""}
    return {"tool": tool_name, "args": json.dumps(tool_input), "result": ""}


def attach_claude_results(message, call_by_tool_id):
    """Put each tool_result's text on the call with the same tool_use_id."""
    for block in message.get("content") or [] if isinstance(message.get("content"), list) else []:
        call = call_by_tool_id.get(block.get("tool_use_id"))
        if block.get("type") == "tool_result" and call is not None:
            call["result"] = tool_result_text(block.get("content"))


def tool_result_text(content):
    """A tool_result's content as text (a string, or a list of text blocks)."""
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", "") for part in content or [] if isinstance(part, dict))


def claude_notice(event):
    """A trace call for a background-command notice."""
    summary = event.get("summary") or event.get("description") or CLAUDE_NOTICE_SUBTYPE
    return {"tool": AGY_NOTICE_TOOL, "args": json.dumps({"summary": str(summary)}),
            "result": f"background command {event.get('status', 'finished')}"}


# ---- Codex: its own session rollout (~/.codex/sessions) ----------------------------------------------------
def codex_session_trace(session_path):
    """Turns from a Codex session rollout: one per model response (Codex logs a token-usage record after each)
    with its messages and tool calls; each output is matched to its call by call_id."""
    turns, pending, call_by_id = [], new_turn(1), {}
    for record in read_codex_session(session_path):
        if record.get("type") == CODEX_RESPONSE_END_RECORD and has_turn_content(pending):
            turns.append(pending)
            pending = new_turn(len(turns) + 1)
        elif record.get("type") == CODEX_ITEM_RECORD:
            add_codex_item(record.get("payload") or {}, pending, call_by_id, iso_to_epoch(record.get("timestamp")))
    if has_turn_content(pending):
        turns.append(pending)
    return turns


def codex_thread_id(out_dir):
    """The Codex session (thread) id an out/ folder's events.jsonl started, or None."""
    for event in read_jsonl(os.path.join(out_dir, EVENTS_FILE)):
        if event.get("type") == CODEX_FIRST_EVENT:
            return event.get("thread_id")
    return None


def codex_session_path(session_id):
    """The rollout file of a Codex session (thread) id, or None."""
    matches = glob.glob(os.path.join(CODEX_SESSIONS_DIR, CODEX_SESSION_GLOB.format(session_id=session_id)))
    return matches[0] if matches else None


def read_codex_session(session_path):
    """The records of a session rollout, decompressing a .zst one with the zstd command."""
    if not session_path.endswith(ZSTD_SUFFIX):
        return read_jsonl(session_path)
    decompressed = subprocess.run(ZSTD_DECOMPRESS_COMMAND + [session_path], capture_output=True, check=True)
    return parse_jsonl(decompressed.stdout.decode("utf-8", "replace"))


def add_codex_item(item, turn, call_by_id, logged_at):
    """Put one response item on the turn: reasoning summary, assistant text or a tool call; or put a tool output on
    the call it answers (outputs are logged after the response that made the call ended)."""
    item_type = item.get("type")
    if item_type in CODEX_OUTPUT_TYPES:
        call = call_by_id.get(item.get("call_id"))
        if call is not None:
            call["result"] = codex_output_text(item.get("output"))
        return
    if item_type == "reasoning":
        summary = "\n\n".join(part.get("text", "") for part in item.get("summary") or [] if isinstance(part, dict))
        turn["reasoning"] = join_text(turn["reasoning"], summary)
    elif item_type == "message" and item.get("role") == "assistant":
        turn["content"] = join_text(turn["content"], tool_result_text(item.get("content")))
    elif item_type in CODEX_CALL_TYPES:
        call_by_id[item.get("call_id")] = codex_call(item)
        turn["calls"].append(call_by_id[item.get("call_id")])
    else:
        return
    turn["t"] = turn["t"] or logged_at


def codex_call(item):
    """A trace call for a Codex tool call: a shell command where one can be read out of it, else as logged."""
    if item.get("type") == "custom_tool_call":
        return shell_call(unwrap_codex_command(item.get("input", "")), "")
    if item.get("type") == "local_shell_call":
        return shell_call(" ".join((item.get("action") or {}).get("command") or []), "")
    arguments = item.get("arguments", "")
    if item.get("name") == CODEX_COMMAND_TOOL:
        try:
            return shell_call(str(json.loads(arguments).get("cmd", arguments)), "")
        except (ValueError, AttributeError):
            pass
    return {"tool": item.get("name", ""), "args": arguments, "result": ""}


def unwrap_codex_command(script):
    """The shell command of a script that runs exactly one exec_command; the script unchanged otherwise."""
    commands = codex_script_commands(script)
    return commands[0] if len(commands) == 1 and script.count(CODEX_COMMAND_CALL) == 1 else script


def codex_output_text(output):
    """A tool output as text: each part's text, with a command's JSON envelope reduced to its "output" and the
    script runner's "Script completed" preamble left out."""
    parts = output if isinstance(output, list) else [{"text": output}]
    texts = []
    for part in parts:
        text = part.get("text", "") if isinstance(part, dict) else str(part)
        if CODEX_SCRIPT_PREAMBLE.match(text or ""):
            continue
        try:
            envelope = json.loads(text)
        except (ValueError, TypeError):
            envelope = None
        texts.append(envelope_text(envelope) if isinstance(envelope, (dict, list)) else text or "")
    return "".join(texts)


def envelope_text(envelope):
    """A command result envelope as text: its "output"; for Promise.allSettled over several commands, each
    command's output (or failure reason) in order, joined by SETTLED_OUTPUT_SEPARATOR."""
    if isinstance(envelope, dict):
        return str(envelope.get("output", json.dumps(envelope)))
    outcomes = []
    for settled in envelope:
        value = settled.get("value", settled.get("reason", "")) if isinstance(settled, dict) else settled
        outcomes.append(envelope_text(value) if isinstance(value, dict) else str(value))
    return SETTLED_OUTPUT_SEPARATOR.join(outcomes)


def codex_script_commands(script):
    """The shell commands a Codex script runs through exec_command, in order."""
    return [decode_codex_literal(match) for match in CODEX_COMMAND_PATTERN.finditer(script)]


def decode_codex_literal(match):
    """The command text of one cmd: literal (a template literal as written, a "..." string unescaped)."""
    if match.group("quote") != JSON_STRING_QUOTE:
        return match.group("command")
    try:
        return json.loads(JSON_STRING_QUOTE + match.group("command") + JSON_STRING_QUOTE)
    except ValueError:
        return match.group("command")


# ---- Antigravity: the conversation database ----------------------------------------------------------------
def agy_trace(out_dir):
    """Turns from agy's saved conversation for this run."""
    database_path = agy_database_path(out_dir)
    return agy_database_trace(database_path) if database_path else []


def agy_database_trace(database_path):
    """Turns from an agy conversation database: each reply with its thinking and tool calls, then the call results."""
    turns = []
    for step_type, payload in read_agy_steps(database_path):
        fields = decode_protobuf(payload)
        if step_type == AGY_STEP_REPLY:
            turns.append(agy_reply_turn(fields, len(turns) + 1))
        elif step_type == AGY_STEP_TOOL and turns:
            attach_result(turns[-1], nested_text(fields, AGY_TOOL_RESULT, AGY_TOOL_RESULT_BODY, AGY_TOOL_RESULT_TEXT))
        elif step_type == AGY_STEP_SYSTEM and turns:
            turns[-1]["calls"].append(agy_notice(fields))
    return turns


def agy_database_path(out_dir):
    """~/.gemini/antigravity-cli/conversations/<conversation id>.db for this run, or None."""
    for event in read_jsonl(os.path.join(out_dir, EVENTS_FILE)):
        conversation_id = event.get("conversation_id")
        if conversation_id:
            return agy_conversation_path(conversation_id)
    return None


def agy_conversation_path(conversation_id):
    """The database agy keeps for one conversation id, or None when it is gone."""
    path = os.path.join(AGY_CONVERSATIONS_DIR, conversation_id + ".db")
    return path if os.path.exists(path) else None


def read_agy_steps(database_path):
    """(step type, payload blob) of every step, in order; read-only so a live agent is not disturbed."""
    connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    try:
        return connection.execute("select step_type, step_payload from steps order by idx").fetchall()
    finally:
        connection.close()


def agy_reply_turn(fields, turn_number):
    """One turn from a reply step: its creation time, thinking summary, visible text and tool calls."""
    reply = first_message(fields, AGY_REPLY)
    turn = new_turn(turn_number)
    turn["t"] = nested_int(fields, AGY_STEP_META, AGY_META_CREATED, AGY_TIMESTAMP_SECONDS)
    turn["reasoning"] = field_text(reply, AGY_REPLY_THINKING)
    turn["content"] = field_text(reply, AGY_REPLY_TEXT)
    for call_bytes in field_values(reply, AGY_REPLY_CALL):
        call = decode_protobuf(call_bytes)
        turn["calls"].append(agy_call(field_text(call, AGY_CALL_NAME), field_text(call, AGY_CALL_ARGS)))
    return turn


def agy_call(tool_name, arguments_text):
    """A trace call in the argument names the dashboard prints: run_command as a shell command, write_file as
    path + content, edit_file as path + the replaced and new text."""
    try:
        arguments = json.loads(arguments_text)
    except ValueError:
        return {"tool": tool_name, "args": arguments_text, "result": ""}
    if tool_name == AGY_RUN_COMMAND_TOOL:
        return shell_call(arguments.get(AGY_COMMAND_ARG, ""), "")
    if tool_name == AGY_WRITE_FILE_TOOL:
        arguments = {"path": arguments.get("Path", ""), "content": arguments.get("Content", "")}
    elif tool_name == AGY_EDIT_FILE_TOOL:
        arguments = {"summary": AGY_EDIT_SUMMARY_FORMAT.format(path=arguments.get("Path", ""),
                     old=arguments.get("Target", ""), new=arguments.get("Replacement", ""))}
    return {"tool": tool_name, "args": json.dumps(arguments), "result": ""}


def agy_notice(fields):
    """A trace call for a system notice (e.g. a background command finished), titled with its task name."""
    title = nested_text(fields, AGY_NOTICE, AGY_NOTICE_DETAIL, AGY_NOTICE_TITLE) or AGY_NOTICE_TOOL
    return {"tool": AGY_NOTICE_TOOL, "args": json.dumps({"summary": title}),
            "result": nested_text(fields, AGY_NOTICE, AGY_NOTICE_TEXT)}


def attach_result(turn, result_text):
    """Give the turn's first call still without a result this tool step's output."""
    for call in turn["calls"]:
        if not call["result"]:
            call["result"] = result_text
            return


# ---- schema-less protobuf decoding (agy stores each step as a protobuf blob) -------------------------------
def decode_protobuf(blob):
    """{field number: [values]} of one message: ints for varints, bytes for everything else. {} if not a message."""
    fields, position = {}, 0
    try:
        while position < len(blob):
            key, position = read_varint(blob, position)
            value, position = read_field_value(blob, position, key & 7)
            fields.setdefault(key >> 3, []).append(value)
    except (IndexError, ValueError):
        return {}
    return fields


def read_field_value(blob, position, wire_type):
    """(value, next position) for one field of the given wire type."""
    if wire_type == PROTOBUF_VARINT:
        return read_varint(blob, position)
    if wire_type == PROTOBUF_LENGTH_DELIMITED:
        length, position = read_varint(blob, position)
        return blob[position:position + length], position + length
    if wire_type in (PROTOBUF_FIXED64, PROTOBUF_FIXED32):
        size = FIXED64_BYTES if wire_type == PROTOBUF_FIXED64 else FIXED32_BYTES
        return blob[position:position + size], position + size
    raise ValueError(f"unsupported wire type {wire_type}")


def read_varint(blob, position):
    """(integer, next position) of the base-128 varint at `position`."""
    value, shift = 0, 0
    while True:
        byte = blob[position]
        position += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, position


def field_values(fields, number):
    """All values of one field."""
    return fields.get(number, [])


def first_message(fields, number):
    """The first value of a field decoded as a message ({} when absent)."""
    values = field_values(fields, number)
    return decode_protobuf(values[0]) if values and isinstance(values[0], bytes) else {}


def field_text(fields, number):
    """The first value of a field as text ('' when absent)."""
    values = field_values(fields, number)
    return values[0].decode("utf-8", "replace") if values and isinstance(values[0], bytes) else ""


def nested_text(fields, *path):
    """Text at a path of field numbers."""
    for number in path[:-1]:
        fields = first_message(fields, number)
    return field_text(fields, path[-1])


def nested_int(fields, *path):
    """Integer at a path of field numbers, or None."""
    for number in path[:-1]:
        fields = first_message(fields, number)
    values = field_values(fields, path[-1])
    return values[0] if values and isinstance(values[0], int) else None


# ---- the task text a solver read, recovered from its trace -------------------------------------------------
def prompt_from_trace(trace):
    """The TASK.md text the solver printed or read first, or None: a Read of TASK.md (line numbers removed), a
    plain `cat TASK.md`, or `cat TASK.md; ls ...` cut where the listing starts."""
    for call in (call for turn in trace for call in turn["calls"]):
        arguments = parse_arguments(call.get("args"))
        result = call.get("result") or ""
        if call["tool"] == CLAUDE_READ_TOOL and arguments.get("file_path", "").endswith(SOLVER_PROMPT_FILE):
            return READ_TOOL_LINE_PREFIX.sub("", result)
        command = str(arguments.get("command", "")).strip() if call["tool"] == SHELL_TOOL else ""
        if command == TASK_READ_COMMAND:
            return result
        if command.startswith(TASK_READ_COMMAND + ";") or command.startswith(TASK_READ_COMMAND + " &&"):
            listing = LISTING_START_PATTERN.search(result)
            return result[:listing.start()] if listing else None
        if TASK_READ_COMMAND in codex_script_commands(command):
            return settled_task_read(command, result)
    return None


def settled_task_read(script, result):
    """TASK.md's text from a Codex script that printed it among several commands' outputs, or None."""
    commands = codex_script_commands(script)
    outputs = result.split(SETTLED_OUTPUT_SEPARATOR)
    return outputs[commands.index(TASK_READ_COMMAND)] if len(outputs) == len(commands) else None


def parse_arguments(arguments_text):
    """A trace call's JSON arguments as a dict ({} when they are not a JSON object)."""
    try:
        arguments = json.loads(arguments_text or "{}")
    except ValueError:
        return {}
    return arguments if isinstance(arguments, dict) else {}


# ---- small helpers -----------------------------------------------------------------------------------------
def new_turn(turn_number):
    """An empty trace turn in the dashboard's format."""
    return {"turn": turn_number, "t": None, "reasoning": "", "content": "", "calls": []}


def has_turn_content(turn):
    """Whether a turn holds any reasoning, text or call."""
    return bool(turn["reasoning"] or turn["content"] or turn["calls"])


def iso_to_epoch(timestamp):
    """Seconds since the epoch of an ISO-8601 time such as '2026-11-23T19:09:13.120Z', or None."""
    try:
        return datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def join_text(existing, addition):
    """Two text blocks separated by a blank line."""
    return f"{existing}\n\n{addition}" if existing and addition else existing or addition or ""


def is_agent_alive(out_dir):
    """Whether the agent process named in out/pid still exists."""
    try:
        os.kill(int(read_text(os.path.join(out_dir, PID_FILE)) or ""), 0)
        return True
    except (OSError, ValueError):
        return False


def read_text(path):
    """A file's text, stripped, or None when it is missing."""
    try:
        with open(path, errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return None


def read_json(path, default=None):
    """A parsed JSON file, or `default`."""
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def read_jsonl(path):
    """Every parseable line of a JSON-lines file (a live file may end in a partial line)."""
    return parse_jsonl(read_text(path) or "")


def parse_jsonl(text):
    """Every parseable line of JSON-lines text."""
    records = []
    for line in text.splitlines():
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def write_json(path, record):
    """Write JSON atomically, so the dashboard never reads a half-written file."""
    write_text(path, json.dumps(record, indent=1))


def write_text(path, text):
    """Write a text file atomically: a temp file directly under runs/ (never listed as a rollout), then rename."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle_number, temporary_path = tempfile.mkstemp(dir=RUNS_DIR, prefix=TEMP_FILE_PREFIX)
    with os.fdopen(handle_number, "w") as handle:
        handle.write(text)
    os.replace(temporary_path, path)


if __name__ == "__main__":
    sys.exit(main())
