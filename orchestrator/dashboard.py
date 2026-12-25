"""Local dashboard for the EE RLVR engine.

  python -m orchestrator.dashboard [--port 8787] [--env configs/local.env] [--site]

Shows every run under ./runs and every finished run kept in R2 (orchestrator/run_archive.py), each task's live pipeline stage (from status.json written by main.py),
gate results, the task bundle and solver rollouts — and can launch a new run for a chosen tool,
difficulty and mode. Binds to 127.0.0.1 only; it starts local processes, so do not expose this port.

--site also serves the page for the web on a second local port, for a Cloudflare tunnel to forward to. There every
request needs a valid Cloudflare Access sign-in and the launcher is off (orchestrator/site_access.py).
"""
import argparse, glob, gzip, hashlib, json, os, re, signal, subprocess, sys, threading, time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from orchestrator import background_answers, board_view, diagnose, expert_review, explain_failure, job_readiness, review_claude, review_context, review_jobs, run_bundle
from orchestrator.config import Cfg
from orchestrator.errors import DiagnoseError, ExpertReviewError, RunBundleError, RunStoreSyncError, SiteAccessError
from orchestrator.run_archive import RunArchive
from orchestrator.run_files import (BOARD_RENDER_DIR, BOARD_RENDER_FILE_PATTERN, BOARD_RENDER_INFO_FILE, BUNDLE_META_FILE,
                                    ROLLOUT_FILE_GLOB, RUN_INFO_FILE, TASK_STATUS_FILE, TASK_SUMMARY_FILE, read_json, shown_text,
                                    strip_json_suffix, summarize_attempt)
from orchestrator.review_sync import ReviewSync, read_pending
from orchestrator.site_access import LOCAL_VISITOR, SiteAccess

# ---- paths -------------------------------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS_DIR = os.path.join(PROJECT_ROOT, "runs")
CURATION_PATH = os.path.join(RUNS_DIR, "curation.json")       # hand curation: hidden runs, legit failures, voids
LEVERS_PATH = os.path.join(PROJECT_ROOT, "configs", "levers.json")
PAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html")
PAGE_PARTS = {"/board_viewer.js": "text/javascript; charset=utf-8", "/board_viewer.css": "text/css; charset=utf-8"}   # files beside it
DEFAULT_ENV_FILE = "configs/local.env"
SVG_CONTENT_TYPE = "image/svg+xml"
LAUNCH_LOG_NAME_FORMAT = "ui_%Y%m%d-%H%M%S.log"                # time.strftime format, under runs/

# ---- pipeline and curation vocabulary ----------------------------------------------------------------------
PIPELINE_STAGES = ["generate", "stage1", "stage2", "probe", "gate4", "done"]
TOOL_LABELS = {"ngspice": "ngspice — analog / power SPICE", "openems": "openEMS — FDTD field solver (SI/PI)",
               "kicad": "kicad-cli — PCB DRC", "iverilog": "Icarus / Verilator — RTL",
               "skrf": "scikit-rf — S-parameter networks", "elmer": "Elmer FEM — electro-thermal / magnetics"}
TRAINING_RUN_SUFFIX = "train"               # run folders made before run.json existed: <timestamp>-train
VOID_NOTE_PREFIXES = ("VOID", "NOT RUN")    # curation.json notes that void an attempt (e.g. a paused clock)
# curation.json note on an attempt whose rollout was graded fail by a grader bug since fixed, and passes on regrade
REGRADED_PASS_NOTE_PREFIX = "REGRADED PASS"
GRADER_FAIL_NOTE_PREFIX = "GRADER FAIL"     # graded fail caused by the grader, not the board: left out of the tallies
EXTERNAL_RUN_KEY = "run"                    # curation.json external entry -> run folder it was imported as
BROKEN_TASK_STATES = ("interrupted", "error")
LEGACY_TRANSCRIPT_PREAMBLE = 2              # old transcripts start with the system prompt and the task prompt

# ---- size limits on what is sent to the browser ------------------------------------------------------------
CHECK_DETAIL_MAX_CHARS = 1500
REASONING_MAX_CHARS = 8000
TURN_TEXT_MAX_CHARS = 4000                  # a turn's reply, a tool call's arguments or its result
FAILURE_MAX_CHARS = 800
FAILED_CHECKS_MAX = 10
LAUNCH_LOG_TAIL_CHARS = 6000

# ---- launcher ----------------------------------------------------------------------------------------------
DIFFICULTIES = ("easy", "medium", "hard")
RUN_MODES = ("training", "generation")
SOLVER_CHOICES = ("ladder", "screen")       # screen: a cheap single-model probe instead of the configured ladder
TASK_COUNT_DEFAULT, TASK_COUNT_MIN, TASK_COUNT_MAX = 1, 1, 20
PASS_K_DEFAULT, PASS_K_MIN, PASS_K_MAX = 2, 1, 8
HISTORY_TURNS_DEFAULT, HISTORY_TURNS_MIN, HISTORY_TURNS_MAX = 10, 0, 200
API_KEY_ENV = "OPENROUTER_API_KEY"
KEEP_AWAKE_PREFIX = ["caffeinate", "-i"]    # macOS: keep the Mac awake for the duration of the run

# ---- HTTP --------------------------------------------------------------------------------------------------
BIND_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
LOCAL_ORIGIN_HOSTS = ("127.0.0.1", "localhost")
SAFE_ID_PATTERN = re.compile(r"^[\w.-]+$")  # run and task ids: no slashes, so no path traversal
PROBLEM_ID_MAX_CHARS = 300
SESSION_ID_PATTERN = re.compile(r"^[0-9a-f-]{8,64}$")   # Claude Code session ids (UUIDs)
DIAGNOSE_MESSAGE_MAX_CHARS = 8000
COMPRESS_ABOVE_BYTES = 10_000               # the run list and board drawings are megabytes, too slow for the website
COMPRESSION_LEVEL = 5
BODY_MAX_BYTES = 1_000_000                  # far above the longest notes; keeps one request from filling the memory
SITE_HEADERS = {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"}
JSON_CONTENT_TYPE = "application/json"
VERSION_LENGTH = 16
STATE_REUSE_S = 2.0                         # a state built this recently is served again instead of rebuilt
HTML_CONTENT_TYPE = "text/html; charset=utf-8"

env_file = DEFAULT_ENV_FILE                 # the env file dashboard-launched runs use; set once from --env


class LaunchedRun:
    """The one run started from the dashboard (at most one at a time)."""
    process = None
    log_path = None
    command_text = None
    started_at = None

    @classmethod
    def is_running(cls):
        """Whether the dashboard-launched run is still going."""
        return bool(cls.process and cls.process.poll() is None)


# ---- small readers -----------------------------------------------------------------------------------------
def is_process_alive(pid):
    """Whether a process with this id exists (signal 0 only checks)."""
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


run_archive = RunArchive()                 # finished runs kept in R2, for those without a folder here
review_sync = None                          # shares runs and reviews with other machines; set once by main


def list_run_names():
    """Run folder names under runs/ plus runs kept only in R2, newest first."""
    folder_names = os.listdir(RUNS_DIR) if os.path.isdir(RUNS_DIR) else []
    return sorted(set(folder_names) | set(run_archive.run_ids()), reverse=True)


def has_run_folder(run_name):
    """Whether the run has its folder under runs/ (folders win over the copy in R2)."""
    return os.path.isdir(os.path.join(RUNS_DIR, run_name))


def read_run_info(run_name):
    """The run's run.json, from its folder or else from its summary in R2 (None if neither has it)."""
    if has_run_folder(run_name):
        return read_json(os.path.join(RUNS_DIR, run_name, RUN_INFO_FILE))
    return run_archive.run_info(run_name)


def load_curation():
    """runs/curation.json: hand-marked hidden runs, legit failures, closed runs, void notes, external attempts."""
    return read_json(CURATION_PATH, {}) or {}


def load_levers():
    """The lever catalog from configs/levers.json."""
    return read_json(LEVERS_PATH, {}).get("levers", [])


def primary_tool(lever):
    """The tool a lever is solved with (its first requirement), as a 0- or 1-item list."""
    return lever.get("requires", [])[:1]


# ---- launcher options --------------------------------------------------------------------------------------
def tool_options():
    """Tools a run can be launched for, each with its levers and whether the worker image has it."""
    worker_tools = newest_worker_tools()
    options_by_tool = {}
    for lever in load_levers():
        if not lever.get("enabled", True):
            continue
        for tool in primary_tool(lever):
            option = options_by_tool.setdefault(tool, {
                "id": tool, "label": TOOL_LABELS.get(tool, tool), "levers": [], "domain": lever["domain"],
                "available": worker_tools.get(tool) if worker_tools else None})
            option["levers"].append({"id": lever["id"], "description": lever["description"]})
    return list(options_by_tool.values())


def newest_worker_tools():
    """{tool: installed?} from the newest run that recorded its worker image's tools, else {}."""
    for run_name in list_run_names():
        worker_tools = (read_run_info(run_name) or {}).get("worker_tools") or {}
        if worker_tools:
            return worker_tools
    return {}


def default_ladder():
    """The solver ladder a dashboard-launched run would use (from the env file)."""
    try:
        from .config import Cfg
        return Cfg.load(os.path.join(PROJECT_ROOT, env_file)).ladder
    except Exception:                       # a broken env file must not take the dashboard down
        return []


# ---- run and task status -----------------------------------------------------------------------------------
def task_status(run_dir, task_id, is_run_live, is_run_closed=False, void_notes=None):
    """A task's pipeline status for the run list, with its solver attempts marked void where they do not count.
    is_run_closed: the run was stopped on purpose after its results were recorded."""
    task_dir = os.path.join(run_dir, "tasks", task_id)
    status = read_json(os.path.join(task_dir, TASK_STATUS_FILE))
    if status is None:                      # runs made before status tracking existed
        status = legacy_task_status(task_dir, task_id)
    return finish_task_status(status, os.path.basename(run_dir), list_attempts(task_dir),
                              is_run_live, is_run_closed, void_notes)


def archived_task_status(run_id, task_id, is_run_live, is_run_closed, void_notes):
    """task_status for a run kept only in R2."""
    record = run_archive.task_record(run_id, task_id)
    status = record["status"]
    if status is None:
        status = status_from_summary(task_id, record["summary"] or {}, record["meta"] or {})
    return finish_task_status(status, run_id, run_archive.attempt_summaries(run_id, task_id),
                              is_run_live, is_run_closed, void_notes)


def finish_task_status(status, run_id, attempts, is_run_live, is_run_closed, void_notes):
    """A task's raw status with its tools filled in, its state settled and its attempts marked."""
    if not status.get("tools"):             # older runs: derive the tool from the lever catalog
        status["tools"] = tools_for_levers(status.get("lever_ids"))
    if status.get("state") == "running" and not is_run_live:
        status["state"] = "done" if is_run_closed else "interrupted"
    status.pop("events", None)
    if void_notes is None:
        void_notes = load_curation().get("notes", {})
    status["attempts"] = apply_attempt_notes(attempts, run_id, void_notes, is_run_live)
    return status


def legacy_task_status(task_dir, task_id):
    """A status.json equivalent rebuilt from summary.json and the bundle's meta.json."""
    summary = read_json(os.path.join(task_dir, TASK_SUMMARY_FILE), {})
    meta = read_json(os.path.join(task_dir, BUNDLE_META_FILE), {})
    return status_from_summary(task_id, summary, meta)


def status_from_summary(task_id, summary, meta):
    """A status.json equivalent built from a task's summary.json and bundle meta.json contents."""
    return {"task_id": task_id, "stage": "done" if summary else "generate",
            "state": summary.get("status", "interrupted"), "lever_ids": summary.get("lever_ids", []),
            "title": meta.get("title"), "domain": meta.get("domain"), "repairs": summary.get("repairs", 0),
            "pass_rate": summary.get("pass_rate"), "k": summary.get("k"), "band": summary.get("band"),
            "cost_usd": summary.get("cost_usd"), "events": [], "tools": []}


def tools_for_levers(lever_ids):
    """Sorted tools the given levers are solved with."""
    wanted_ids = lever_ids or []
    return sorted({tool for lever in load_levers() if lever["id"] in wanted_ids for tool in primary_tool(lever)})


def apply_attempt_notes(attempts, run_id, attempt_notes, is_run_live):
    """Copies of `attempts` with void=True on those hand-voided in curation.json and, once the run has ended,
    on those cut off with it (killed, crashed): such an attempt is void, not a fail. Attempts noted as a regraded
    pass count as passed; those noted as a grader fail are left out like a void one. Each keeps its note."""
    marked = []
    for attempt in attempts:
        note = str(attempt_notes.get(f"{run_id}/{attempt.get('name')}", ""))
        is_cut_off = not is_run_live and not attempt["done"]
        if note.startswith(GRADER_FAIL_NOTE_PREFIX):
            attempt = dict(attempt, void=True, is_grader_fail=True)
        elif note.startswith(VOID_NOTE_PREFIXES) or is_cut_off:
            attempt = dict(attempt, void=True)
        elif note.startswith(REGRADED_PASS_NOTE_PREFIX):
            attempt = dict(attempt, passed=True)
        marked.append(dict(attempt, note=note) if note else attempt)
    return marked


_attempt_cache = {}                         # rollout path -> (mtime, attempt summary)


def list_attempts(task_dir):
    """Outcome of every solver attempt in a task, in file-name order (cached by file mtime)."""
    attempts = []
    for rollout_path in sorted(glob.glob(os.path.join(task_dir, ROLLOUT_FILE_GLOB))):
        modified_at = os.path.getmtime(rollout_path)
        cached_mtime, cached_attempt = _attempt_cache.get(rollout_path, (None, None))
        if cached_mtime != modified_at:
            cached_attempt = summarize_attempt(rollout_path)
            _attempt_cache[rollout_path] = (modified_at, cached_attempt)
        attempts.append(cached_attempt)
    return attempts


def interrupted(info, tasks):
    """A run that ended without one graded attempt because it was killed, crashed or hit an infrastructure error
    (e.g. a pod 503 at the gates) is noise: hidden automatically. Runs rejected by the gates finish normally and stay."""
    has_graded_attempt = any(attempt["done"] and not attempt["void"] for task in tasks for attempt in task.get("attempts", []))
    has_broken = info.get("finished") is None or any(task.get("state") in BROKEN_TASK_STATES for task in tasks)
    return has_broken and not has_graded_attempt


def load_run(run_name, curation):
    """A run's run.json plus live/legit/closed flags and its tasks' status, or None if it should be hidden.
    Read from the run's folder when it has one, else from its summary in R2."""
    run_dir = os.path.join(RUNS_DIR, run_name)
    if has_run_folder(run_name):
        if not os.path.isdir(os.path.join(run_dir, "tasks")):
            return None
        info = read_json(os.path.join(run_dir, RUN_INFO_FILE)) or default_run_info(run_name)
        task_ids = sorted(os.listdir(os.path.join(run_dir, "tasks")))
        def read_task(task_id, is_live, is_closed, void_notes):
            return task_status(run_dir, task_id, is_live, is_closed, void_notes)
    else:
        info = run_archive.run_info(run_name) or default_run_info(run_name)
        task_ids = run_archive.task_ids(run_name)
        def read_task(task_id, is_live, is_closed, void_notes):
            return archived_task_status(run_name, task_id, is_live, is_closed, void_notes)
    return assemble_run(run_name, info, task_ids, read_task, curation)


def assemble_run(run_name, info, task_ids, read_task, curation):
    """run.json plus live/legit/closed flags and each task's status (read_task), or None if it should be hidden."""
    is_live = info.get("finished") is None and is_process_alive(info.get("pid"))
    if run_name in curation.get("hidden", {}) and not is_live:
        return None
    is_closed = run_name in curation.get("closed", {})
    void_notes = curation.get("notes", {})
    info["live"] = is_live
    info["legit"] = curation.get("legit", {}).get(run_name)
    info["tasks"] = [read_task(task_id, is_live, is_closed, void_notes) for task_id in task_ids]
    info["closed"] = curation.get("closed", {}).get(run_name)
    is_legit = run_name in curation.get("legit", {})
    if not is_live and not is_legit and interrupted(info, info["tasks"]):
        return None
    return info


def default_run_info(run_name):
    """run.json stand-in for runs made before it existed."""
    return {"run_id": run_name, "mode": "training" if run_name.endswith(TRAINING_RUN_SUFFIX) else "generation"}


_state_lock = threading.Lock()
_last_state = {"built_at": 0.0, "body": None, "version": None}


def state():
    """Everything the page shows (see build_state), at most STATE_REUSE_S old."""
    return state_and_version()[0]


def state_and_version():
    """The polled state and the name of its content, built by one request at a time: requests that arrive while it is being built wait and get the
    same result."""
    with _state_lock:
        if _last_state["body"] is None or time.time() - _last_state["built_at"] > STATE_REUSE_S:
            body = build_state()
            _last_state.update(body=body, built_at=time.time(), version=content_version(body))
        return _last_state["body"], _last_state["version"]


def content_version(body):
    """A short name for this content of the polled state, so the page can ask for it only when it has changed."""
    return hashlib.sha256(json.dumps(body, default=str, sort_keys=True).encode()).hexdigest()[:VERSION_LENGTH]


def polled_state(visitor, known_version):
    """What the page gets when it polls: the whole state, or just that nothing changed since the version it has."""
    body, version = state_and_version()
    if known_version == version:
        return {"version": version, "unchanged": True}
    return {**body, "version": version, "visitor": visitor.page_facts()}


def build_state():
    """Everything the page polls: visible runs with their tasks, launcher options and launcher status."""
    curation = load_curation()
    runs = [run for run in (load_run(run_name, curation) for run_name in list_run_names()) if run is not None]
    external = external_attempts_not_in_runs(curation.get("external", {}), {run["run_id"] for run in runs})
    for run in runs:
        run["bundle"] = run_bundle.bundle_status(run["run_id"], run)
    return {"runs": runs, "external": external, "tools": tool_options(), "stages": PIPELINE_STAGES,
            "ladder": default_ladder(), "launcher": launcher_status(), "recent_run_count": Cfg.load().RECENT_RUNS}


def external_attempts_not_in_runs(external_by_title, shown_run_ids):
    """curation.json's outside-harness attempts minus those imported as a run that is shown (an entry names its
    run under EXTERNAL_RUN_KEY), so an imported attempt is listed and counted once."""
    return {title: [attempt for attempt in attempts if attempt.get(EXTERNAL_RUN_KEY) not in shown_run_ids]
            for title, attempts in external_by_title.items()}


def launcher_status():
    """Whether a dashboard-launched run is going, its command, start time and exit code."""
    process = LaunchedRun.process
    return {"running": LaunchedRun.is_running(), "cmd": LaunchedRun.command_text, "started": LaunchedRun.started_at,
            "exit": None if not process else process.poll(), "has_key": bool(os.environ.get(API_KEY_ENV))}


# ---- task detail -------------------------------------------------------------------------------------------
def task_detail(run, task):
    """One task's status, summary, bundle files, gate reports and solver rollouts, for the detail panel."""
    if not has_run_folder(run):
        return archived_task_detail(run, task)
    task_dir = os.path.join(RUNS_DIR, run, "tasks", task)
    return {"status": read_json(os.path.join(task_dir, TASK_STATUS_FILE)),
            "summary": read_json(os.path.join(task_dir, TASK_SUMMARY_FILE)),
            "files": read_bundle_files(os.path.join(task_dir, "bundle")),
            "gates": read_gate_reports(os.path.join(task_dir, "gates")),
            "board_render": read_json(os.path.join(task_dir, BOARD_RENDER_DIR, BOARD_RENDER_INFO_FILE)),
            "rollouts": attach_attempt_notes(read_rollouts(os.path.join(task_dir, "rollouts")), run)}


def archived_task_detail(run, task):
    """task_detail for a run kept only in R2 (its files are downloaded the first time)."""
    record = run_archive.task_record(run, task)
    rollouts = [summarize_rollout(strip_json_suffix(file_name), rollout) for file_name, rollout in run_archive.rollouts(run, task)]
    return {"status": record["status"], "summary": record["summary"], "files": run_archive.bundle_files(run, task),
            "gates": [gate_report_entry(strip_json_suffix(file_name), report)
                      for file_name, report in run_archive.gate_reports(run, task)],
            "board_render": record["board_render"], "rollouts": attach_attempt_notes(rollouts, run)}


def attach_attempt_notes(rollouts, run_id):
    """The rollouts with their curation.json note (and whether it marks a grader fail) added."""
    attempt_notes = load_curation().get("notes", {})
    for rollout in rollouts:
        note = attempt_notes.get(f"{run_id}/{rollout['name']}")
        rollout["note"], rollout["is_grader_fail"] = note, bool(note) and note.startswith(GRADER_FAIL_NOTE_PREFIX)
    return rollouts


def read_bundle_files(bundle_dir):
    """{path relative to the bundle: text (truncated)} for every file in the task bundle."""
    files = {}
    for folder, _, file_names in os.walk(bundle_dir):
        for file_name in sorted(file_names):
            path = os.path.join(folder, file_name)
            try:
                with open(path, "rb") as handle:
                    files[os.path.relpath(path, bundle_dir)] = shown_text(handle)
            except OSError:
                pass
    return files


def read_gate_reports(gates_dir):
    """Every gate report: stage 1 checks with the optional stage 2 verdict, or a stage-2-only report."""
    return [gate_report_entry(strip_json_suffix(file_name), read_json(os.path.join(gates_dir, file_name), {}))
            for file_name in (sorted(os.listdir(gates_dir)) if os.path.isdir(gates_dir) else [])]


def gate_report_entry(name, report):
    """One gate report for the detail panel: stage 1 checks with the stage 2 verdict, or stage 2 only."""
    if "stage1" in report:
        return dict(name=name, **summarize_stage1_report(report))
    return {"name": name, "stage2": summarize_judge_verdict(report)}


def summarize_stage1_report(report):
    """Stage 1 result, its checks (details truncated), the reference solution's checks and the stage 2 verdict."""
    stage1 = report.get("stage1") or {}
    stage2 = report.get("stage2") or None
    return {"stage1_ok": stage1.get("ok"),
            "checks": [{"name": check["name"], "ok": check["ok"], "detail": (check.get("detail") or "")[:CHECK_DETAIL_MAX_CHARS]}
                       for check in stage1.get("checks", [])],
            "reference_checks": (stage1.get("reference_grade") or {}).get("checks"),
            "stage2": stage2 and summarize_judge_verdict(stage2)}


def summarize_judge_verdict(verdict):
    """The stage 2 fairness judge's verdict: fair?, issues and suggested patch."""
    return {"fair": verdict.get("fair"), "issues": verdict.get("issues"), "patch": verdict.get("patch_suggestion")}


def read_rollouts(rollouts_dir):
    """Every rollout file in the task, summarized with its per-turn steps."""
    rollouts = []
    for file_name in sorted(os.listdir(rollouts_dir)) if os.path.isdir(rollouts_dir) else []:
        rollout = read_json(os.path.join(rollouts_dir, file_name), {})
        rollouts.append(summarize_rollout(strip_json_suffix(file_name), rollout))
    return rollouts


def summarize_rollout(name, rollout):
    """One attempt's outcome, cost and readable turn-by-turn steps (text truncated)."""
    turns = rollout.get("trace")
    if turns is None:                       # rollouts recorded before per-turn traces existed
        turns = turns_from_transcript(rollout.get("transcript", []))
    failed_checks = [check for check in (rollout.get("grade") or {}).get("checks", []) if not check.get("passed")]
    error = rollout.get("error")
    return {"name": name, "step": rollout.get("step") or name.rsplit("_", 1)[0], "idx": rollout.get("idx"),
            "stop_reason": rollout.get("stop_reason"), "label": rollout.get("label"), "cost_usd": rollout.get("cost_usd"),
            "tokens_in": rollout.get("tokens_in"), "tokens_out": rollout.get("tokens_out"),
            "model": rollout.get("model"), "passed": rollout.get("passed"), "turns": rollout.get("turns"),
            "live": bool(rollout.get("live")), "seconds": rollout.get("seconds"), "error": error,
            "failure": (rollout.get("failure") or "")[:FAILURE_MAX_CHARS] if error else None,
            "failed_checks": failed_checks[:FAILED_CHECKS_MAX], "steps": [summarize_turn(turn) for turn in turns]}


def summarize_turn(turn):
    """A turn's reasoning, reply and tool calls, truncated for display."""
    return {"turn": turn.get("turn"), "t": turn.get("t"), "reasoning": (turn.get("reasoning") or "")[:REASONING_MAX_CHARS],
            "content": (turn.get("content") or "")[:TURN_TEXT_MAX_CHARS],
            "calls": [{"tool": call["tool"], "args": pretty_args(call["tool"], call.get("args", "")),
                       "result": (call.get("result") or "")[:TURN_TEXT_MAX_CHARS]} for call in turn.get("calls", [])]}


def turns_from_transcript(transcript):
    """Per-turn trace rebuilt from an old chat transcript: each assistant message and the results of its calls."""
    turns, call_by_id = [], {}
    for message in transcript[LEGACY_TRANSCRIPT_PREAMBLE:]:
        if message.get("role") == "assistant":
            turns.append(turn_from_assistant_message(message, len(turns) + 1, call_by_id))
        elif message.get("role") == "tool" and message.get("tool_call_id") in call_by_id:
            call_by_id[message["tool_call_id"]]["result"] = message.get("content") or ""
    return turns


def turn_from_assistant_message(message, turn_number, call_by_id):
    """One trace turn from an assistant message; registers its calls in `call_by_id` to receive their results."""
    turn = {"turn": turn_number, "reasoning": "", "content": message.get("content") or "", "calls": []}
    for tool_call in message.get("tool_calls") or []:
        call = {"tool": tool_call["function"]["name"], "args": tool_call["function"].get("arguments", ""), "result": ""}
        call_by_id[tool_call.get("id")] = call
        turn["calls"].append(call)
    return turn


def pretty_args(tool, raw):
    """Tool-call arguments as readable text: the shell command, or the file path + content."""
    try:
        arguments = json.loads(raw or "{}")
    except ValueError:
        return (raw or "")[:TURN_TEXT_MAX_CHARS]
    if tool == "bash":
        return str(arguments.get("command", ""))[:TURN_TEXT_MAX_CHARS]
    if tool == "write_file":
        return f"# {arguments.get('path', '')}\n{arguments.get('content', '')}"[:TURN_TEXT_MAX_CHARS]
    return (arguments.get("summary") or json.dumps(arguments))[:TURN_TEXT_MAX_CHARS]


def read_board_render(run_id, task_id, file_name):
    """The bytes of one board render from the run's folder, or else R2; None if neither has it."""
    if not has_run_folder(run_id):
        return run_archive.render_file(run_id, task_id, file_name)
    path = os.path.join(RUNS_DIR, run_id, "tasks", task_id, BOARD_RENDER_DIR, file_name)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


# ---- launching and stopping runs ---------------------------------------------------------------------------
class LaunchRequestError(ValueError):
    """A launch request the dashboard refuses; the message is shown on the page."""


def launch(body):
    """Start orchestrator.main for the options chosen on the page; returns (HTTP status, JSON body)."""
    if LaunchedRun.is_running():
        return HTTPStatus.CONFLICT, {"error": "a run started from the dashboard is still in progress"}
    try:
        options = parse_launch_options(body)
    except LaunchRequestError as e:
        return HTTPStatus.BAD_REQUEST, {"error": str(e)}
    if not os.environ.get(API_KEY_ENV):
        return HTTPStatus.BAD_REQUEST, {"error": f"{API_KEY_ENV} is not set in the dashboard's environment"}
    log_path = start_run_process(build_run_command(options))
    return HTTPStatus.OK, {"ok": True, "log": os.path.relpath(log_path, PROJECT_ROOT)}


def parse_launch_options(body):
    """Validated launch options from the request body; raises LaunchRequestError with the page's message."""
    tool, difficulty, mode = body.get("tool"), body.get("difficulty", "easy"), body.get("mode", "training")
    if tool not in {option["id"] for option in tool_options()} or difficulty not in DIFFICULTIES or mode not in RUN_MODES:
        raise LaunchRequestError("invalid tool / difficulty / mode")
    try:
        task_count = clamped_int(body.get("count", TASK_COUNT_DEFAULT), TASK_COUNT_MIN, TASK_COUNT_MAX)
        pass_k = clamped_int(body.get("pass_k", PASS_K_DEFAULT), PASS_K_MIN, PASS_K_MAX)
    except (TypeError, ValueError):
        raise LaunchRequestError("count and pass_k must be integers")
    try:
        history_turns = clamped_int(body.get("history_turns", HISTORY_TURNS_DEFAULT), HISTORY_TURNS_MIN, HISTORY_TURNS_MAX)
    except (TypeError, ValueError):
        raise LaunchRequestError("history_turns must be an integer")
    solvers = body.get("solvers", "ladder")
    if solvers not in SOLVER_CHOICES:
        raise LaunchRequestError("invalid solvers option")
    return {"tool": tool, "difficulty": difficulty, "mode": mode, "task_count": task_count, "pass_k": pass_k,
            "history_turns": history_turns, "solvers": solvers}


def clamped_int(value, lowest, highest):
    """int(value) limited to [lowest, highest]; raises TypeError/ValueError when it is not an integer."""
    return max(lowest, min(int(value), highest))


def build_run_command(options):
    """The orchestrator.main command line for the launch options (config overrides via --set)."""
    overrides = [f"TOOLS={options['tool']}", f"DIFFICULTY={options['difficulty']}", f"MAX_TASKS={options['task_count']}",
                 "STOP_AFTER_VALID=0", f"PASS_K={options['pass_k']}", f"SOLVER_HISTORY_FULL_TURNS={options['history_turns']}"]
    if options["solvers"] == "screen":      # empty ladder: the single configured solver model only
        overrides.append("SOLVER_LADDER=")
    command = [sys.executable, "-m", "orchestrator.main", "--mode", options["mode"], "--env", env_file]
    for override in overrides:
        command += ["--set", override]
    return command


def start_run_process(command):
    """Start the run in its own process group with output to a new log under runs/; returns the log path."""
    full_command = KEEP_AWAKE_PREFIX + command if sys.platform == "darwin" else command
    os.makedirs(RUNS_DIR, exist_ok=True)
    log_path = os.path.join(RUNS_DIR, time.strftime(LAUNCH_LOG_NAME_FORMAT))
    with open(log_path, "w") as log_file:   # the child keeps its own handle to the log
        LaunchedRun.process = subprocess.Popen(full_command, cwd=PROJECT_ROOT, stdout=log_file, stderr=subprocess.STDOUT,
                                               start_new_session=True)
    LaunchedRun.log_path, LaunchedRun.command_text, LaunchedRun.started_at = log_path, " ".join(command), time.time()
    return log_path


def stop():
    """Terminate the dashboard-launched run's whole process group."""
    if not LaunchedRun.is_running():
        return HTTPStatus.OK, {"ok": True, "note": "nothing running"}
    os.killpg(LaunchedRun.process.pid, signal.SIGTERM)
    return HTTPStatus.OK, {"ok": True}


def launch_log_tail():
    """The end of the dashboard-launched run's log, or '' when there is none."""
    try:
        with open(LaunchedRun.log_path, errors="replace") as handle:
            return handle.read()[-LAUNCH_LOG_TAIL_CHARS:]
    except (OSError, TypeError):            # TypeError: no run launched yet (log_path is None)
        return ""


# ---- Diagnose chat -----------------------------------------------------------------------------------------
def diagnose_reply(body):
    """(status, body) for one Diagnose chat message about a solver attempt."""
    run_id, task_id, attempt = body.get("run", ""), body.get("task", ""), body.get("attempt", "")
    message, session_id = str(body.get("message", "")).strip(), body.get("session_id") or None
    if not all(SAFE_ID_PATTERN.match(value) for value in (run_id, task_id, attempt)):
        return HTTPStatus.BAD_REQUEST, {"error": "bad id"}
    if session_id and not SESSION_ID_PATTERN.match(session_id):
        return HTTPStatus.BAD_REQUEST, {"error": "bad session id"}
    if not message or len(message) > DIAGNOSE_MESSAGE_MAX_CHARS:
        return HTTPStatus.BAD_REQUEST, {"error": f"message must be 1-{DIAGNOSE_MESSAGE_MAX_CHARS} characters"}
    try:
        return HTTPStatus.OK, diagnose.answer(run_id, task_id, attempt, message, session_id)
    except DiagnoseError as e:
        return HTTPStatus.BAD_GATEWAY, {"error": str(e)}


# ---- board viewer ------------------------------------------------------------------------------------------
def board_view_reply(run_id):
    """(HTTP status, an outside run's board view with the explanations given so far)."""
    try:
        view = board_view.load_view(run_id, read_run_info(run_id) or {})
    except (RunBundleError, RunStoreSyncError) as e:
        return HTTPStatus.NOT_FOUND, {"error": str(e)}
    return HTTPStatus.OK, view | {"explanations": explain_failure.read_explanations(run_id)}


def explain_reply(body):
    """(HTTP status, Claude's explanation of one problem on a board, or its answer to a question about it)."""
    run_id, problem_id = str(body.get("run", "")), str(body.get("problem", ""))
    message, session_id = str(body.get("message") or "").strip(), body.get("session_id")
    if not SAFE_ID_PATTERN.match(run_id) or not 0 < len(problem_id) <= PROBLEM_ID_MAX_CHARS or len(message) > DIAGNOSE_MESSAGE_MAX_CHARS:
        return HTTPStatus.BAD_REQUEST, {"error": "bad run, problem or message"}
    if message and not (isinstance(session_id, str) and SESSION_ID_PATTERN.match(session_id)):
        return HTTPStatus.BAD_REQUEST, {"error": "bad session id"}
    try:
        if message:
            return HTTPStatus.OK, explain_failure.follow_up(message, session_id)
        return HTTPStatus.OK, explain_failure.explain(run_id, read_run_info(run_id) or {}, problem_id)
    except (DiagnoseError, RunBundleError, RunStoreSyncError) as e:
        return HTTPStatus.BAD_GATEWAY, {"error": str(e)}


# ---- expert review ----------------------------------------------------------------------------------------
REVIEW_ACTIONS = {
    "/api/review/add": lambda body: expert_review.add_task(body.get("key"), body.get("label")),
    "/api/review/update": lambda body: expert_review.update_task(body.get("key"), body.get("changes")),
    "/api/review/remove": lambda body: expert_review.remove_task(body.get("key")),
}


def bundle_files_reply(run_id):
    """(HTTP status, the outside run's bundle folder and its file list) when the bundle is on disk."""
    status = run_bundle.bundle_status(run_id, read_run_info(run_id) or {})
    if not status or not status["is_local"]:
        return HTTPStatus.NOT_FOUND, {"error": "the task bundle is not on this machine", "bundle": status}
    return HTTPStatus.OK, {"bundle": status, "files": run_bundle.list_bundle_files(status["bundle_dir"])}


def bundle_file_reply(run_id, relative_path):
    """(HTTP status, {path, text}) for one file of the outside run's local bundle."""
    status = run_bundle.bundle_status(run_id, read_run_info(run_id) or {})
    if not status or not status["is_local"]:
        return HTTPStatus.NOT_FOUND, {"error": "the task bundle is not on this machine"}
    try:
        return HTTPStatus.OK, {"path": relative_path, "text": run_bundle.read_bundle_file(status["bundle_dir"], relative_path, BUNDLE_FILE_MAX_CHARS)}
    except RunBundleError as e:
        return HTTPStatus.NOT_FOUND, {"error": str(e)}


def fetch_reply(body):
    """(HTTP status, queued run ids) after starting to restore the bundles of the named outside runs from R2."""
    run_ids = [run_id for run_id in body.get("runs") or [] if isinstance(run_id, str) and SAFE_ID_PATTERN.match(run_id)]
    runs = {run_id: info for run_id, info in ((run_id, read_run_info(run_id)) for run_id in run_ids) if info and info.get("source")}
    if not runs:
        return HTTPStatus.BAD_REQUEST, {"error": "no outside runs named"}
    return HTTPStatus.OK, {"queued": run_bundle.start_fetch(runs)}


def review_reply(path, body):
    """Apply one change to the expert review list: (HTTP status, the whole list with job states, or an error). A task
    newly moved into review without fairness notes gets a Claude analysis job; on a machine that only shows the website's
    list, the task is uploaded and a request is sent instead."""
    try:
        if path == "/api/review/add" and expert_review.is_copy():
            review_sync.request_review(body.get("key"), str(body.get("label") or body.get("key")))
            return HTTPStatus.OK, review_list()
        REVIEW_ACTIONS[path](body)
        if path == "/api/review/add":
            start_analysis_if_missing(body.get("key"))
            review_sync.wake.set()          # upload its files now
        return HTTPStatus.OK, review_list()
    except ExpertReviewError as e:
        return HTTPStatus.BAD_REQUEST, {"error": str(e)}


def review_list():
    """The review list for the page: with each job's status, how the tasks' uploads stand, and the tasks that wait to
    be added on the website's machine."""
    review = expert_review.load_review()
    if not expert_review.is_copy():         # a copy came with the statuses its owner saw
        review_jobs.attach_job_status(review)
    return {**review, "uploads": review_sync.upload_states if review_sync else {}, "requested": list(read_pending())}


def start_analysis_if_missing(key):
    """Start Claude's analysis of a review task that has no fairness notes and no analysis yet."""
    entry = expert_review.find_entry(expert_review.load_review(), key)
    if entry and not entry.get("fairness_notes") and not any(job["kind"] == "analysis" for job in entry.get("jobs", [])):
        review_jobs.start_job("analysis", review_context.build_context(entry, state()["runs"]))


def review_job_reply(body):
    """(HTTP status, the review list) after starting an analysis or re-author job on one review task."""
    entry = expert_review.find_entry(expert_review.load_review(), str(body.get("key", "")))
    run_id = body.get("run")
    if expert_review.is_copy():
        return HTTPStatus.BAD_REQUEST, {"error": "this is a copy of the review list; start jobs on the website"}
    if entry is None:
        return HTTPStatus.BAD_REQUEST, {"error": "not in the review list"}
    if run_id is not None and not (isinstance(run_id, str) and SAFE_ID_PATTERN.match(run_id)):
        return HTTPStatus.BAD_REQUEST, {"error": "bad run id"}
    try:
        review_jobs.start_job(body.get("kind"), review_context.build_context(entry, state()["runs"], run_id))
    except ExpertReviewError as e:
        return HTTPStatus.BAD_REQUEST, {"error": str(e)}
    return HTTPStatus.OK, review_list()


def review_chat_reply(body):
    """(HTTP status, Claude's reply) for one review-chat message about a task in review."""
    entry = expert_review.find_entry(expert_review.load_review(), str(body.get("key", "")))
    message, session_id = str(body.get("message", "")).strip(), body.get("session_id") or None
    if entry is None:
        return HTTPStatus.BAD_REQUEST, {"error": "not in the review list"}
    if session_id and not SESSION_ID_PATTERN.match(session_id):
        return HTTPStatus.BAD_REQUEST, {"error": "bad session id"}
    if not message or len(message) > DIAGNOSE_MESSAGE_MAX_CHARS:
        return HTTPStatus.BAD_REQUEST, {"error": f"message must be 1-{DIAGNOSE_MESSAGE_MAX_CHARS} characters"}
    try:
        return HTTPStatus.OK, review_claude.answer(review_context.build_context(entry, state()["runs"]), message, session_id)
    except DiagnoseError as e:
        return HTTPStatus.BAD_GATEWAY, {"error": str(e)}


CLAUDE_QUESTIONS = {"/api/diagnose": diagnose_reply, "/api/board/explain": explain_reply, "/api/review/chat": review_chat_reply}


# ---- HTTP server -------------------------------------------------------------------------------------------
class DashboardRequestHandler(BaseHTTPRequestHandler):
    """Serves the page and its JSON API."""
    visitor = LOCAL_VISITOR

    def log_message(self, *args):
        """Silence the per-request access log."""

    def send_body(self, status, body, content_type=JSON_CONTENT_TYPE):
        """Send bytes as-is, or anything else as JSON, uncached."""
        payload = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        is_compressed = len(payload) > COMPRESS_ABOVE_BYTES and "gzip" in self.headers.get("Accept-Encoding", "")
        if is_compressed:
            payload = gzip.compress(payload, COMPRESSION_LEVEL)
        self.send_response(status)
        if is_compressed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        """/ (the page and its parts), /api/state?have= (the version the page already has), /api/task?run=&task=, /api/render?run=&task=&file=, /api/log,
        /api/review, /api/answer?id= (Claude's answer to a question asked by POST), /api/board?run= (the board viewer's data; built on first use, which takes some seconds),
        /api/bundle?run= and /api/bundle/file?run=&path= (an outside run's task bundle)."""
        url = urlparse(self.path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.path == "/":
            with open(PAGE_PATH, "rb") as handle:
                return self.send_body(HTTPStatus.OK, handle.read(), HTML_CONTENT_TYPE)
        if url.path in PAGE_PARTS:
            with open(os.path.join(os.path.dirname(PAGE_PATH), url.path[1:]), "rb") as handle:
                return self.send_body(HTTPStatus.OK, handle.read(), PAGE_PARTS[url.path])
        if url.path == "/api/state":
            return self.send_body(HTTPStatus.OK, polled_state(self.visitor, query.get("have")))
        if url.path == "/api/task":
            return self.send_task_detail(query.get("run", ""), query.get("task", ""))
        if url.path == "/api/render":
            return self.send_board_render(query.get("run", ""), query.get("task", ""), query.get("file", ""))
        if url.path == "/api/log":
            return self.send_body(HTTPStatus.OK, {"log": launch_log_tail()})
        if url.path == "/api/review":
            return self.send_body(HTTPStatus.OK, review_list())
        if url.path == "/api/answer":
            return self.send_answer(query.get("id", ""))
        if url.path == "/api/board":
            return self.send_board_view(query.get("run", ""))
        if url.path in ("/api/bundle", "/api/bundle/file"):
            return self.send_bundle(url.path, query.get("run", ""), query.get("path", ""))
        self.send_body(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def send_task_detail(self, run_id, task_id):
        """The detail of one task, after checking both ids are plain names."""
        if not (SAFE_ID_PATTERN.match(run_id) and SAFE_ID_PATTERN.match(task_id)):
            return self.send_body(HTTPStatus.BAD_REQUEST, {"error": "bad id"})
        self.send_body(HTTPStatus.OK, task_detail(run_id, task_id))

    def send_bundle(self, path, run_id, relative_path):
        """An outside run's bundle file list, or one file of it, after checking the run id is a plain name."""
        if not SAFE_ID_PATTERN.match(run_id):
            return self.send_body(HTTPStatus.BAD_REQUEST, {"error": "bad id"})
        if path == "/api/bundle":
            return self.send_body(*bundle_files_reply(run_id))
        self.send_body(*bundle_file_reply(run_id, relative_path))

    def send_answer(self, answer_id):
        """Claude's answer once it is there, for the owner only."""
        if not self.visitor.is_owner:
            return self.send_body(HTTPStatus.FORBIDDEN, {"error": "not available to you on the website"})
        self.send_body(*background_answers.collect(answer_id))

    def send_board_view(self, run_id):
        """An outside run's board view, after checking the run id is a plain name."""
        if not SAFE_ID_PATTERN.match(run_id):
            return self.send_body(HTTPStatus.BAD_REQUEST, {"error": "bad id"})
        self.send_body(*board_view_reply(run_id))

    def send_board_render(self, run_id, task_id, file_name):
        """One SVG from a task's board_render folder, after checking every part of the path is a plain name."""
        if not (SAFE_ID_PATTERN.match(run_id) and SAFE_ID_PATTERN.match(task_id)
                and BOARD_RENDER_FILE_PATTERN.match(file_name)):
            return self.send_body(HTTPStatus.BAD_REQUEST, {"error": "bad name"})
        content = read_board_render(run_id, task_id, file_name)
        if content is None:
            return self.send_body(HTTPStatus.NOT_FOUND, {"error": "not found"})
        self.send_body(HTTPStatus.OK, content, SVG_CONTENT_TYPE)

    def do_POST(self):
        """/api/launch, /api/stop, /api/diagnose, /api/board/explain, /api/fetch, the /api/review/* edits, /api/review/job (analysis or
        re-author job) and /api/review/chat, from this page only."""
        if self.is_cross_origin():
            return self.send_body(HTTPStatus.FORBIDDEN, {"error": "cross-origin request refused"})
        if not self.visitor.may_post(self.path):
            return self.send_body(HTTPStatus.FORBIDDEN, {"error": "not available to you on the website"})
        body_length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= body_length <= BODY_MAX_BYTES:
            return self.send_body(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "request too large"})
        try:
            body = json.loads(self.rfile.read(body_length) or b"{}")
        except ValueError:
            return self.send_body(HTTPStatus.BAD_REQUEST, {"error": "bad json"})
        if self.path == "/api/launch":
            return self.send_body(*launch(body))
        if self.path == "/api/stop":
            return self.send_body(*stop())
        if self.path in CLAUDE_QUESTIONS:
            ask = CLAUDE_QUESTIONS[self.path]
            return self.send_body(HTTPStatus.ACCEPTED, {"answer_id": background_answers.start(lambda: ask(body))})
        if self.path == "/api/fetch":
            return self.send_body(*fetch_reply(body))
        if self.path == "/api/review/job":
            return self.send_body(*review_job_reply(body))
        if self.path in REVIEW_ACTIONS:
            return self.send_body(*review_reply(self.path, body))
        self.send_body(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def is_cross_origin(self):
        """Whether the request came from a page on another host (it may start processes, so refuse those)."""
        origin = self.headers.get("Origin")
        return bool(origin) and urlparse(origin).hostname not in LOCAL_ORIGIN_HOSTS


class SiteRequestHandler(DashboardRequestHandler):
    """The same page for the web: every request must carry a valid sign-in, which decides what it may do."""
    access = None                           # the SiteAccess that checks sign-ins; set once by serve_site

    def do_GET(self):
        """As on the machine, for signed-in visitors only."""
        if self.sign_in():
            super().do_GET()

    def do_POST(self):
        """As on the machine, for signed-in visitors only and limited to what each may do."""
        if self.sign_in():
            super().do_POST()

    def sign_in(self):
        """Set the visitor from the request's signed identity; answers 403 and returns False when there is none."""
        try:
            self.visitor = self.access.visitor(self.headers)
            return True
        except SiteAccessError as e:
            self.send_body(HTTPStatus.FORBIDDEN, {"error": str(e)})
            return False

    def is_cross_origin(self):
        """Whether the request came from anywhere but the site's own page (browsers name the page on every POST)."""
        return urlparse(self.headers.get("Origin") or "").hostname != self.access.hostname

    def end_headers(self):
        """Add the headers that keep other sites from framing the page."""
        for name, value in SITE_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()


def serve_site():
    """Serve the website's port beside the local one, in this process so both share the same file locks."""
    SiteRequestHandler.access = SiteAccess.load()
    site_server = ThreadingHTTPServer((BIND_HOST, SiteRequestHandler.access.port), SiteRequestHandler)
    threading.Thread(target=site_server.serve_forever, daemon=True).start()
    print(f"Website for {SiteRequestHandler.access.hostname}: port {SiteRequestHandler.access.port}, sign-in required", flush=True)
    threading.Thread(target=job_readiness.print_report, daemon=True).start()    # its checks can take a while


def main():
    """Parse the options and serve the dashboard on 127.0.0.1 until interrupted."""
    global env_file, review_sync
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--env", default=DEFAULT_ENV_FILE)
    parser.add_argument("--site", action="store_true", help="also serve the website (settings in configs/site.env)")
    args = parser.parse_args()
    env_file = args.env
    if args.site:
        try:
            serve_site()
        except SiteAccessError as e:
            parser.error(str(e))
    review_sync = ReviewSync(Cfg.load(), run_archive, lambda: state()["runs"], start_analysis_if_missing,
                             SiteRequestHandler.access.hostname if args.site else None)
    review_sync.start()
    print(f"EE RLVR dashboard: http://{BIND_HOST}:{args.port}", flush=True)
    threading.Thread(target=state, daemon=True).start()    # read every attempt file now, not on the first page load
    ThreadingHTTPServer((BIND_HOST, args.port), DashboardRequestHandler).serve_forever()


if __name__ == "__main__":
    main()
