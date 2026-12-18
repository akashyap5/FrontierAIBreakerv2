#!/bin/bash
# User 12-15: "If Astra has token space, launch ergo A if it passes your checks." Waits for Ergo A's author-only
# loop (pid $1); runs Astra xhigh only if: packaged with the original passing, same stack-up as MARBLE-1, the prompt
# states no spacing share, and Codex usage leaves room.
REPO=/Users/user/ee-rlvr-project
LOOP=$REPO/breaker_loop
NOTES=$LOOP/rounds/thor_pcie/MONITOR_NOTES.md
POLL_S=60
MAX_WEEKLY_USED_PCT=85   # Codex weekly window used; above this Astra is "close to its limit"
MAX_5H_USED_PCT=80
log() { echo "- $(date +%m-%d\ %H:%M) MARBLE-DQSA-1 Astra gate: $1" >> $NOTES; }
while kill -0 "$1" 2>/dev/null; do sleep $POLL_S; done
VERDICT=$(python3 - <<PY
import json,glob,re,os
state=json.load(open("$LOOP/rounds/marble_dqsa/round_1/state.json")); p=state.get("package") or {}
if not (p.get("is_ok") and p.get("original_failing") in ("[]",[],None)): print("hold: not packaged with a passing original"); raise SystemExit
def stack(pattern):
    text=open(glob.glob(pattern)[0]).read(); start=text.index("(stackup"); return re.sub(r"\s+"," ",text[start:text.index("(copper_finish",start)])
if stack("$LOOP/rounds/marble_dqsa/built/marble_dqsa_r1/original/*.kicad_pcb")!=stack("$LOOP/rounds/marble/built/marble_r1/original/*.kicad_pcb"):
    print("hold: stack-up differs from MARBLE-1's"); raise SystemExit
prompt=open("$REPO/tasks/_ergo_night/marble_dqsa_r1/task_bundle/task_prompt.md").read()
if re.search(r"(?i)spacing[^\n]{0,80}\d+(\.\d+)?\s*%", prompt): print("hold: prompt states a spacing share"); raise SystemExit
sessions=sorted(glob.glob(os.path.expanduser("~/.codex/sessions/*/*/*/*.jsonl")), key=os.path.getmtime)
limits=None
for path in reversed(sessions[-5:]):
    for line in open(path):
        if '"rate_limits"' in line:
            payload=json.loads(line)["payload"]; limits=payload.get("rate_limits") or payload.get("info",{}).get("rate_limits") or limits
    if limits: break
weekly=limits["secondary"]["used_percent"]; five=limits["primary"]["used_percent"]
print(("run" if weekly<$MAX_WEEKLY_USED_PCT and five<$MAX_5H_USED_PCT else "hold: Codex near its limit")+f" (weekly {weekly}% used, 5h {five}% used)")
PY
)
log "$VERDICT"
case "$VERDICT" in run*) ;; *) exit 0 ;; esac
cd $LOOP && PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -B run_breaker_loop.py --task tasks/marble_dqsa_astra.json \
  --name marble_dqsa --rounds 1 --ergo-budget-usd 14 --finish-last-round \
  --author-note ../tasks/_ergo_night/marble_source/AUTHOR_NOTE_DQS_A.md >> rounds_marble_dqsa_console.out 2>&1
log "Astra loop ended"
