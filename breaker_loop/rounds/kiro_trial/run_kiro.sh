#!/bin/bash
# One Ergo authoring job in Kiro CLI (Amazon's own harness) on a bundle built by run_breaker_loop.py --dry-run.
# Usage: run_kiro.sh BUNDLE_DIR JOB_DIR                (fresh start: copies the bundle's workspace and prompt)
#        RESUME=1 run_kiro.sh BUNDLE_DIR JOB_DIR       (continue the saved Kiro session in the same workspace)
# Docker copies KIRO_API_KEY from this shell by name, so the key never appears on a command line.
set -euo pipefail

BUNDLE_DIR="$(cd "$1" && pwd)"
mkdir -p "$2"; JOB_DIR="$(cd "$2" && pwd)"
: "${KIRO_API_KEY:?set KIRO_API_KEY (in ~/.zshrc) first}"
MODEL_ID="amazon-ergo"
CONTAINER_NAME="kiro_$(basename "$JOB_DIR")"
CONTAINER_MEMORY="4g"            # the pods Ergo is told about have 3 GB; Kiro CLI itself needs a few hundred MB
CONTAINER_CPUS="2"               # same as the pods described in POD_NOTES.md
JOB_TIMEOUT_S=10800              # 3 hours: about what Ergo took per task in our harness

# No content sharing with AWS and no telemetry (user 12-18); set in this job's Kiro home before every run.
PRIVACY_SETTINGS="kiro-cli settings codeWhisperer.shareCodeWhispererContentWithAWS false && kiro-cli settings telemetry.enabled false &&"

WORKSPACE="$JOB_DIR/workspace"
OUT_DIR="$JOB_DIR/out"
KIRO_HOME_DIR="$JOB_DIR/kiro_home"     # Kiro's sessions live here so a cut-off run can be resumed

if [ -z "${RESUME:-}" ]; then
    rm -rf "$WORKSPACE" "$OUT_DIR"
    cp -R "$BUNDLE_DIR/workspace" "$WORKSPACE"
    cp "$BUNDLE_DIR/task_prompt.md" "$JOB_DIR/prompt.md"
    SESSION_FLAG=""
    PROMPT_FILE=/sandbox/prompt.md
else
    printf '%s\n' "Continue the task from where you stopped. Your files are as you left them." > "$JOB_DIR/resume_prompt.md"
    SESSION_FLAG="--resume"
    PROMPT_FILE=/sandbox/resume_prompt.md
fi
mkdir -p "$OUT_DIR" "$KIRO_HOME_DIR"; touch "$JOB_DIR/resume_prompt.md"
date +%s >> "$OUT_DIR/started_epoch_s.txt"

docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER_NAME" \
    --memory "$CONTAINER_MEMORY" --cpus "$CONTAINER_CPUS" \
    -e KIRO_API_KEY \
    -e KIRO_HEADLESS_JOB_TIMEOUT_SECS="$JOB_TIMEOUT_S" \
    -e KIRO_HOME=/sandbox/kiro_home -e KIRO_RUNTIME_DIR=/sandbox/out/runtime -e KIRO_LOG_LEVEL=info \
    -e PYTHONPATH=/sandbox/workspace -e PCB_TASK_OUT=/sandbox/scratch/pcb_task_out \
    -v "$WORKSPACE:/sandbox/workspace" -v "$OUT_DIR:/sandbox/out" -v "$KIRO_HOME_DIR:/sandbox/kiro_home" \
    -v "$JOB_DIR/prompt.md:/sandbox/prompt.md:ro" \
    -v "$JOB_DIR/resume_prompt.md:/sandbox/resume_prompt.md:ro" \
    -w /sandbox/workspace ee-kiro:trial \
    sh -c "mkdir -p /sandbox/scratch /sandbox/out/runtime; $PRIVACY_SETTINGS kiro-cli chat --v3 --no-interactive --trust-all-tools \
           --model '$MODEL_ID' --output-format stream-json $SESSION_FLAG < $PROMPT_FILE \
           >> /sandbox/out/events.jsonl 2>> /sandbox/out/stderr.txt; echo \$? > /sandbox/out/exit_code.txt"
echo "started $CONTAINER_NAME with $MODEL_ID on $(basename "$BUNDLE_DIR")"
