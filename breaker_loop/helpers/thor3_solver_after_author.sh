#!/bin/bash
# User 12-15: "run Thor pcie 3 on neon if usage allows. Else run fable alone."
# Waits for Thor's author-only loop (pid $1); starts a solver only if round 3 packaged with the original passing
# and the same stack-up as round 1 (a tuned stack-up is held for the user).
REPO=/Users/user/ee-rlvr-project
LOOP=$REPO/breaker_loop
NOTES=$LOOP/rounds/thor_pcie/MONITOR_NOTES.md
POLL_S=60
NEON_MIN_5H_PCT=40       # Gemini five-hour quota left needed to start a second Neon run
NEON_MIN_WEEKLY_PCT=20   # weekly quota left needed, unless the weekly window resets within WEEKLY_RESET_GRACE_S
WEEKLY_RESET_GRACE_S=7200
log() { echo "- $(date +%m-%d\ %H:%M) Thor r3 solver: $1" >> $NOTES; }
while kill -0 "$1" 2>/dev/null; do sleep $POLL_S; done
STATE=$LOOP/rounds/thor_pcie/round_3/state.json
IS_OK=$(python3 -c "import json;p=json.load(open('$STATE')).get('package') or {};print(p.get('is_ok') and p.get('original_failing') in ('[]',[],None))")
if [ "$IS_OK" != "True" ]; then log "round 3 did not package with a passing original; no solver"; exit 0; fi
SAME_STACK=$(python3 - <<PY
import glob,re
def stack(path):
    text=open(glob.glob(path)[0]).read(); start=text.index("(stackup"); return re.sub(r"\s+"," ",text[start:text.index("(copper_finish",start)])
print(stack("$LOOP/rounds/thor_pcie/built/thor_pcie_r1/original/*.kicad_pcb")==stack("$LOOP/rounds/thor_pcie/built/thor_pcie_r3/original/*.kicad_pcb"))
PY
)
if [ "$SAME_STACK" != "True" ]; then log "round 3 stack-up differs from round 1 ($SAME_STACK); held for the user"; exit 0; fi
CHOICE=$(~/.local/bin/agy usage 2>/dev/null | python3 -c "
import sys,datetime
rows={}
for line in sys.stdin:
    parts=line.rstrip('\n').split('\t')
    if len(parts)>=3 and parts[0].startswith('Gemini'): rows[parts[1]]=(int(parts[2].rstrip('%')), parts[3] if len(parts)>3 else '')
five=rows.get('Five Hour Limit Remaining',(0,''))[0]; weekly,reset=rows.get('Weekly Limit Remaining',(0,''))
resets_soon=bool(reset) and (datetime.datetime.fromisoformat(reset.replace('Z','+00:00'))-datetime.datetime.now(datetime.timezone.utc)).total_seconds()<$WEEKLY_RESET_GRACE_S
print('neon' if five>=$NEON_MIN_5H_PCT and (weekly>=$NEON_MIN_WEEKLY_PCT or resets_soon) else 'fable', five, weekly)")
log "agy usage check -> $CHOICE"
case "$CHOICE" in neon*) TASK=tasks/thor_pcie_neon.json ;; *) TASK=tasks/thor_pcie_fable.json ;; esac
cd $LOOP && PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -B run_breaker_loop.py --task $TASK --name thor_pcie --rounds 3 \
  --ergo-budget-usd 16 --finish-last-round --author-note ../tasks/_ergo_night/thor_source/AUTHOR_NOTE_ROUNDS.md >> rounds/thor_pcie/console.out 2>&1
log "solver loop ended"
