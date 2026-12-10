#!/bin/bash
# BGR-1: Fable 5.2 (Claude Code) and Neon (agy) at $8.25 / 80 replies / 3 h wall clock, once the cluster is quiet.
# agy's memory stores are moved aside for the run and restored when Neon finishes.
set -u
S=/private/tmp/claude-501/-Users-user-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad
P=/Users/user/ee-rlvr-project
T=$P/tasks/bgr_startup
MAX_FIVE_MIN_LOAD=12
WALL_S=10800
AGY_DIR=$HOME/.gemini/antigravity-cli
AGY_ASIDE=$HOME/.gemini/agy_memory_aside_bgr

five_min_load() {
  POD=$(kubectl -n ee-rlvr get pods --no-headers -o custom-columns=N:.metadata.name | head -1)
  kubectl -n ee-rlvr exec "$POD" -c worker -- cat /proc/loadavg 2>/dev/null | cut -d' ' -f2
}
until [ "$(five_min_load | cut -d. -f1)" -lt $MAX_FIVE_MIN_LOAD ] 2>/dev/null; do sleep 60; done
echo "$(date +%H:%M) load ok: $(five_min_load)"

mkdir -p "$AGY_ASIDE"
for item in conversation_summaries.db conversation_summaries.db-wal conversation_summaries.db-shm jetbox_summaries_proto.pb implicit; do
  [ -e "$AGY_DIR/$item" ] && mv "$AGY_DIR/$item" "$AGY_ASIDE/"
done
echo "agy memory moved aside: $(ls $AGY_ASIDE)"

cd $P
export DASHBOARD_TITLE="[HAND-CRAFTED 12-02] BGR-1: SKY130 low-headroom bandgap with start-up (stated specs, hidden bench)"
AGY_MAX_USD=8.25 AGY_PIN=3 AGY_PCACHE=0.15 AGY_POUT=15 \
  bash $S/run_agy_bundle.sh $T/bundle 8821 neon_agy_bgr1 80 300000 $WALL_S $T/env_neon.md gemini-4-neon-high \
  > $S/neon_agy_bgr1.out 2>&1 &
NEON=$!
sleep 20
OUTSIDE_HELPERS_DIR=$S HANDIN_COST_CAP=3 HANDIN_TIMEOUT_S=900 HANDIN_MAX_TOKENS=96000 \
  bash scripts/run_claude_local.sh $T/bundle 8822 fable_bgr1 8.25 80 3 300000 $WALL_S $T/env_claude.md claude-fable-5-2 high \
  > $S/fable_bgr1.out 2>&1 &
FABLE=$!

wait $NEON
for item in "$AGY_ASIDE"/*; do [ -e "$item" ] && mv "$item" "$AGY_DIR/"; done
echo "$(date +%H:%M) Neon finished; agy memory restored: $(ls $AGY_DIR | grep -c -E 'summaries|implicit') items"
wait $FABLE
echo "$(date +%H:%M) BGR-1 runs finished"
tail -3 $S/neon_agy_bgr1.out; tail -3 $S/fable_bgr1.out
