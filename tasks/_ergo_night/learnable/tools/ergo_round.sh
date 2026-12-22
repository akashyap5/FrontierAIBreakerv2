#!/bin/bash
# One learnability round's authoring step: Ergo 1.0 on tasks/_ergo_night/<FOLDER>/bundle, first-party host,
# authoring output flags (full output, no history trim), $BUDGET cap.  Usage: ergo_round.sh FOLDER [BUDGET_USD]
set -u
FOLDER=$1; BUDGET=${2:-3}
L=/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad/exp/learnable
mkdir -p $L
cd "$HOME/ee-rlvr-project"
B=tasks/_ergo_night/$FOLDER/bundle
echo "$(date +%H:%M) $FOLDER: start ergo (\$$BUDGET)" >> $L/learnable.log
DASHBOARD_TITLE="$(python3 -c "import json;print(json.load(open('$B/meta.json'))['title'])")" \
.venv/bin/python -m orchestrator.main --recheck $B --env configs/local.env \
  --set "SOLVER_LADDER=ergo=amazon/ergo-1.0@1" --set SOLVER_PROVIDER=amazon-bedrock --set PASS_K=1 \
  --set MAX_CONCURRENCY=1 --set MAX_REPAIR_RETRIES=0 --set MAX_SOLVER_TURNS=400 --set SOLVER_TOKEN_BUDGET=4000000 \
  --set SOLVER_ATTEMPT_MAX_USD=$BUDGET --set SOLVER_ATTEMPT_TIMEOUT_S=5400 --set GRADE_TIMEOUT_S=300 \
  --set SOLVER_HISTORY_FULL_TURNS=0 --set SOLVER_STDOUT_MAX_CHARS=60000 --set SOLVER_STDERR_MAX_CHARS=10000 \
  --set MAX_RUN_COST_USD=$(python3 -c "print($BUDGET + 1)") > $L/$FOLDER.ergo.out 2>&1
RUN=$(grep -o -m1 'run [0-9]*-[0-9]*-train' $L/$FOLDER.ergo.out | cut -d' ' -f2)
echo "$(date +%H:%M) $FOLDER: ergo done run=$RUN | $(grep -E '=> |done:' $L/$FOLDER.ergo.out | tail -2 | tr '\n' ' ' | cut -c1-250)" >> $L/learnable.log
