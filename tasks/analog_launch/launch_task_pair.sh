#!/bin/bash
# Fable 5.2 (Claude Code) + Neon (agy) on one analog task at $8.25 / 80 replies / 3 h wall clock, as for BGR-1.
#   bash tasks/analog_launch/launch_task_pair.sh TASK_FOLDER "DASHBOARD TITLE" [RUN_SUFFIX]
#   e.g. bash tasks/analog_launch/launch_task_pair.sh comparator_strongarm "[HAND-CRAFTED 12-02] CMP-1: ..."
# Launch only after Astra's REVIEW.md ends with "READY TO RUN", one task at a time (two model runs at once at most).
# Needs internet (both models are remote). Run from anywhere; results land in $S/runs/{neon_agy,fable}_TASK[SUFFIX].
set -u
P=/Users/user/ee-rlvr-project
KIT=$P/tasks/analog_launch/helpers
# The helpers hard-code this scratchpad path (watchdog patterns, agy_watch.py); recreate it if it was cleared.
S=/private/tmp/claude-501/-Users-user-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad
TASK=$1; TITLE=$2; SUFFIX=${3:-}
T=$P/tasks/$TASK
NEON_PORT=8841; FABLE_PORT=8842
MAX_FIVE_MIN_LOAD=12
WALL_S=10800
AGY_DIR=$HOME/.gemini/antigravity-cli
AGY_ASIDE=$HOME/.gemini/agy_memory_aside_$TASK$SUFFIX
AGY_RUN_MEMORY=$HOME/.gemini/agy_run_memory_$TASK$SUFFIX
MEMORY_ITEMS="conversation_summaries.db conversation_summaries.db-wal conversation_summaries.db-shm jetbox_summaries_proto.pb implicit"

mkdir -p "$S"
for helper in run_agy_bundle.sh agy_watch.py watchdog_eda.py limiter.py; do
  [ -f "$S/$helper" ] || cp "$KIT/$helper" "$S/"
done
grep -q "READY TO RUN" "$T/astra_review/REVIEW.md" || { echo "Astra has not cleared $TASK; not launching"; exit 1; }

five_min_load() {
  POD=$(kubectl -n ee-rlvr get pods --no-headers -o custom-columns=N:.metadata.name | head -1)
  kubectl -n ee-rlvr exec "$POD" -c worker -- cat /proc/loadavg 2>/dev/null | cut -d' ' -f2
}
until [ "$(five_min_load | cut -d. -f1)" -lt $MAX_FIVE_MIN_LOAD ] 2>/dev/null; do sleep 60; done
echo "$(date +%H:%M) load ok: $(five_min_load)"

mkdir -p "$AGY_ASIDE" "$AGY_RUN_MEMORY"
for item in $MEMORY_ITEMS; do [ -e "$AGY_DIR/$item" ] && mv "$AGY_DIR/$item" "$AGY_ASIDE/"; done
echo "agy memory moved aside: $(ls $AGY_ASIDE | tr '\n' ' ')"

cd $P
export DASHBOARD_TITLE="$TITLE"
AGY_MAX_USD=8.25 AGY_PIN=3 AGY_PCACHE=0.15 AGY_POUT=15 \
  bash $S/run_agy_bundle.sh $T/bundle $NEON_PORT neon_agy_$TASK$SUFFIX 80 300000 $WALL_S $T/env_neon.md gemini-4-neon-high \
  > $S/neon_agy_$TASK$SUFFIX.out 2>&1 &
NEON=$!
sleep 20
OUTSIDE_HELPERS_DIR=$S HANDIN_COST_CAP=3 HANDIN_TIMEOUT_S=900 HANDIN_MAX_TOKENS=96000 \
  bash scripts/run_claude_local.sh $T/bundle $FABLE_PORT fable_$TASK$SUFFIX 8.25 80 3 300000 $WALL_S $T/env_claude.md claude-fable-5-2 high \
  > $S/fable_$TASK$SUFFIX.out 2>&1 &
FABLE=$!

wait $NEON
for item in $MEMORY_ITEMS; do [ -e "$AGY_DIR/$item" ] && mv "$AGY_DIR/$item" "$AGY_RUN_MEMORY/"; done
for item in "$AGY_ASIDE"/*; do [ -e "$item" ] && mv "$item" "$AGY_DIR/"; done
echo "$(date +%H:%M) Neon finished; agy memory restored"
wait $FABLE
echo "$(date +%H:%M) $TASK runs finished"
tail -25 $S/neon_agy_$TASK$SUFFIX.out; tail -25 $S/fable_$TASK$SUFFIX.out
