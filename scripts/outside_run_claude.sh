#!/bin/bash
# One outside-harness attempt on any bundle:
#   bash outside_run_claude.sh BUNDLE_DIR MODEL PORT TAG COST_CAP MAX_TURNS MAX_TOKENS TIMEOUT_S ENV_SECTION_FILE
# Starts a pod bridge, runs headless Claude Code under the limits, pulls the deliverable, grades it with the task's
# own grader and prints one summary. Everything for the attempt lands in $OUTSIDE_RUNS_DIR/TAG.
# Run it from the repository root: BUNDLE_DIR is read from the current folder and from the repository root.
#
# Environment:
#   OUTSIDE_HELPERS_DIR  folder holding watchdog_gen.py and limiter_gen.py
#                        (default: this scripts/ folder, if both files are there)
#   OUTSIDE_RUNS_DIR     folder for the run folders (default: $OUTSIDE_HELPERS_DIR/runs)
set -u

BUNDLE_DIR=$1
MODEL=$2
PORT=$3
TAG=$4
COST_CAP_USD=${5:-10.0}
MAX_TURNS=${6:-80}
MAX_OUTPUT_TOKENS_TOTAL=${7:-300000}
TASK_TIMEOUT_S=${8:-2400}
ENV_SECTION_FILE=${9}
TASK_ID=$(basename "$BUNDLE_DIR")

SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPTS_DIR")"
REPO_PYTHON=".venv/bin/python"                     # relative to REPO_ROOT
WATCHDOG_HELPER="watchdog_gen.py"                  # same arguments as outside_watchdog_claude.py
LIMITER_HELPER="limiter_gen.py"                    # same arguments as outside_limiter_claude.py
CLAUDE_CODE_BUILD="2.1.330/4262a1273231"           # the desktop app's bundled CLI used for these runs
CLAUDE_BIN_PATH="$HOME/Library/Application Support/Claude/claude-code/$CLAUDE_CODE_BUILD/claude.app/Contents/MacOS/claude"
BRIDGE_URL="http://127.0.0.1:$PORT"
POD_EXEC_CURL_TIMEOUT_S=340                        # a little over the bridge's 300 s per-command cap
POD_PUT_CURL_TIMEOUT_S=60
BRIDGE_READY_ATTEMPTS=40
BRIDGE_READY_POLL_S=2
MAX_OUTPUT_TOKENS_PER_TURN=32000
COMMAND_TIMEOUT_S=300
WATCHDOG_START_DELAY_S=3                           # give the CLI time to create the event log
LIMITER_START_DELAY_S=5
DELIVERABLE_SETTLE_S=6                             # let the agent's last upload land before /finish
GRADE_TIMEOUT_S=1700
REASONING_EFFORT="high"
AGENT_PATH="/usr/bin:/bin:/usr/sbin:/sbin"         # the agent gets system tools only, no user installs
POD_RESOURCES_JSON='{"cpus": 2, "memory": "2g", "network": "none"}'   # recorded for the audit; set by the pod spec
AGENT_PROMPT="Read TASK.md in this directory and carry out the task it describes."
FABLE_PRICE_JSON='{"in": 8.0, "cache_write": 10.0, "cache_read": 0.2, "out": 40.0}'   # USD per million tokens
OPUS_PRICE_JSON='{"in": 4.0, "cache_write": 5.0, "cache_read": 0.2, "out": 20.0}'

# Set HELPERS_DIR to the folder holding every named helper file, or exit with a clear message.
resolve_helpers_dir() {
  local helpers_dir="${OUTSIDE_HELPERS_DIR:-$SCRIPTS_DIR}"
  local helper
  for helper in "$@"; do
    if [ ! -f "$helpers_dir/$helper" ]; then
      echo "ERROR: $helper not found in '$helpers_dir'; set OUTSIDE_HELPERS_DIR to the folder holding: $*" >&2
      exit 1
    fi
  done
  HELPERS_DIR="$(cd "$helpers_dir" && pwd)"
}

# Write ./pod (run a command in the pod) and ./pod-put (upload a file) into the work folder.
write_pod_scripts() {
  printf '#!/bin/sh\nexec curl -s --max-time %s --data-binary "$1" "http://127.0.0.1:%s/exec"\n' \
    "$POD_EXEC_CURL_TIMEOUT_S" "$PORT" > "$WORK_DIR/pod"
  printf '#!/bin/sh\nexec curl -s --max-time %s --data-binary "@$1" "http://127.0.0.1:%s/put?path=$2"\n' \
    "$POD_PUT_CURL_TIMEOUT_S" "$PORT" > "$WORK_DIR/pod-put"
  chmod +x "$WORK_DIR/pod" "$WORK_DIR/pod-put"
}

# Price table for the limiter: Fable models cost twice the Opus list price.
price_json_for_model() {
  case $MODEL in
    *fable*) echo "$FABLE_PRICE_JSON" ;;
    *) echo "$OPUS_PRICE_JSON" ;;
  esac
}

write_limits_json() {
  echo "{\"task_id\": \"$TASK_ID\", \"model\": \"$MODEL\", \"reasoning_effort\": \"$REASONING_EFFORT\", \"max_turns\": $MAX_TURNS, \"max_output_tokens_total\": $MAX_OUTPUT_TOKENS_TOTAL, \"max_output_tokens_per_turn\": $MAX_OUTPUT_TOKENS_PER_TURN, \"max_budget_usd\": $COST_CAP_USD, \"task_timeout_sec\": $TASK_TIMEOUT_S, \"command_timeout_sec\": $COMMAND_TIMEOUT_S, \"pod_resources\": $POD_RESOURCES_JSON, \"price\": $(price_json_for_model)}" > "$OUT_DIR/limits.json"
}

# Start the pod bridge in the background and wait until it answers.
start_bridge() {
  (cd "$REPO_ROOT" && "$REPO_PYTHON" scripts/outside_bridge.py "$REPO_ROOT" "$BUNDLE_DIR" "$OUT_DIR" "$PORT" > "$OUT_DIR/bridge.log" 2>&1) &
  local attempt
  for attempt in $(seq 1 "$BRIDGE_READY_ATTEMPTS"); do
    ./pod 'true' 2>/dev/null | grep -q exit_code && break
    sleep "$BRIDGE_READY_POLL_S"
  done
}

# Start headless Claude Code with a clean environment, allowed only ./pod, ./pod-put and its own folder.
start_agent() {
  echo "$AGENT_PROMPT" | env -i HOME="$HOME" PATH="$AGENT_PATH" USER="$USER" \
    CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1 CLAUDE_CODE_MAX_OUTPUT_TOKENS="$MAX_OUTPUT_TOKENS_PER_TURN" "$CLAUDE_BIN_PATH" -p --model "$MODEL" \
    --effort "$REASONING_EFFORT" --tools "Bash,Read,Write,Edit" --permission-mode dontAsk \
    --allowedTools "Bash(./pod:*)" "Bash(./pod-put:*)" "Read(/$WORK_DIR/**)" "Edit(/$WORK_DIR/**)" "Write(/$WORK_DIR/**)" \
    --strict-mcp-config --setting-sources "" --output-format stream-json --verbose \
    > "$OUT_DIR/events.jsonl" 2> "$OUT_DIR/stderr.txt" &
  AGENT_PID=$!
  echo "$AGENT_PID" > "$OUT_DIR/pid"
}

start_watchdog_and_limiter() {
  (sleep "$WATCHDOG_START_DELAY_S"; python3 "$HELPERS_DIR/$WATCHDOG_HELPER" "$OUT_DIR/events.jsonl" "$OUT_DIR/LEAK.txt" \
    "$OUT_DIR/pid" "$WORK_DIR" > "$OUT_DIR/watchdog.log" 2>&1) &
  (sleep "$LIMITER_START_DELAY_S"; python3 "$HELPERS_DIR/$LIMITER_HELPER" "$OUT_DIR/limits.json" "$OUT_DIR/limits_state.json" \
    "$OUT_DIR/events.jsonl" "$OUT_DIR/pid" "$(cat "$OUT_DIR/start_epoch")" "$WORK_DIR" > "$OUT_DIR/limiter.log" 2>&1) &
}

# Ask the bridge for the deliverable, then grade it as the control "attempt" with the bundle's grader.
finish_and_grade() {
  sleep "$DELIVERABLE_SETTLE_S"
  curl -s -X POST "$BRIDGE_URL/finish" > /dev/null
  mkdir -p "$OUT_DIR/controls/attempt"
  cp "$OUT_DIR/deliverable/"* "$OUT_DIR/controls/attempt/" 2>/dev/null
  cd "$REPO_ROOT" && "$REPO_PYTHON" scripts/grade_controls.py "$BUNDLE_DIR" "$OUT_DIR/controls" \
    --timeout "$GRADE_TIMEOUT_S" --json "$OUT_DIR/grade.json" > "$OUT_DIR/grade.log" 2>&1
}

print_summary() {
  python3 - "$OUT_DIR" "$TAG" <<'PY'
import json, os, sys
out_dir, tag = sys.argv[1], sys.argv[2]
def read_json(name, default):
    path = os.path.join(out_dir, name)
    return json.load(open(path)) if os.path.exists(path) else default
limits_state = read_json("limits_state.json", {})
attempt_grade = read_json("grade.json", {}).get("attempt", {})
leak_path = os.path.join(out_dir, "LEAK.txt")
leak = open(leak_path).read()[:200] if os.path.exists(leak_path) else "none"
print("RUN", tag, "| limits:", limits_state, "| leak:", leak)
print("GRADE passed =", attempt_grade.get("passed"), "reward =", attempt_grade.get("reward"), attempt_grade.get("benchmark_reward"))
for check in attempt_grade.get("checks", []):
    print("   ", check["name"], check["passed"], "|", str(check.get("detail"))[:170])
PY
}

resolve_helpers_dir "$WATCHDOG_HELPER" "$LIMITER_HELPER"
RUNS_DIR="${OUTSIDE_RUNS_DIR:-$HELPERS_DIR/runs}"
mkdir -p "$RUNS_DIR" && RUNS_DIR="$(cd "$RUNS_DIR" && pwd)"    # absolute: the script changes folder later
RUN_DIR="$RUNS_DIR/$TAG"
WORK_DIR="$RUN_DIR/work"
OUT_DIR="$RUN_DIR/out"

rm -rf "$RUN_DIR"
mkdir -p "$WORK_DIR" "$OUT_DIR"
write_pod_scripts
{ cat "$BUNDLE_DIR/task_prompt.md"; cat "$ENV_SECTION_FILE"; } > "$WORK_DIR/TASK.md"
write_limits_json
cd "$WORK_DIR" || exit 1
start_bridge
date +%s > "$OUT_DIR/start_epoch"
start_agent
start_watchdog_and_limiter
wait "$AGENT_PID"
finish_and_grade
print_summary
