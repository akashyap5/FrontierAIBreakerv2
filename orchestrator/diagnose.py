"""Diagnose chat: a read-only Claude Code session about one solver attempt, run locally on the user's subscription.

The dashboard's Diagnose button sends a message here with the run, task and attempt it is about. The first message
starts a headless Claude Code session primed with where the attempt's files are; later messages resume that session.
Claude may only read files inside the project (no shell, no edits, no web), and no API key is passed, so it runs on
the local login.
"""
import glob
import json
import os
import shutil
import subprocess

from orchestrator.config import Cfg
from orchestrator.errors import DiagnoseError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS_DIR = os.path.join(PROJECT_ROOT, "runs")
CLAUDE_APP_SEARCH_DIR = os.path.expanduser("~/Library/Application Support/Claude/claude-code")
CLAUDE_BINARY_NAME = "claude"
READ_ONLY_TOOLS = "Read Grep Glob"
BLOCKED_TOOLS = "Bash Edit Write NotebookEdit WebFetch WebSearch Task Read(./.git/**) Read(./configs/site.env)"
# --restricted keeps the file tools inside the project folder (without it Read opens any file on the machine, keys
# included); --safe-mode leaves out the user's own memory notes, plugins and hooks
CONFINED_MODE = ["--restricted", "--safe-mode", "--strict-mcp-config", "--tools", "Read,Grep,Glob"]
API_KEY_ENVS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")   # removed so the CLI uses the subscription login
FAILED_CHECKS_IN_BRIEF = 25
TASK_DIR_SUFFIX = "-t000"
BRIEF = """You are diagnosing one solver attempt on an EE benchmark task (PCB routing or analog design) for the
task author. Be concrete and check claims against the files before stating them. Read only what you need.

Attempt: {attempt} (model {model}) in run {run_id}, task {task_id}.
Task title: {title}
Outcome: {outcome}; stop reason {stop_reason}; {turns} turns; ${cost:.2f}.
Failed checks (name = value, limits):
{failed_checks}

Files you can read:
- The attempt's full record (every turn, tool call and the grade): {rollout_path}
- The task folder (prompt, grader, reference solution, starter): {task_path}
- The whole run folder: {run_path}
- Project notes on fairness and known grader artifacts: docs/learnable/, docs/AUTHORING_RULES.md, tasks/

Answer the user's question. When asked why the attempt failed, say which checks failed, whether each failure is a
real engineering problem or a grader artifact, what the model did that led to it, and what evidence shows it."""


def answer(run_id, task_id, attempt_name, message, session_id=None):
    """Claude's reply to `message` about the attempt; returns {"reply", "session_id", "cost_usd"}."""
    cfg = Cfg.load()
    rollout_path = attempt_path(run_id, task_id, attempt_name)
    prompt = message if session_id else brief(run_id, task_id, attempt_name, rollout_path) + "\n\nUser: " + message
    return ask_claude(prompt, session_id, cfg.DIAGNOSE_MODEL, cfg.DIAGNOSE_EFFORT, cfg.DIAGNOSE_TIMEOUT_S)


def ask_claude(prompt, session_id, model, effort, timeout_s):
    """One read-only headless Claude Code turn (a new session, or resuming one); returns parse_reply's dict."""
    try:       # the prompt goes on stdin: the tool-list flags would swallow a trailing prompt argument
        completed = subprocess.run(claude_command(model, effort, session_id), input=prompt, cwd=PROJECT_ROOT,
                                   env=subscription_env(), capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise DiagnoseError(f"Claude did not answer within {timeout_s} s")
    return parse_reply(completed)


def attempt_path(run_id, task_id, attempt_name):
    """Path of the attempt's rollout file; raises DiagnoseError when it does not exist."""
    path = os.path.join(RUNS_DIR, run_id, "tasks", task_id, "rollouts", attempt_name + ".json")
    if not os.path.isfile(path):
        raise DiagnoseError(f"no attempt {attempt_name} in {run_id}/{task_id}")
    return path


def brief(run_id, task_id, attempt_name, rollout_path):
    """The opening context for a new session: the attempt's outcome, failed checks and where its files are."""
    with open(rollout_path) as handle:
        rollout = json.load(handle)
    grade = rollout.get("grade") or {}
    failed = [check for check in grade.get("checks", []) if check.get("passed") is False]
    run_path = os.path.join("runs", run_id)
    return BRIEF.format(
        attempt=attempt_name, model=rollout.get("model", "?"), run_id=run_id, task_id=task_id,
        title=task_title(run_id, task_id), outcome="passed" if rollout.get("passed") else "failed",
        stop_reason=rollout.get("stop_reason"), turns=rollout.get("turns"), cost=rollout.get("cost_usd") or 0,
        failed_checks="\n".join(check_line(check) for check in failed[:FAILED_CHECKS_IN_BRIEF]) or "  (none recorded)",
        rollout_path=os.path.relpath(rollout_path, PROJECT_ROOT), task_path=task_folder(run_id, task_id),
        run_path=run_path)


def check_line(check):
    return f"  {check.get('name')} = {check.get('value')} (lo {check.get('lo')}, hi {check.get('hi')})"


def task_title(run_id, task_id):
    for meta_path in (os.path.join(RUNS_DIR, run_id, "tasks", task_id, "bundle", "meta.json"),
                      os.path.join(RUNS_DIR, run_id, "export", task_id, "meta.json")):
        if os.path.isfile(meta_path):
            with open(meta_path) as handle:
                return json.load(handle).get("title", "?")
    return "?"


def task_folder(run_id, task_id):
    """The run's exported task (prompt, grader, reference, starter) if there is one, else the task's run folder."""
    exported = os.path.join("runs", run_id, "export", task_id)
    return exported if os.path.isdir(os.path.join(PROJECT_ROOT, exported)) else os.path.join("runs", run_id, "tasks", task_id)


def claude_command(model, effort, session_id):
    """The headless, read-only Claude Code command line (the prompt is sent on stdin)."""
    command = [find_claude_binary(), "-p", "--output-format", "json", "--model", model,
               "--effort", effort, *CONFINED_MODE, "--allowedTools", READ_ONLY_TOOLS, "--disallowedTools", BLOCKED_TOOLS]
    if session_id:
        command += ["--resume", session_id]
    return command


def find_claude_binary():
    """`claude` on PATH, else the newest copy inside the Claude desktop app."""
    on_path = shutil.which(CLAUDE_BINARY_NAME)
    if on_path:
        return on_path
    copies = sorted(glob.glob(os.path.join(CLAUDE_APP_SEARCH_DIR, "*", "*", "claude.app", "Contents", "MacOS", CLAUDE_BINARY_NAME)))
    if not copies:
        raise DiagnoseError("Claude Code CLI not found (install it or open the Claude desktop app once)")
    return copies[-1]


def subscription_env():
    """The environment without API keys, so the CLI uses the local subscription login."""
    return {name: value for name, value in os.environ.items() if name not in API_KEY_ENVS}


def parse_reply(completed):
    """{"reply", "session_id", "cost_usd"} from the CLI's JSON output; raises DiagnoseError on a failed call."""
    try:
        result = json.loads(completed.stdout)
    except ValueError:
        raise DiagnoseError("Claude CLI failed: " + (completed.stderr or completed.stdout)[-600:])
    if result.get("is_error"):
        raise DiagnoseError("Claude CLI error: " + str(result.get("result"))[:600])
    return {"reply": result.get("result", ""), "session_id": result.get("session_id"),
            "cost_usd": result.get("total_cost_usd")}
