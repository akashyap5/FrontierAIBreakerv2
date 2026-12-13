#!/bin/bash
# One outside-harness attempt with the Antigravity CLI (agy) on any bundle, same setup as run_codex_local.sh:
#   bash run_agy_bundle.sh BUNDLE_DIR PORT TAG MAX_REPLIES MAX_OUT_TOKENS TIMEOUT_S ENV_SECTION_FILE [MODEL]
set -u
# A file breaker_loop/holds/<TAG> stops this attempt before it starts (the loop then records it as void).
HOLD_FILE="$(cd "$(dirname "$0")/.." && pwd)/holds/$3"
if [ -f "$HOLD_FILE" ]; then echo "held by $HOLD_FILE"; exit 3; fi
B=$1; PORT=$2; TAG=$3; MR=$4; MO=$5; TO=$6; ENVF=$7; MODEL=${8:-Gemini 3.8 Flash (High)}
S="$(cd "$(dirname "$0")" && pwd)"
P=/Users/user/ee-rlvr-project
D=${OUTSIDE_RUNS_DIR:-$S/runs}/$TAG; W=$D/work; O=$D/out
rm -rf $D; mkdir -p $W $O
printf '#!/bin/sh\nexec curl -s --max-time 340 --data-binary "$1" "http://127.0.0.1:%s/exec"\n' $PORT > $W/pod
printf '#!/bin/sh\nexec curl -s --max-time 60 --data-binary "@$1" "http://127.0.0.1:%s/put?path=$2"\n' $PORT > $W/pod-put
chmod +x $W/pod $W/pod-put
{ cat $B/task_prompt.md; cat $ENVF; printf '\n- Do not use web search, browsers, URL fetching or subagents. Work only with ./pod, ./pod-put and files in this directory.\n'; } > $W/TASK.md
echo "{\"task_id\": \"$(basename $B)\", \"model\": \"$MODEL\", \"max_replies\": $MR, \"max_output_tokens_total\": $MO, \"task_timeout_sec\": $TO}" > $O/limits.json
cd $P && .venv/bin/python scripts/outside_bridge.py "$P" "$B" $O $PORT > $O/bridge.log 2>&1 &
cd $W; for i in $(seq 1 40); do ./pod 'true' 2>/dev/null | grep -q exit_code && break; sleep 2; done
# the plan's model list is sometimes stale for a moment: retry a model refused at startup (no work done yet)
for try in 1 2 3 4 5 6; do
  ~/.local/bin/agy -p "Reply with the single word OK." --model "$MODEL" --output-format json --print-timeout 60s \
    < /dev/null > $O/model_probe.json 2>&1 && grep -q '"SUCCESS"' $O/model_probe.json && break
  echo "model probe $try refused: $(head -c 150 $O/model_probe.json)" >> $O/model_probe.log; sleep 20
done
date +%s > $O/start_epoch
~/.local/bin/agy -p "Read TASK.md in this directory and carry out the task it describes." --model "$MODEL" \
  --dangerously-skip-permissions --output-format stream-json --print-timeout ${TO}s < /dev/null > $O/events.jsonl 2> $O/stderr.txt &
CP=$!; echo $CP > $O/pid
python3 $S/agy_watch.py $O/events.jsonl $O $CP $W $MR $MO $TO > $O/watchdog.log 2>&1 &
# live dashboard view of this attempt (scripts/outside_run_to_dashboard.py); set DASHBOARD_TITLE to the task title
if [ -n "${DASHBOARD_TITLE:-}" ]; then ( cd $P && .venv/bin/python scripts/outside_run_to_dashboard.py $O --title "$DASHBOARD_TITLE" --follow > $O/dashboard_follow.log 2>&1 ) & fi
wait $CP
# hand-in replies, as in our harness (SOLVER_WRAPUP_TURNS=3): only after the reply or token limit, not the cost cap
if grep -q -E "reply limit|output token limit" $O/STOP.txt 2>/dev/null; then
  mkdir -p $O/handin
  CONV=$(head -1 $O/events.jsonl | python3 -c "import sys,json; print(json.loads(sys.stdin.read())['conversation_id'])")
  ~/.local/bin/agy --conversation "$CONV" -p "Your budget is used up. You have 3 final replies for one purpose only: write your best current result into the deliverable now, even if it is incomplete or imperfect. Partial work is graded for progress; an untouched deliverable shows none." \
    --model "$MODEL" --dangerously-skip-permissions --output-format stream-json --print-timeout 900s < /dev/null > $O/events_handin.jsonl 2>> $O/stderr.txt &
  HP=$!; echo $HP > $O/pid_handin
  AGY_MAX_USD=0 python3 $S/agy_watch.py $O/events_handin.jsonl $O/handin $HP $W 3 100000 900 > $O/watchdog_handin.log 2>&1 &
  wait $HP
fi
sleep 6
curl -s -X POST http://127.0.0.1:$PORT/finish > /dev/null
mkdir -p $O/controls/attempt; cp -r $O/deliverable/* $O/controls/attempt/ 2>/dev/null
cd $P && .venv/bin/python scripts/grade_controls.py $B $O/controls --timeout 1700 --json $O/grade.json > $O/grade.log 2>&1
python3 - $O $TAG <<'PY'
import json, os, sys
O, tag = sys.argv[1], sys.argv[2]
st = json.load(open(O + "/limits_state.json")) if os.path.exists(O + "/limits_state.json") else {}
g = (json.load(open(O + "/grade.json")) if os.path.exists(O + "/grade.json") else {}).get("attempt", {})
final = ""
for ln in open(O + "/events.jsonl"):
    try: d = json.loads(ln)
    except Exception: continue
    if d.get("event") == "result": final = json.dumps(d["result"])[:900]
print("RUN", tag, "| limits:", st, "| leak:", open(O + "/LEAK.txt").read()[:200] if os.path.exists(O + "/LEAK.txt") else "none")
print("GRADE passed =", g.get("passed"), "reward =", g.get("reward"))
if not g or (g.get("oracle_exception") and any("INFRASTRUCTURE:" in str(e) for e in g.get("errors", []))):
    print("GRADE VOID: the grader produced no result or an infrastructure error; regrade, do not count as a fail")
for c in g.get("checks", []):
    print("   ", c["name"], c.get("value"), c["passed"], "|", str(c.get("detail"))[:170])
print("FINAL:", final)
PY
