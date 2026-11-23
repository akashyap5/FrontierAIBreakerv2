#!/bin/bash
# One outside-harness attempt with GPT through the Codex CLI on any bundle:
#   bash run_codex_bundle.sh BUNDLE_DIR PORT TAG COST_CAP MAX_TURNS MAX_TOKENS TIMEOUT_S ENV_SECTION_FILE [MODEL] [EFFORT]
set -u
B=$1; PORT=$2; TAG=$3; CAP=$4; MT=$5; MO=$6; TO=$7; ENVF=$8; MODEL=${9:-gpt-6.2-astra}; EFF=${10:-high}
S=/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad
P=/Users/USER/ee-rlvr-project
D=$S/runs/$TAG; W=$D/work; O=$D/out
rm -rf $D; mkdir -p $W $O
printf '#!/bin/sh\nexec curl -s --max-time 340 --data-binary "$1" "http://127.0.0.1:%s/exec"\n' $PORT > $W/pod
printf '#!/bin/sh\nexec curl -s --max-time 60 --data-binary "@$1" "http://127.0.0.1:%s/put?path=$2"\n' $PORT > $W/pod-put
chmod +x $W/pod $W/pod-put
{ cat $B/task_prompt.md; cat $ENVF; } > $W/TASK.md
echo "{\"task_id\": \"$(basename $B)\", \"model\": \"$MODEL\", \"reasoning_effort\": \"$EFF\", \"max_turns\": $MT, \"max_output_tokens_total\": $MO, \"max_output_tokens_per_turn\": 32000, \"max_budget_usd\": $CAP, \"task_timeout_sec\": $TO, \"command_timeout_sec\": 300, \"pod_resources\": {\"cpus\": 2, \"memory\": \"2g\", \"network\": \"none\"}}" > $O/limits.json
cd $P && .venv/bin/python scripts/outside_bridge.py "$P" "$B" $O $PORT > $O/bridge.log 2>&1 &
cd $W; for i in $(seq 1 40); do ./pod 'true' 2>/dev/null | grep -q exit_code && break; sleep 2; done
# per-run watchdog: stop the agent on reads outside its folder or web use
sed -e "s#scratchpad(?!/eda_work)#scratchpad(?!/runs/$TAG/work)#" -e 's#|\\bcurl\\b|\\bnc\\b|\\bssh\\b##' -e 's#eda_out|codex_out#runs/[A-Za-z0-9_]+/out|ee-rlvr-project/tasks|eda_out|codex_out#' $S/watchdog_eda.py > $O/watchdog.py
date +%s > $O/start_epoch
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex exec -m $MODEL -c model_reasoning_effort=$EFF -c model_max_output_tokens=32000 -s workspace-write -c sandbox_workspace_write.network_access=true --skip-git-repo-check -C $W --json -o $O/last_message.txt "Read TASK.md in this directory and carry out the task it describes." < /dev/null > $O/events.jsonl 2> $O/stderr.txt &
CP=$!; echo $CP > $O/pid
( sleep 4; python3 $O/watchdog.py $O/events.jsonl $O/LEAK.txt > $O/watchdog.log 2>&1 ) &
( sleep 6; python3 $S/limiter.py $O/limits.json $O/limits_state.json $(cat $O/start_epoch) > $O/limiter.log 2>&1 ) &
wait $CP
sleep 6
curl -s -X POST http://127.0.0.1:$PORT/finish > /dev/null
mkdir -p $O/controls/attempt; cp -r $O/deliverable/* $O/controls/attempt/ 2>/dev/null
cd $P && .venv/bin/python scripts/grade_controls.py $B $O/controls --timeout 1700 --json $O/grade.json > $O/grade.log 2>&1
python3 - $O $TAG <<'PY'
import json, os, sys
O, tag = sys.argv[1], sys.argv[2]
st = json.load(open(O + "/limits_state.json")) if os.path.exists(O + "/limits_state.json") else {}
g = (json.load(open(O + "/grade.json")) if os.path.exists(O + "/grade.json") else {}).get("attempt", {})
print("RUN", tag, "| limits:", st, "| leak:", open(O + "/LEAK.txt").read()[:200] if os.path.exists(O + "/LEAK.txt") else "none")
print("GRADE passed =", g.get("passed"), "reward =", g.get("reward"))
for c in g.get("checks", []):
    print("   ", c["name"], c.get("value"), c["passed"], "|", str(c.get("detail"))[:170])
print("FINAL:", open(O + "/last_message.txt").read()[:900] if os.path.exists(O + "/last_message.txt") else "")
PY
