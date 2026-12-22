#!/bin/bash
# One outside-harness attempt with Claude Fable 5.2 through the Claude Code CLI on any bundle,
# mirroring run_codex_local.sh + agy runner's 3 hand-in turns & flag-and-monitor watchdog flow:
#
#   bash run_claude_local.sh BUNDLE_DIR PORT TAG COST_CAP [MAX_TURNS] [HAND_IN_TURNS] [MAX_TOKENS] [TIMEOUT_S] [ENV_FILE] [MODEL] [EFFORT]
#
# Defaults:
#   COST_CAP=18.0, MAX_TURNS=80, HAND_IN_TURNS=3, MAX_TOKENS=300000, TIMEOUT_S=7200,
#   ENV_FILE=<BUNDLE_DIR>/../env_claude.md, MODEL=claude-fable-5-2, EFFORT=high
#
# Steps: work folder and TASK.md -> pod bridge -> main Claude Code session (+ watchdog and limiter) ->
# optional hand-in session when a cap was reached -> /finish -> grade -> attempt_summary.json.
#
# Environment:
#   OUTSIDE_HELPERS_DIR  folder holding watchdog_eda.py and limiter.py (the two-mode watchdog and limiter);
#                        default: this scripts/ folder, if both files are there
#   OUTSIDE_RUNS_DIR     folder for the run folders (default: $OUTSIDE_HELPERS_DIR/runs)
#   HANDIN_COST_CAP, HANDIN_TIMEOUT_S, HANDIN_MAX_TOKENS   limits of the hand-in session
#   CLAUDE_BIN           Claude Code binary (default: `claude` on PATH, else the desktop app's newest copy)
#   ANTHROPIC_API_KEY    when set, the CLI login check is skipped
set -uo pipefail
# A file breaker_loop/holds/<TAG> stops this attempt before it starts (the loop then records it as void).
HOLD_FILE="$(cd "$(dirname "$0")/.." && pwd)/holds/$3"
if [ -f "$HOLD_FILE" ]; then echo "held by $HOLD_FILE"; exit 3; fi

USAGE="Usage: bash run_claude_local.sh BUNDLE_DIR PORT TAG [COST_CAP] [MAX_TURNS] [HAND_IN_TURNS] [MAX_TOKENS] [TIMEOUT_S] [ENV_FILE] [MODEL] [EFFORT]"
MIN_ARGUMENT_COUNT=3
if [ "$#" -lt "$MIN_ARGUMENT_COUNT" ]; then
  echo "$USAGE" >&2
  exit 1
fi

BUNDLE_DIR=$1
PORT=$2
TAG=$3
COST_CAP_USD=${4:-18.0}
MAX_TURNS=${5:-80}
HAND_IN_TURNS=${6:-3}
MAX_OUTPUT_TOKENS_TOTAL=${7:-300000}
TASK_TIMEOUT_S=${8:-7200}
ENV_FILE=${9:-$(dirname "$BUNDLE_DIR")/env_claude.md}
MODEL=${10:-claude-fable-5-2}
REASONING_EFFORT=${11:-high}

HANDIN_COST_CAP_USD=${HANDIN_COST_CAP:-3.0}
HANDIN_TIMEOUT_S=${HANDIN_TIMEOUT_S:-600}
HANDIN_MAX_OUTPUT_TOKENS=${HANDIN_MAX_TOKENS:-100000}

SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$HOME/ee-rlvr-project"
REPO_PYTHON=".venv/bin/python"                     # relative to REPO_ROOT
WATCHDOG_HELPER="watchdog_eda.py"
LIMITER_HELPER="limiter.py"
TAG_PATTERN='^[A-Za-z0-9._-]+$'                    # TAG names a folder that is wiped: no path traversal
CLAUDE_APP_SEARCH_DIR="$HOME/Library/Application Support/Claude/claude-code"
MIN_CLAUDE_VERSION="2.1.321"
BRIDGE_URL="http://127.0.0.1:$PORT"
POD_EXEC_CURL_TIMEOUT_S=340                        # a little over the bridge's 300 s per-command cap
POD_PUT_CURL_TIMEOUT_S=60
CLEANUP_FINISH_TIMEOUT_S=20
FINISH_TIMEOUT_S=60
BRIDGE_READY_ATTEMPTS=45
BRIDGE_READY_POLL_S=2
MAX_OUTPUT_TOKENS_PER_TURN=64000
COMMAND_TIMEOUT_S=300
SUBAGENT_EFFORT="low"
WATCHDOG_START_DELAY_S=2                           # give the CLI time to create the event log
LIMITER_START_DELAY_S=4
DELIVERABLE_SETTLE_S=3                             # let the agent's last upload land before /finish
GRADE_TIMEOUT_S=900
# Experiments may widen these (e.g. web access); solver ladder runs keep the defaults.
AGENT_TOOLS="${SOLVER_AGENT_TOOLS:-Bash,Read,Write,Edit}"
# The agent's shell runs on this computer: process-killing commands are denied after Opus's `pkill -f cat` (12-02)
# took down its own bridge, Docker Desktop and every other run. Hung pod commands end at the bridge's per-command cap.
HOST_PROCESS_KILL_RULES="Bash(kill:*),Bash(pkill:*),Bash(killall:*)"
DISALLOWED_TOOLS="${SOLVER_DISALLOWED_TOOLS:-WebSearch,WebFetch,Agent,Task},$HOST_PROCESS_KILL_RULES"
AGENT_PROMPT="Read TASK.md in this directory and carry out the task it describes."
# Resume: RESUME_SESSION=<Claude session id> continues a stopped main session in the same run folder (paused for the
# plan's usage limit, or cut off). A fresh pod gets the last saved deliverable, and the caps become what was left.
RESUME_SESSION="${RESUME_SESSION:-}"
DEFAULT_RESUME_PROMPT="Your session was paused and is now resumed on a fresh sandbox pod. Your last saved deliverable files were uploaded into the new pod's workspace; anything else you created in the pod (scratch files, caches) is gone, while the files in this local folder are unchanged. Your remaining budget is in RESUME.md in this folder. Continue the task from where you stopped."
RESUME_PROMPT="${RESUME_PROMPT:-$DEFAULT_RESUME_PROMPT}"   # override when the scratch files were restored too
HANDIN_PROMPT="Your main budget is used up. You have ${HAND_IN_TURNS} final hand-in replies for one purpose only: stop exploring and immediately write/upload your best current result into the deliverable via ./pod or ./pod-put now, even if it is incomplete or imperfect, then summarize what you delivered. Partial work is graded for progress; an untouched deliverable shows none."
# Start the CLI in its own session (process group) so the watchdog and limiter can stop it with all its children.
SETSID_EXEC_PY='import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])'
# Official list prices in USD per million tokens; the cost cap is applied at the price of the model being run.
FABLE_52_PRICE_JSON='{"in": 8.0, "out": 40.0, "cache_write_5m": 10.0, "cache_write_1h": 16.0, "cache_read": 0.2}'
OPUS_55_PRICE_JSON='{"in": 4.0, "out": 20.0, "cache_write_5m": 5.0, "cache_write_1h": 8.0, "cache_read": 0.2}'
case "$MODEL" in
  claude-opus-5-5|claude-opus-5-6|opus) PRICE_JSON=$OPUS_55_PRICE_JSON ;;   # Opus 5.6 kept the 5.5 list prices
  claude-fable-5-2) PRICE_JSON=$FABLE_52_PRICE_JSON ;;
  *) echo "ERROR: no list price recorded for model '$MODEL'" >&2; exit 1 ;;
esac
# Recorded for auditability: the live pod's hostname, KiCad version and cgroup CPU/memory limits.
POD_ATTESTATION_COMMAND='python3 -c "import json,os,subprocess; print(json.dumps({\"hostname\":os.uname().nodename,\"kicad\":subprocess.getoutput(\"kicad-cli --version\").strip(),\"cpu_max\":open(\"/sys/fs/cgroup/cpu.max\").read().strip() if os.path.exists(\"/sys/fs/cgroup/cpu.max\") else \"n/a\",\"mem_max\":open(\"/sys/fs/cgroup/memory.max\").read().strip() if os.path.exists(\"/sys/fs/cgroup/memory.max\") else \"n/a\"}))"'

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

validate_inputs() {
  [[ "$TAG" =~ $TAG_PATTERN ]] || fail "invalid TAG '$TAG' (allowed: [A-Za-z0-9._-]+)"
  if [ -z "$ENV_FILE" ] || [ ! -f "$ENV_FILE" ]; then
    fail "ENV_FILE not found: '$ENV_FILE'"
  fi
  [ -f "$BUNDLE_DIR/task_prompt.md" ] || fail "bundle task_prompt.md not found in '$BUNDLE_DIR'"
}

# Set HELPERS_DIR to the folder holding every named helper file, or exit with a clear message.
resolve_helpers_dir() {
  local helpers_dir="${OUTSIDE_HELPERS_DIR:-$SCRIPTS_DIR}"
  local helper
  for helper in "$@"; do
    [ -f "$helpers_dir/$helper" ] || fail "$helper not found in '$helpers_dir'; set OUTSIDE_HELPERS_DIR to the folder holding: $*"
  done
  HELPERS_DIR="$(cd "$helpers_dir" && pwd)"
}

# Set CLAUDE_BIN_PATH: $CLAUDE_BIN, else `claude` on PATH, else the newest copy inside the desktop app.
find_claude_cli() {
  if [ -n "${CLAUDE_BIN:-}" ] && [ -x "$CLAUDE_BIN" ]; then
    CLAUDE_BIN_PATH="$CLAUDE_BIN"
  elif command -v claude >/dev/null 2>&1; then
    CLAUDE_BIN_PATH="$(command -v claude)"
  else
    CLAUDE_BIN_PATH="$(find "$CLAUDE_APP_SEARCH_DIR" -name claude -type f 2>/dev/null | sort | tail -1)"
  fi
  if [ -z "$CLAUDE_BIN_PATH" ] || [ ! -x "$CLAUDE_BIN_PATH" ]; then
    fail "claude CLI binary not found (set CLAUDE_BIN or install Claude Code)"
  fi
}

require_min_claude_version() {
  local version_output
  version_output="$("$CLAUDE_BIN_PATH" --version 2>&1 | head -1)"
  python3 - "$version_output" "$MIN_CLAUDE_VERSION" <<'PY' || exit 1
import re, sys
version_output, min_version = sys.argv[1], tuple(int(part) for part in sys.argv[2].split("."))
match = re.search(r"(\d+)\.(\d+)\.(\d+)", version_output)
if not match:
    print(f"ERROR: could not parse claude --version output: {version_output}", file=sys.stderr)
    sys.exit(1)
version = tuple(int(part) for part in match.groups())
if version < min_version:
    print(f"ERROR: claude version {version} < {min_version}", file=sys.stderr)
    sys.exit(1)
PY
}

# Without an API key the CLI must be logged in to a subscription.
require_claude_login() {
  [ -z "${ANTHROPIC_API_KEY:-}" ] || return 0
  local auth_json
  auth_json="$("$CLAUDE_BIN_PATH" auth status --json 2>&1 || true)"
  python3 - "$auth_json" <<'PY' || exit 1
import json, sys
try:
    auth_status = json.loads(sys.argv[1])
except Exception:
    print(f"ERROR: claude auth status --json failed: {sys.argv[1][:300]}", file=sys.stderr)
    sys.exit(1)
if not auth_status.get("loggedIn"):
    print(f"ERROR: claude CLI is not logged in: {auth_status}", file=sys.stderr)
    sys.exit(1)
PY
}

# Release the bridge pod on unexpected exit or interrupt (unless /finish already did).
cleanup() {
  if [ "$IS_BRIDGE_FINISHED" -eq 0 ] && [ -n "$BRIDGE_PID" ]; then
    curl -s --max-time "$CLEANUP_FINISH_TIMEOUT_S" -X POST "$BRIDGE_URL/finish" > /dev/null 2>&1 || true
    kill "$BRIDGE_PID" 2>/dev/null || true
  fi
}

# Write ./pod (run a command in the pod) and ./pod-put (upload a file) into the work folder.
write_pod_scripts() {
  printf '#!/bin/sh\nexec curl -s --max-time %s --data-binary "$1" "http://127.0.0.1:%s/exec"\n' \
    "$POD_EXEC_CURL_TIMEOUT_S" "$PORT" > "$WORK_DIR/pod"
  printf '#!/bin/sh\nexec curl -s --max-time %s --data-binary "@$1" "http://127.0.0.1:%s/put?path=$2"\n' \
    "$POD_PUT_CURL_TIMEOUT_S" "$PORT" > "$WORK_DIR/pod-put"
  chmod +x "$WORK_DIR/pod" "$WORK_DIR/pod-put"
}

# TASK.md = the bundle's task prompt + the env file, with the {{...}} budget placeholders filled from the limits.
write_task_file() {
  python3 - "$BUNDLE_DIR/task_prompt.md" "$ENV_FILE" "$WORK_DIR/TASK.md" "$MAX_TURNS" "$HAND_IN_TURNS" \
    "$MAX_OUTPUT_TOKENS_TOTAL" "$COST_CAP_USD" "$TASK_TIMEOUT_S" "$HANDIN_COST_CAP_USD" "$HANDIN_TIMEOUT_S" \
    "$HANDIN_MAX_OUTPUT_TOKENS" <<'PY'
import sys
(task_prompt_path, env_file_path, task_file_path, max_turns, hand_in_turns, max_output_tokens, cost_cap_usd,
 timeout_s, handin_cost_cap_usd, handin_timeout_s, handin_max_output_tokens) = sys.argv[1:]
SECONDS_PER_MINUTE = 60.0
env_text = open(env_file_path).read()
placeholders = {
    "{{MAX_TURNS}}": max_turns,
    "{{HAND_IN_TURNS}}": hand_in_turns,
    "{{MAX_TOKENS}}": f"{int(max_output_tokens):,}",
    "{{COST_CAP}}": f"{float(cost_cap_usd):.2f}",
    "{{TIMEOUT_MIN}}": str(int(round(int(timeout_s) / SECONDS_PER_MINUTE))),
    "{{HANDIN_COST_CAP}}": f"{float(handin_cost_cap_usd):.2f}",
    "{{HANDIN_TIMEOUT_MIN}}": str(int(round(int(handin_timeout_s) / SECONDS_PER_MINUTE))),
    "{{HANDIN_MAX_TOKENS}}": f"{int(handin_max_output_tokens):,}",
}
for placeholder, value in placeholders.items():
    env_text = env_text.replace(placeholder, value)
with open(task_file_path, "w") as task_file:
    task_file.write(open(task_prompt_path).read().rstrip() + "\n\n" + env_text.lstrip())
PY
}

write_main_limits_json() {
  cat > "$OUT_DIR/limits.json" <<JSON
{
  "task_id": "$(basename "$BUNDLE_DIR")",
  "model": "$MODEL",
  "reasoning_effort": "$REASONING_EFFORT",
  "max_turns": $MAX_TURNS,
  "hand_in_turns": $HAND_IN_TURNS,
  "max_output_tokens_total": $MAX_OUTPUT_TOKENS_TOTAL,
  "max_output_tokens_per_turn": $MAX_OUTPUT_TOKENS_PER_TURN,
  "max_budget_usd": $COST_CAP_USD,
  "task_timeout_sec": $TASK_TIMEOUT_S,
  "hand_in_limits": {
    "max_turns": $HAND_IN_TURNS,
    "max_output_tokens_total": $HANDIN_MAX_OUTPUT_TOKENS,
    "max_budget_usd": $HANDIN_COST_CAP_USD,
    "task_timeout_sec": $HANDIN_TIMEOUT_S
  },
  "command_timeout_sec": $COMMAND_TIMEOUT_S,
  "price": $PRICE_JSON
}
JSON
}

write_handin_limits_json() {
  cat > "$OUT_DIR/handin/limits.json" <<JSON
{
  "task_id": "$(basename "$BUNDLE_DIR")",
  "model": "$MODEL",
  "reasoning_effort": "$REASONING_EFFORT",
  "max_turns": $HAND_IN_TURNS,
  "max_output_tokens_total": $HANDIN_MAX_OUTPUT_TOKENS,
  "max_budget_usd": $HANDIN_COST_CAP_USD,
  "task_timeout_sec": $HANDIN_TIMEOUT_S,
  "price": $PRICE_JSON
}
JSON
}

# Start the pod bridge in the background and wait until it answers; exit if it dies or never answers.
start_bridge() {
  (cd "$REPO_ROOT" && "$REPO_PYTHON" scripts/outside_bridge.py "$REPO_ROOT" "$BUNDLE_DIR" "$OUT_DIR" "$PORT" > "$OUT_DIR/bridge.log" 2>&1) &
  BRIDGE_PID=$!
  echo "$BRIDGE_PID" > "$OUT_DIR/bridge_pid"
  local attempt
  for attempt in $(seq 1 "$BRIDGE_READY_ATTEMPTS"); do
    kill -0 "$BRIDGE_PID" 2>/dev/null || fail "outside_bridge.py exited prematurely (see $OUT_DIR/bridge.log)"
    if (cd "$WORK_DIR" && ./pod 'true' 2>/dev/null | grep -q exit_code); then
      return 0
    fi
    sleep "$BRIDGE_READY_POLL_S"
  done
  fail "sandbox bridge did not become ready on port $PORT (see $OUT_DIR/bridge.log)"
}

record_pod_attestation() {
  (cd "$WORK_DIR" && ./pod "$POD_ATTESTATION_COMMAND") > "$OUT_DIR/pod_attestation.txt" 2>&1 || true
}

# Start one headless Claude Code session in the background; sets SESSION_PID.
# Arguments: PROMPT MAX_TURNS EVENTS_FILE [extra CLI arguments, e.g. --resume ID]
# stderr is appended, so the hand-in session adds to the main session's stderr.txt.
start_claude_session() {
  local prompt=$1 max_turns=$2 events_file=$3
  shift 3
  (
    cd "$WORK_DIR"
    unset CLAUDE_CODE_EFFORT_LEVEL
    # Blind solver: the run folder sits inside this repository, so without this the CLI loads the project's saved
    # memory notes, which describe hidden grader limits (found 12-15 on MARBLE-DQSB-1).
    export CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
    export CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1   # no git snapshot: commit subjects mention the graders
    export CLAUDE_CODE_SUBAGENT_EFFORT="$SUBAGENT_EFFORT"
    export CLAUDE_CODE_MAX_OUTPUT_TOKENS="$MAX_OUTPUT_TOKENS_PER_TURN"
    exec python3 -c "$SETSID_EXEC_PY" \
      "$CLAUDE_BIN_PATH" -p "$prompt" \
      "$@" \
      --model "$MODEL" \
      --effort "$REASONING_EFFORT" \
      --max-turns "$max_turns" \
      --output-format stream-json \
      --verbose \
      --permission-mode dontAsk \
      --tools "$AGENT_TOOLS" \
      --disallowedTools "$DISALLOWED_TOOLS" \
      --allowedTools "$AGENT_TOOLS" \
      --disable-slash-commands \
      --strict-mcp-config \
      --setting-sources "" \
      < /dev/null > "$events_file" 2>> "$OUT_DIR/stderr.txt"
  ) &
  SESSION_PID=$!
}

# Start the watchdog on an event log; sets WATCHDOG_PID. Arguments: EVENTS_FILE PIDFILE LOG_FILE
start_watchdog() {
  local events_file=$1 pid_file=$2 log_file=$3
  (sleep "$WATCHDOG_START_DELAY_S"; python3 "$HELPERS_DIR/$WATCHDOG_HELPER" --claude "$events_file" "$OUT_DIR" "$pid_file" "$WORK_DIR" > "$log_file" 2>&1) &
  WATCHDOG_PID=$!
}

# Start the limiter; sets LIMITER_PID. Arguments: LOG_FILE then the limiter's own arguments after --claude.
start_limiter() {
  local log_file=$1
  shift
  (sleep "$LIMITER_START_DELAY_S"; python3 "$HELPERS_DIR/$LIMITER_HELPER" --claude "$@" > "$log_file" 2>&1) &
  LIMITER_PID=$!
}

# With DASHBOARD_TITLE set (the task's title), show this attempt live in the dashboard; it keeps running until the
# attempt is graded (scripts/outside_run_to_dashboard.py --follow).
start_dashboard_follower() {
  [[ -n "${DASHBOARD_TITLE:-}" ]] || return 0
  (cd "$REPO_ROOT" && "$REPO_ROOT/.venv/bin/python" scripts/outside_run_to_dashboard.py "$OUT_DIR" \
    --title "$DASHBOARD_TITLE" --follow > "$OUT_DIR/dashboard_follow.log" 2>&1) &
}

# Main phase: up to MAX_TURNS replies, watched by the watchdog and limiter. Sets MAIN_RC, WATCHDOG_RC, LIMITER_RC.
run_main_phase() {
  date +%s > "$OUT_DIR/start_epoch"
  local start_epoch
  start_epoch="$(cat "$OUT_DIR/start_epoch")"
  if [ -n "$RESUME_SESSION" ]; then
    start_claude_session "$RESUME_PROMPT" "$MAX_TURNS" "$OUT_DIR/events.jsonl" --resume "$RESUME_SESSION"
  else
    start_claude_session "$AGENT_PROMPT" "$MAX_TURNS" "$OUT_DIR/events.jsonl"
  fi
  echo "$SESSION_PID" > "$OUT_DIR/pid"
  start_watchdog "$OUT_DIR/events.jsonl" "$OUT_DIR/pid" "$OUT_DIR/watchdog.log"
  start_limiter "$OUT_DIR/limiter.log" "$OUT_DIR/limits.json" "$OUT_DIR/limits_state.json" "$OUT_DIR/events.jsonl" \
    "$OUT_DIR/pid" "$start_epoch" "$WORK_DIR"
  start_dashboard_follower
  MAIN_RC=0
  wait "$SESSION_PID" || MAIN_RC=$?
  WATCHDOG_RC=0
  wait "$WATCHDOG_PID" || WATCHDOG_RC=$?
  LIMITER_RC=0
  wait "$LIMITER_PID" || LIMITER_RC=$?
  echo "{\"main_rc\": $MAIN_RC, \"watchdog_rc\": $WATCHDOG_RC, \"limiter_rc\": $LIMITER_RC}" > "$OUT_DIR/exit_codes.json"
}

# Print 1 when the main phase hit a cap (STOP.txt from the limiter, or the CLI's own max-turns stop) and no leak.
needs_handin() {
  if [ -f "$OUT_DIR/LEAK.txt" ] || ! [ "$HAND_IN_TURNS" -gt 0 ]; then
    echo 0
    return
  fi
  if [ -f "$OUT_DIR/STOP.txt" ]; then
    # Same rule as our harness (SOLVER_WRAPUP_TURNS) and the agy runner: hand-in replies follow only the turn or
    # output-token limit; the cost cap and the time limit end the attempt as it stands.
    if grep -qE "^(max_turns|max_output_tokens_total)$" "$OUT_DIR/STOP.txt"; then echo 1; else echo 0; fi
    return
  fi
  python3 - "$OUT_DIR/events.jsonl" "$MAX_TURNS" <<'PY'
import json, sys
events_path, max_turns = sys.argv[1], int(sys.argv[2])
result_subtype = ""
reply_ids = set()
try:
    for line in open(events_path):
        try: event = json.loads(line)
        except Exception: continue
        if event.get("type") == "assistant" and (event.get("message") or {}).get("id"):
            reply_ids.add(event["message"]["id"])
        if event.get("type") == "result":
            result_subtype = str(event.get("subtype") or "")
except FileNotFoundError:
    pass
print("1" if ("max_turns" in result_subtype or len(reply_ids) >= max_turns) else "0")
PY
}

# Print the session id of the first event that carries one ("" if none).
main_session_id() {
  python3 - "$OUT_DIR/events.jsonl" <<'PY'
import json, sys
session_id = ""
try:
    for line in open(sys.argv[1]):
        try: event = json.loads(line)
        except Exception: continue
        if event.get("session_id"):
            session_id = event["session_id"]
            break
except FileNotFoundError:
    pass
print(session_id)
PY
}

# Hand-in phase: resume the main session for up to HAND_IN_TURNS replies so the agent uploads its best result.
# Sets HANDIN_RC, HANDIN_WATCHDOG_RC, HANDIN_LIMITER_RC (0 when the phase does not run).
run_handin_phase() {
  HANDIN_RC=0
  HANDIN_WATCHDOG_RC=0
  HANDIN_LIMITER_RC=0
  [ "$(needs_handin)" = "1" ] || return 0
  local session_id
  session_id="$(main_session_id)"
  [ -n "$session_id" ] || return 0
  mkdir -p "$OUT_DIR/handin"
  local handin_start_epoch
  handin_start_epoch="$(date +%s)"
  write_handin_limits_json
  start_claude_session "$HANDIN_PROMPT" "$HAND_IN_TURNS" "$OUT_DIR/events_handin.jsonl" --resume "$session_id"
  echo "$SESSION_PID" > "$OUT_DIR/pid_handin"
  start_watchdog "$OUT_DIR/events_handin.jsonl" "$OUT_DIR/pid_handin" "$OUT_DIR/watchdog_handin.log"
  start_limiter "$OUT_DIR/limiter_handin.log" --handin "$OUT_DIR/handin/limits.json" "$OUT_DIR/handin/limits_state.json" \
    "$OUT_DIR/events_handin.jsonl" "$OUT_DIR/pid_handin" "$handin_start_epoch" "$WORK_DIR"
  wait "$SESSION_PID" || HANDIN_RC=$?
  wait "$WATCHDOG_PID" || HANDIN_WATCHDOG_RC=$?
  wait "$LIMITER_PID" || HANDIN_LIMITER_RC=$?
}

# last_message.txt = the last non-empty result or assistant text, from the hand-in log if it has one, else the main log.
write_last_message() {
  python3 - "$OUT_DIR" <<'PY'
import json, os, sys
out_dir = sys.argv[1]
def last_text(events_path):
    text = ""
    for line in open(events_path):
        try: event = json.loads(line)
        except Exception: continue
        if event.get("type") == "result" and isinstance(event.get("result"), str) and event["result"].strip():
            text = event["result"].strip()
        elif event.get("type") == "assistant":
            for block in (event.get("message") or {}).get("content", []):
                if isinstance(block, dict) and block.get("type") == "text" and block.get("text", "").strip():
                    text = block["text"].strip()
    return text
final_text = ""
for events_name in ("events_handin.jsonl", "events.jsonl"):
    events_path = os.path.join(out_dir, events_name)
    if not os.path.isfile(events_path):
        continue
    final_text = last_text(events_path)
    if final_text:
        break
open(os.path.join(out_dir, "last_message.txt"), "w").write(final_text + "\n")
PY
}

# Ask the bridge for the deliverable (strictly checked); grade it only if that worked and there was no leak.
finish_and_grade() {
  sleep "$DELIVERABLE_SETTLE_S"
  IS_FINISH_OK=0
  local finish_response
  finish_response="$(curl -sf --max-time "$FINISH_TIMEOUT_S" -X POST "$BRIDGE_URL/finish" 2>&1 || true)"
  if echo "$finish_response" | grep -q "finished"; then
    IS_FINISH_OK=1
    IS_BRIDGE_FINISHED=1
  fi
  echo "$finish_response" > "$OUT_DIR/finish_resp.txt"
  if [ "$IS_FINISH_OK" -eq 1 ] && [ ! -f "$OUT_DIR/LEAK.txt" ]; then
    mkdir -p "$OUT_DIR/controls/attempt"
    cp -r "$OUT_DIR/deliverable/"* "$OUT_DIR/controls/attempt/" 2>/dev/null || true
    (cd "$REPO_ROOT" && "$REPO_PYTHON" scripts/grade_controls.py "$BUNDLE_DIR" "$OUT_DIR/controls" \
      --timeout "$GRADE_TIMEOUT_S" --json "$OUT_DIR/grade.json" > "$OUT_DIR/grade.log" 2>&1) || true
  fi
}

# Write attempt_summary.json (status, usage of both phases, grade) and print it.
write_attempt_summary() {
  python3 - "$OUT_DIR" "$TAG" "$MAIN_RC" "$WATCHDOG_RC" "$LIMITER_RC" "$IS_FINISH_OK" <<'PY'
import json, os, sys
out_dir, tag = sys.argv[1], sys.argv[2]
main_rc, watchdog_rc, limiter_rc, is_finish_ok = (int(value) for value in sys.argv[3:7])
WATCHDOG_OK_CODES = (0, 2)          # 2 = stopped for a leak, which the status reports separately
DETAIL_PREVIEW_CHARS, LEAK_PREVIEW_CHARS, FINAL_PREVIEW_CHARS = 170, 250, 900
GRADER_INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"   # oracle error prefix for a void grade (time-out, killed run)

def out_path(*parts):
    return os.path.join(out_dir, *parts)
def read_json(*parts):
    return json.load(open(out_path(*parts))) if os.path.exists(out_path(*parts)) else {}
def read_stripped(*parts):
    return open(out_path(*parts)).read().strip() if os.path.exists(out_path(*parts)) else None

main_state = read_json("limits_state.json")
handin_state = read_json("handin", "limits_state.json")
attempt_grade = read_json("grade.json").get("attempt", {})
leak_text = read_stripped("LEAK.txt")
leak = leak_text[:LEAK_PREVIEW_CHARS] if leak_text is not None else None
# A STOP.txt written by the limiter names the cap that ended a phase; otherwise use its state file.
main_stop_text = read_stripped("STOP.txt")
stop_main = main_stop_text if main_stop_text is not None else (main_state.get("stopped_by") or "completed")
handin_stop_text = read_stripped("handin", "STOP.txt")
stop_handin = handin_stop_text if handin_stop_text is not None else (handin_state.get("stopped_by") or ("none" if not handin_state else "completed"))
flags_count = sum(1 for _ in open(out_path("FLAGS.jsonl"))) if os.path.exists(out_path("FLAGS.jsonl")) else 0

def both_phases(key):
    return main_state.get(key, 0) + handin_state.get(key, 0)
main_turns = main_state.get("turns", 0)
handin_turns = handin_state.get("turns", 0)
tokens = {"in": both_phases("input_tokens"), "out": both_phases("output_tokens"),
          "cache_w5m": both_phases("cache_write_5m_tokens"), "cache_w1h": both_phases("cache_write_1h_tokens"),
          "cache_read": both_phases("cache_read_tokens")}
api_equivalent_usd = round((main_state.get("api_equivalent_usd") or 0.0) + (handin_state.get("api_equivalent_usd") or 0.0), 4)
reported_costs = [cost for cost in (main_state.get("reported_total_cost_usd"), handin_state.get("reported_total_cost_usd")) if cost is not None]
reported_total_cost_usd = round(sum(reported_costs), 4) if reported_costs else None
wall_s = (main_state.get("elapsed_s") or 0) + (handin_state.get("elapsed_s") or 0)

def is_grade_void(grade):
    """True when the grader produced no result or reported an infrastructure failure: the design was not judged."""
    if not grade:
        return True
    return bool(grade.get("oracle_exception")) and any(
        GRADER_INFRASTRUCTURE_MARK in str(error) for error in grade.get("errors", []))

# Authoritative attempt status
is_infra_error = (not is_finish_ok or watchdog_rc not in WATCHDOG_OK_CODES or limiter_rc != 0
                  or (main_rc != 0 and stop_main == "completed" and main_turns == 0)
                  or is_grade_void(attempt_grade))
if leak:
    status = "invalid_leak"
elif is_infra_error:
    status = "infra_error"
elif attempt_grade.get("passed") is True:
    status = "pass"
else:
    status = "fail"
is_void = status in ("invalid_leak", "infra_error")

summary = {
    "tag": tag, "status": status, "main_turns": main_turns, "handin_turns": handin_turns,
    "stop_main": stop_main, "stop_handin": stop_handin, "wall_s": wall_s,
    "leak": leak, "flags_count": flags_count, "finish_ok": bool(is_finish_ok),
    "tokens": tokens,
    "largest_reply_tokens": max(main_state.get("largest_reply_tokens", 0), handin_state.get("largest_reply_tokens", 0)),
    "api_equivalent_usd": api_equivalent_usd, "reported_total_cost_usd": reported_total_cost_usd,
    "grade_passed": False if is_void else attempt_grade.get("passed"),
    "grade_reward": 0.0 if is_void else attempt_grade.get("reward"),
}
json.dump(summary, open(out_path("attempt_summary.json"), "w"), indent=2)

reported_text = f"${reported_total_cost_usd:.4f}" if reported_total_cost_usd is not None else "n/a"
print(f"RUN {tag} | status={status} | main_turns={main_turns} handin_turns={handin_turns} stop_main={stop_main} stop_handin={stop_handin} wall_s={wall_s} flags={flags_count} leak={leak or 'none'}")
print(f"TOKENS in={tokens['in']} out={tokens['out']} max_reply={summary['largest_reply_tokens']} cache_w5m={tokens['cache_w5m']} cache_w1h={tokens['cache_w1h']} cache_read={tokens['cache_read']}")
print(f"COST api_equivalent_usd=${api_equivalent_usd:.4f} reported_total_cost_usd={reported_text}")
print(f"GRADE passed={summary['grade_passed']} reward={summary['grade_reward']}")
for check in attempt_grade.get("checks", []):
    print(f"    {check['name']} value={check.get('value')} passed={check['passed']} | {str(check.get('detail', ''))[:DETAIL_PREVIEW_CHARS]}")
final_message = (read_stripped("last_message.txt") or "")[:FINAL_PREVIEW_CHARS]
print("FINAL:", final_message)
PY
}

# Resume only: keep the earlier part's logs as <name>.partN and print the part number used.
archive_previous_part() {
  local part=1
  while [ -e "$OUT_DIR/events.part$part.jsonl" ]; do part=$((part + 1)); done
  local name
  for name in events.jsonl limits_state.json limiter.log watchdog.log STOP.txt LEAK.txt exit_codes.json pid; do
    [ -e "$OUT_DIR/$name" ] && mv "$OUT_DIR/$name" "$OUT_DIR/${name%.*}.part$part.${name##*.}"
  done
  echo "$part"
}

# Print the remaining caps as shell assignments (a function of its own: bash 3.2 misparses a heredoc inside $(...)).
print_remaining_caps() {
  python3 - "$OUT_DIR" "$COST_CAP_USD" "$MAX_TURNS" "$MAX_OUTPUT_TOKENS_TOTAL" "$TASK_TIMEOUT_S" <<'PY'
import glob, json, os, sys
out_dir, cost_cap_usd, max_turns, max_tokens, timeout_s = sys.argv[1], float(sys.argv[2]), *map(int, sys.argv[3:])
MIN_TURNS, MIN_TIMEOUT_S = 1, 60
used = {"turns": 0, "api_equivalent_usd": 0.0, "output_tokens": 0, "elapsed_s": 0}
for path in glob.glob(os.path.join(out_dir, "limits_state.part*.json")):
    state = json.load(open(path))
    for key in used:
        used[key] += state.get(key) or 0
print(f"COST_CAP_USD={max(cost_cap_usd - used['api_equivalent_usd'], 0):.2f}")
print(f"MAX_TURNS={max(max_turns - used['turns'], MIN_TURNS)}")
print(f"MAX_OUTPUT_TOKENS_TOTAL={max(max_tokens - used['output_tokens'], 0)}")
print(f"TASK_TIMEOUT_S={max(timeout_s - used['elapsed_s'], MIN_TIMEOUT_S)}")
json.dump(used, open(os.path.join(out_dir, "resume_used_before.json"), "w"), indent=1)
PY
}

# Resume only: lower each cap by what the earlier parts used (their saved limiter states) and write RESUME.md.
reduce_caps_to_remaining() {
  local assignments
  assignments="$(print_remaining_caps)" || fail "could not read the earlier parts' usage"
  eval "$assignments"
  cat > "$WORK_DIR/RESUME.md" <<TEXT
# Resumed session: remaining budget
- Replies: $MAX_TURNS
- Output tokens: $MAX_OUTPUT_TOKENS_TOTAL
- Cost: \$$COST_CAP_USD at list prices
- Time: $((TASK_TIMEOUT_S / 60)) minutes
TEXT
}

# Resume only: upload every file of the last saved deliverable into the new pod's workspace.
restore_deliverable_to_pod() {
  local file
  for file in "$OUT_DIR/deliverable"/*; do
    [ -f "$file" ] || continue
    (cd "$WORK_DIR" && ./pod-put "$file" "$(basename "$file")") | grep -q "^wrote " \
      || fail "could not restore $(basename "$file") into the pod"
  done
}

validate_inputs
resolve_helpers_dir "$WATCHDOG_HELPER" "$LIMITER_HELPER"
RUNS_DIR="${OUTSIDE_RUNS_DIR:-$HELPERS_DIR/runs}"
RUN_DIR="$RUNS_DIR/$TAG"
WORK_DIR="$RUN_DIR/work"
OUT_DIR="$RUN_DIR/out"

find_claude_cli
require_min_claude_version
require_claude_login

BRIDGE_PID=""
IS_BRIDGE_FINISHED=0
trap cleanup EXIT INT TERM

if [ -n "$RESUME_SESSION" ]; then
  [ -d "$OUT_DIR/deliverable" ] || fail "nothing to resume: $OUT_DIR/deliverable is missing"
else
  rm -rf "$RUN_DIR"
fi
mkdir -p "$WORK_DIR" "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"                  # absolute: sessions and the bridge run in other folders
WORK_DIR="$(cd "$WORK_DIR" && pwd)"
write_pod_scripts
if [ -n "$RESUME_SESSION" ]; then
  echo "resuming session $RESUME_SESSION as part $(( $(archive_previous_part) + 1 ))"
  reduce_caps_to_remaining
else
  write_task_file
fi
write_main_limits_json
start_bridge
[ -n "$RESUME_SESSION" ] && restore_deliverable_to_pod
record_pod_attestation
run_main_phase
run_handin_phase
write_last_message
finish_and_grade
write_attempt_summary
