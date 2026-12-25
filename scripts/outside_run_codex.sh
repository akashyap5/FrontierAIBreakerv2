#!/bin/bash
# One outside-harness attempt with GPT through the Codex CLI on any bundle:
#   bash outside_run_codex.sh BUNDLE_DIR PORT TAG COST_CAP MAX_TURNS MAX_TOKENS TIMEOUT_S ENV_SECTION_FILE [MODEL] [EFFORT]
# Starts a pod bridge, runs `codex exec` under the limits, pulls the deliverable, grades it with the task's own
# grader and prints one summary. Everything for the attempt lands in $OUTSIDE_RUNS_DIR/TAG.
# Run it from the repository root: BUNDLE_DIR is read from the current folder and from the repository root.
#
# Environment:
#   OUTSIDE_HELPERS_DIR  folder holding watchdog_eda.py and limiter.py (default: this scripts/ folder, if both are there)
#   OUTSIDE_RUNS_DIR     folder for the run folders (default: $OUTSIDE_HELPERS_DIR/runs)
#   CODEX_BIN            Codex CLI to run (default: the ChatGPT app's, else `codex` on PATH)
#   CODEX_RESUME_SESSION Codex session id of a void attempt in the same TAG folder: continue that conversation on a
#                        fresh pod with the last saved deliverable uploaded, instead of starting over (12-18)
#   CODEX_RESUME_PROMPT  message sent on resume (default: DEFAULT_RESUME_PROMPT below)
set -u

BUNDLE_DIR=$1
PORT=$2
TAG=$3
COST_CAP_USD=$4
MAX_TURNS=$5
MAX_OUTPUT_TOKENS_TOTAL=$6
TASK_TIMEOUT_S=$7
ENV_SECTION_FILE=$8
MODEL=${9:-gpt-6.2-astra}
REASONING_EFFORT=${10:-high}

SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPTS_DIR")"
REPO_PYTHON=".venv/bin/python"                     # relative to REPO_ROOT
WATCHDOG_HELPER="watchdog_eda.py"                  # copied per run with this run's own folders allowed
LIMITER_HELPER="limiter.py"                        # same arguments as outside_limiter.py
CODEX_BIN_PATH="${CODEX_BIN:-/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex}"
[ -x "$CODEX_BIN_PATH" ] || CODEX_BIN_PATH="$(command -v codex || true)"      # no ChatGPT app: the installed Codex CLI
[ -n "$CODEX_BIN_PATH" ] || { echo "ERROR: Codex CLI not found (install it, or set CODEX_BIN)" >&2; exit 1; }
BRIDGE_URL="http://127.0.0.1:$PORT"
POD_EXEC_CURL_TIMEOUT_S=340                        # a little over the bridge's 300 s per-command cap
POD_PUT_CURL_TIMEOUT_S=60
BRIDGE_READY_ATTEMPTS=40
BRIDGE_READY_POLL_S=2
MAX_OUTPUT_TOKENS_PER_TURN=32000                   # recorded only: Codex 0.177 removed the model_max_output_tokens setting
COMMAND_TIMEOUT_S=300
WATCHDOG_START_DELAY_S=4                           # give the CLI time to create the event log
LIMITER_START_DELAY_S=6
DELIVERABLE_SETTLE_S=6                             # let the agent's last upload land before /finish
GRADE_TIMEOUT_S=1700
AGENT_PROMPT="Read TASK.md in this directory and carry out the task it describes."
POD_RESOURCES_JSON='{"cpus": 2, "memory": "2g", "network": "none"}'   # recorded for the audit; set by the pod spec
CODEX_RESUME_SESSION="${CODEX_RESUME_SESSION:-}"
DEFAULT_RESUME_PROMPT="Your session was paused and is now resumed on a fresh sandbox pod. Your last saved deliverable files were uploaded into the new pod's workspace; anything else you created in the pod (scripts, scratch files, caches) is gone, while the files in this local folder are unchanged. Your earlier usage counts toward the limits in TASK.md. Continue the task from where you stopped."
CODEX_RESUME_PROMPT="${CODEX_RESUME_PROMPT:-$DEFAULT_RESUME_PROMPT}"
PART_OUTPUT_FILES="events.jsonl last_message.txt LEAK.txt grade.json grade.log controls limits_state.json watchdog.log limiter.log stderr.txt bridge.log commands.jsonl watchdog.py start_epoch STOP.txt"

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

write_limits_json() {
  echo "{\"task_id\": \"$(basename "$BUNDLE_DIR")\", \"model\": \"$MODEL\", \"reasoning_effort\": \"$REASONING_EFFORT\", \"max_turns\": $MAX_TURNS, \"max_output_tokens_total\": $MAX_OUTPUT_TOKENS_TOTAL, \"max_output_tokens_per_turn\": $MAX_OUTPUT_TOKENS_PER_TURN, \"max_budget_usd\": $COST_CAP_USD, \"task_timeout_sec\": $TASK_TIMEOUT_S, \"command_timeout_sec\": $COMMAND_TIMEOUT_S, \"pod_resources\": $POD_RESOURCES_JSON}" > "$OUT_DIR/limits.json"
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

# Per-run watchdog: the shared one, patched to allow this run's own work folder (instead of eda_work), to drop the
# curl/nc/ssh rule from its host-command check, and to also flag any run's out/ folder and the repo's task sources.
write_run_watchdog() {
  sed -e "s#scratchpad(?!/eda_work)#scratchpad(?!/runs/$TAG/work)#" \
      -e 's#|\\bcurl\\b|\\bnc\\b|\\bssh\\b##' \
      -e 's#eda_out|codex_out#runs/[A-Za-z0-9_]+/out|ee-rlvr-project/tasks|eda_out|codex_out#' \
      "$HELPERS_DIR/$WATCHDOG_HELPER" > "$OUT_DIR/watchdog.py"
}

start_agent() {
  if [ -n "$CODEX_RESUME_SESSION" ]; then
    resume_agent
    return
  fi
  "$CODEX_BIN_PATH" exec -m "$MODEL" -c model_reasoning_effort="$REASONING_EFFORT" \
    -s workspace-write \
    -c sandbox_workspace_write.network_access=true --skip-git-repo-check -C "$WORK_DIR" --json \
    -o "$OUT_DIR/last_message.txt" "$AGENT_PROMPT" < /dev/null > "$OUT_DIR/events.jsonl" 2> "$OUT_DIR/stderr.txt" &
  AGENT_PID=$!
  echo "$AGENT_PID" > "$OUT_DIR/pid"
}

# Continue the void attempt's Codex conversation (same model, effort and sandbox settings as start_agent).
resume_agent() {
  "$CODEX_BIN_PATH" exec resume -m "$MODEL" -c model_reasoning_effort="$REASONING_EFFORT" \
    -c sandbox_mode='"workspace-write"' \
    -c sandbox_workspace_write.network_access=true --skip-git-repo-check --json \
    -o "$OUT_DIR/last_message.txt" "$CODEX_RESUME_SESSION" "$CODEX_RESUME_PROMPT" \
    < /dev/null > "$OUT_DIR/events.jsonl" 2> "$OUT_DIR/stderr.txt" &
  AGENT_PID=$!
  echo "$AGENT_PID" > "$OUT_DIR/pid"
}

# Move the previous part's logs and grade into out/part_<n>/; the deliverable stays for the upload. Prints n.
archive_previous_part() {
  local part_number=$(( $(ls -d "$OUT_DIR"/part_* 2>/dev/null | wc -l) + 1 ))
  local part_dir="$OUT_DIR/part_$part_number"
  local name
  mkdir -p "$part_dir"
  for name in $PART_OUTPUT_FILES; do
    [ -e "$OUT_DIR/$name" ] && mv "$OUT_DIR/$name" "$part_dir/"
  done
  echo "$part_number"
}

# Upload the last saved deliverable files into the fresh pod's workspace, over the starter copies.
restore_deliverable_to_pod() {
  local file_path
  for file_path in "$OUT_DIR"/deliverable/*; do
    ./pod-put "$file_path" "$(basename "$file_path")" | head -c 200
    echo
  done
}

# Start time for the limiter: now minus the elapsed time of every earlier part, so the time cap spans all parts.
resumed_start_epoch() {
  python3 - "$OUT_DIR" <<'PY'
import glob, json, os, sys, time
earlier_s = sum(json.load(open(path)).get("elapsed_s", 0)
                for path in glob.glob(os.path.join(sys.argv[1], "part_*", "limits_state.json")))
print(int(time.time() - earlier_s))
PY
}

start_watchdog_and_limiter() {
  (sleep "$WATCHDOG_START_DELAY_S"; python3 "$OUT_DIR/watchdog.py" "$OUT_DIR/events.jsonl" "$OUT_DIR/LEAK.txt" \
    > "$OUT_DIR/watchdog.log" 2>&1) &
  (sleep "$LIMITER_START_DELAY_S"; python3 "$HELPERS_DIR/$LIMITER_HELPER" "$OUT_DIR/limits.json" "$OUT_DIR/limits_state.json" \
    "$(cat "$OUT_DIR/start_epoch")" > "$OUT_DIR/limiter.log" 2>&1) &
}

# Ask the bridge for the deliverable, then grade it as the control "attempt" with the bundle's grader.
finish_and_grade() {
  sleep "$DELIVERABLE_SETTLE_S"
  curl -s -X POST "$BRIDGE_URL/finish" > /dev/null
  mkdir -p "$OUT_DIR/controls/attempt"
  cp -r "$OUT_DIR/deliverable/"* "$OUT_DIR/controls/attempt/" 2>/dev/null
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
def read_text(name, max_chars, default):
    path = os.path.join(out_dir, name)
    return open(path).read()[:max_chars] if os.path.exists(path) else default
limits_state = read_json("limits_state.json", {})
attempt_grade = read_json("grade.json", {}).get("attempt", {})
print("RUN", tag, "| limits:", limits_state, "| leak:", read_text("LEAK.txt", 200, "none"))
print("GRADE passed =", attempt_grade.get("passed"), "reward =", attempt_grade.get("reward"))
GRADER_INFRASTRUCTURE_MARK = "INFRASTRUCTURE:"   # oracle error prefix for a void grade (time-out, killed run)
is_grade_void = not attempt_grade or (bool(attempt_grade.get("oracle_exception")) and any(
    GRADER_INFRASTRUCTURE_MARK in str(error) for error in attempt_grade.get("errors", [])))
if is_grade_void:
    print("GRADE VOID: the grader produced no result or an infrastructure error; regrade, do not count as a fail")
for check in attempt_grade.get("checks", []):
    print("   ", check["name"], check.get("value"), check["passed"], "|", str(check.get("detail"))[:170])
print("FINAL:", read_text("last_message.txt", 900, ""))
PY
}

resolve_helpers_dir "$WATCHDOG_HELPER" "$LIMITER_HELPER"
RUNS_DIR="${OUTSIDE_RUNS_DIR:-$HELPERS_DIR/runs}"
mkdir -p "$RUNS_DIR" && RUNS_DIR="$(cd "$RUNS_DIR" && pwd)"    # absolute: the script changes folder later
RUN_DIR="$RUNS_DIR/$TAG"
WORK_DIR="$RUN_DIR/work"
OUT_DIR="$RUN_DIR/out"

if [ -n "$CODEX_RESUME_SESSION" ]; then
  [ -d "$OUT_DIR/deliverable" ] || { echo "ERROR: nothing to resume: $OUT_DIR/deliverable is missing" >&2; exit 1; }
  echo "resuming Codex session $CODEX_RESUME_SESSION as part $(( $(archive_previous_part) + 1 ))"
else
  rm -rf "$RUN_DIR"
  mkdir -p "$WORK_DIR" "$OUT_DIR"
  write_pod_scripts
  { cat "$BUNDLE_DIR/task_prompt.md"; cat "$ENV_SECTION_FILE"; } > "$WORK_DIR/TASK.md"
fi
write_limits_json
cd "$WORK_DIR" || exit 1
start_bridge
[ -n "$CODEX_RESUME_SESSION" ] && restore_deliverable_to_pod
write_run_watchdog
if [ -n "$CODEX_RESUME_SESSION" ]; then resumed_start_epoch > "$OUT_DIR/start_epoch"; else date +%s > "$OUT_DIR/start_epoch"; fi
start_agent
start_watchdog_and_limiter
wait "$AGENT_PID"
finish_and_grade
print_summary
