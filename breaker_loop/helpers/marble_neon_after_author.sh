#!/bin/bash
# User 12-15: let Marble's authoring finish, then hand MARBLE-1 to Neon xhigh as an easier-task run.
# Waits for the author-only loop (pid $1), then runs the Neon rung only if packaging succeeded.
REPO=/Users/user/ee-rlvr-project
NOTES=$REPO/breaker_loop/rounds/thor_pcie/MONITOR_NOTES.md
POLL_S=60
while kill -0 "$1" 2>/dev/null; do sleep $POLL_S; done
IS_OK=$(python3 -c "import json;print(json.load(open('$REPO/breaker_loop/rounds/marble/round_1/state.json')).get('package',{}).get('is_ok'))")
if [ "$IS_OK" != "True" ]; then echo "- $(date +%m-%d\ %H:%M) Marble: packaging not ok ($IS_OK); Neon not started" >> $NOTES; exit 0; fi
echo "- $(date +%m-%d\ %H:%M) Marble packaged; starting Neon xhigh (easier-task run)" >> $NOTES
cd $REPO/breaker_loop && PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -B run_breaker_loop.py --task tasks/marble_neon.json \
  --name marble --rounds 1 --ergo-budget-usd 14 --finish-last-round \
  --author-note ../tasks/_ergo_night/marble_source/AUTHOR_NOTE.md >> rounds/marble/console.out 2>&1
