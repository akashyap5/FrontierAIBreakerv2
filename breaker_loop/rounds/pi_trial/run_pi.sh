#!/bin/bash
# One Ergo authoring job in the pi coding agent (MIT) on Amazon Bedrock, on a bundle built by run_breaker_loop.py --dry-run.
# Usage: run_pi.sh BUNDLE_DIR JOB_DIR             (fresh start: copies the bundle's workspace and prompt)
#        RESUME=1 run_pi.sh BUNDLE_DIR JOB_DIR    (continue the saved pi session in the same workspace)
#        RESUME=1 RESUME_MESSAGE='...' run_pi.sh ...  (continue with a follow-up instruction instead of 'continue')
# Docker copies AWS_BEARER_TOKEN_BEDROCK from this shell by name, so the key never appears on a command line.
set -euo pipefail

BUNDLE_DIR="$(cd "$1" && pwd)"
mkdir -p "$2"; JOB_DIR="$(cd "$2" && pwd)"
TRIAL_DIR="$(cd "$(dirname "$0")" && pwd)"
: "${AWS_BEARER_TOKEN_BEDROCK:?set AWS_BEARER_TOKEN_BEDROCK (in ~/.zshrc) first}"
MODEL_ID="us.amazon.ergo-1.0"    # US-only cross-region route; prompts stay in US regions
BEDROCK_REGION="us-east-1"
CONTAINER_NAME="pi_$(basename "$JOB_DIR")"
CONTAINER_MEMORY="${PI_CONTAINER_MEMORY:-4g}"   # the pods Ergo is told about have 3 GB; pi itself needs a few hundred MB. Lower it when two jobs share Docker's 8 GB
CONTAINER_CPUS="2"               # same as the pods described in POD_NOTES.md
JOB_TIMEOUT_S=10800              # 3 hours: about what Ergo took per task in our harness

WORKSPACE="$JOB_DIR/workspace"
OUT_DIR="$JOB_DIR/out"
PI_CONFIG_DIR="$JOB_DIR/pi_agent"      # pi's model list and settings; its sessions go to $OUT_DIR/sessions

if [ -z "${RESUME:-}" ]; then
    rm -rf "$WORKSPACE" "$OUT_DIR" "$PI_CONFIG_DIR"
    cp -R "$BUNDLE_DIR/workspace" "$WORKSPACE"
    cp "$BUNDLE_DIR/task_prompt.md" "$JOB_DIR/prompt.md"
    cp -R "$TRIAL_DIR/pi_agent_config" "$PI_CONFIG_DIR"
    SESSION_FLAG=""
    MESSAGE_FILE=/sandbox/prompt.md
else
    printf '%s\n' "${RESUME_MESSAGE:-Continue the task from where you stopped. Your files are as you left them.}" > "$JOB_DIR/resume_prompt.md"
    SESSION_FLAG="--continue"
    MESSAGE_FILE=/sandbox/resume_prompt.md
fi
mkdir -p "$OUT_DIR/sessions"; touch "$JOB_DIR/resume_prompt.md"
date +%s >> "$OUT_DIR/started_epoch_s.txt"

docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER_NAME" \
    --memory "$CONTAINER_MEMORY" --cpus "$CONTAINER_CPUS" \
    -e AWS_BEARER_TOKEN_BEDROCK -e AWS_REGION="$BEDROCK_REGION" \
    -e PI_OFFLINE=1 -e PI_TELEMETRY=0 \
    -e PYTHONPATH=/sandbox/workspace -e PCB_TASK_OUT=/sandbox/scratch/pcb_task_out \
    -v "$WORKSPACE:/sandbox/workspace" -v "$OUT_DIR:/sandbox/out" -v "$PI_CONFIG_DIR:/sandbox/.pi/agent" \
    -v "$JOB_DIR/prompt.md:/sandbox/prompt.md:ro" \
    -v "$JOB_DIR/resume_prompt.md:/sandbox/resume_prompt.md:ro" \
    -w /sandbox/workspace ee-pi:trial \
    sh -c "mkdir -p /sandbox/scratch; timeout $JOB_TIMEOUT_S pi --provider amazon-bedrock --model '$MODEL_ID' \
           --mode json -p --session-dir /sandbox/out/sessions $SESSION_FLAG \
           --no-context-files --no-extensions --no-skills --no-prompt-templates \
           \"\$(cat $MESSAGE_FILE)\" >> /sandbox/out/events.jsonl 2>> /sandbox/out/stderr.txt; \
           echo \$? > /sandbox/out/exit_code.txt"
echo "started $CONTAINER_NAME with $MODEL_ID on $(basename "$(dirname "$BUNDLE_DIR")")"
