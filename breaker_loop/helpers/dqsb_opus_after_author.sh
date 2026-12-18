#!/bin/bash
# User 12-15: "run ergo B on Opus xhigh, cleared/no context". Waits for Ergo B's author-only loop (pid $1), then runs
# Opus xhigh (fresh headless Claude Code, subscription) only if MARBLE-DQSB-1 packaged with its original passing.
LOOP=/Users/user/ee-rlvr-project/breaker_loop
NOTES=$LOOP/rounds/thor_pcie/MONITOR_NOTES.md
POLL_S=60
while kill -0 "$1" 2>/dev/null; do sleep $POLL_S; done
STATE=$LOOP/rounds/marble_dqsb/round_1/state.json
IS_OK=$(python3 -c "import json;p=json.load(open('$STATE')).get('package') or {};print(bool(p.get('is_ok')) and p.get('original_failing') in ('[]',[],None))")
if [ "$IS_OK" != "True" ]; then echo "- $(date +%m-%d\ %H:%M) MARBLE-DQSB-1: not packaged with a passing original; Opus not started" >> $NOTES; exit 0; fi
echo "- $(date +%m-%d\ %H:%M) MARBLE-DQSB-1 packaged; starting Opus xhigh (fresh session)" >> $NOTES
cd $LOOP && env -u ANTHROPIC_API_KEY PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -B run_breaker_loop.py --task tasks/marble_dqsb_opus.json \
  --name marble_dqsb --rounds 1 --ergo-budget-usd 14 --finish-last-round \
  --author-note ../tasks/_ergo_night/marble_source/AUTHOR_NOTE_DQS_B.md >> rounds_marble_dqsb_console.out 2>&1
echo "- $(date +%m-%d\ %H:%M) MARBLE-DQSB-1 Opus loop ended" >> $NOTES
