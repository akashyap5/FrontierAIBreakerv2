#!/bin/bash
# One outside-harness attempt on any bundle: bash run_claude_bundle.sh BUNDLE_DIR MODEL PORT TAG COST_CAP MAX_TURNS MAX_TOKENS TIMEOUT_S ENV_SECTION_FILE
# Starts a pod bridge, runs headless Claude Code under the limits, pulls the deliverable, grades it with the task's
# own grader and prints one summary. Everything for the attempt lands in $S/runs/TAG.
set -u
B=$1; MODEL=$2; PORT=$3; TAG=$4; CAP=${5:-10.0}; MT=${6:-80}; MO=${7:-300000}; TO=${8:-2400}; ENVF=${9}; TASK=$(basename $B)
S=/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad
P=/Users/USER/ee-rlvr-project
D=$S/runs/$TAG; W=$D/work; O=$D/out
rm -rf $D; mkdir -p $W $O
printf '#!/bin/sh\nexec curl -s --max-time 340 --data-binary "$1" "http://127.0.0.1:%s/exec"\n' $PORT > $W/pod
printf '#!/bin/sh\nexec curl -s --max-time 60 --data-binary "@$1" "http://127.0.0.1:%s/put?path=$2"\n' $PORT > $W/pod-put
chmod +x $W/pod $W/pod-put
{ cat $B/task_prompt.md; cat $ENVF; } > $W/TASK.md
case $MODEL in *fable*) PRICE='{"in": 8.0, "cache_write": 10.0, "cache_read": 0.2, "out": 40.0}';; *) PRICE='{"in": 4.0, "cache_write": 5.0, "cache_read": 0.2, "out": 20.0}';; esac
echo "{\"task_id\": \"$TASK\", \"model\": \"$MODEL\", \"reasoning_effort\": \"high\", \"max_turns\": $MT, \"max_output_tokens_total\": $MO, \"max_output_tokens_per_turn\": 32000, \"max_budget_usd\": $CAP, \"task_timeout_sec\": $TO, \"command_timeout_sec\": 300, \"pod_resources\": {\"cpus\": 2, \"memory\": \"2g\", \"network\": \"none\"}, \"price\": $PRICE}" > $O/limits.json
cd $P && .venv/bin/python scripts/outside_bridge.py "$P" "$B" $O $PORT > $O/bridge.log 2>&1 &
cd $W; for i in $(seq 1 40); do ./pod 'true' 2>/dev/null | grep -q exit_code && break; sleep 2; done
C="$HOME/Library/Application Support/Claude/claude-code/2.1.330/4262a1273231/claude.app/Contents/MacOS/claude"
date +%s > $O/start_epoch
echo "Read TASK.md in this directory and carry out the task it describes." | env -i HOME="$HOME" PATH="/usr/bin:/bin:/usr/sbin:/sbin" USER="$USER" CLAUDE_CODE_MAX_OUTPUT_TOKENS=32000 "$C" -p --model $MODEL --effort high --tools "Bash,Read,Write,Edit" --permission-mode dontAsk --allowedTools "Bash(./pod:*)" "Bash(./pod-put:*)" "Read(/$W/**)" "Edit(/$W/**)" "Write(/$W/**)" --strict-mcp-config --setting-sources "" --output-format stream-json --verbose > $O/events.jsonl 2> $O/stderr.txt &
CP=$!; echo $CP > $O/pid
( sleep 3; python3 $S/watchdog_gen.py $O/events.jsonl $O/LEAK.txt $O/pid $W > $O/watchdog.log 2>&1 ) &
( sleep 5; python3 $S/limiter_gen.py $O/limits.json $O/limits_state.json $O/events.jsonl $O/pid $(cat $O/start_epoch) $W > $O/limiter.log 2>&1 ) &
wait $CP
sleep 6
curl -s -X POST http://127.0.0.1:$PORT/finish > /dev/null
mkdir -p $O/controls/attempt; cp $O/deliverable/* $O/controls/attempt/ 2>/dev/null
cd $P && .venv/bin/python scripts/grade_controls.py $B $O/controls --timeout 1700 --json $O/grade.json > $O/grade.log 2>&1
python3 - $O $TAG <<'PY'
import json, os, sys
O, tag = sys.argv[1], sys.argv[2]
st = json.load(open(O + "/limits_state.json")) if os.path.exists(O + "/limits_state.json") else {}
g = (json.load(open(O + "/grade.json")) if os.path.exists(O + "/grade.json") else {}).get("attempt", {})
print("RUN", tag, "| limits:", st, "| leak:", open(O + "/LEAK.txt").read()[:200] if os.path.exists(O + "/LEAK.txt") else "none")
print("GRADE passed =", g.get("passed"), "reward =", g.get("reward"), g.get("benchmark_reward"))
for c in g.get("checks", []):
    print("   ", c["name"], c["passed"], "|", str(c.get("detail"))[:170])
PY
