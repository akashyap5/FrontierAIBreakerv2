#!/bin/bash
# Learnability measurement (user 12-08): Kimi K3.1 Pro high x3 on one task bundle, $8.25 / 150 turns per attempt,
# first-party host first. Usage: kimi_x3.sh BUNDLE_DIR TAG "DASHBOARD SUFFIX"
set -u
S=/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad
L=$S/exp/learnable
B=$1; TAG=$2; SUFFIX=${3:-Kimi K3.1 Pro high x3 (learnability)}
# Each attempt holds two pod slots (solver + grader), so MAX_CONCURRENCY 6 runs all three at once.
CONCURRENCY=${KIMI_CONCURRENCY:-6}
K=${KIMI_K:-3}   # attempts; fewer when rerunning void attempts
# KIMI_EXTRA: more --set options, e.g. "--set RESUME_FROM=runs/<run>/tasks/<task>/rollouts" to continue a cut-off run
cd "$HOME/ee-rlvr-project"
TITLE="$(python3 -c "import json;print(json.load(open('$B/meta.json'))['title'])")"
echo "$(date +%H:%M) $TAG: start kimi x$K on $B" >> $L/learnable.log
# Void attempts (no grade: API error, pod lost, grader no result) are always resumed from their checkpoint, never
# restarted (user, 12-08: time lost is fine, cost is not). The last job's output stays in $L/$TAG.out.
MAX_RESUMES=${KIMI_MAX_RESUMES:-4}
run_job() {
DASHBOARD_TITLE="$TITLE - $SUFFIX" .venv/bin/python -m orchestrator.main --recheck $B --env configs/local.env \
  --set SOLVER_LADDER=kimi=moonshotai/kimi-k3.1-pro@$K --set PASS_K=$K --set MAX_CONCURRENCY=$CONCURRENCY --set MAX_REPAIR_RETRIES=0 \
  --set SOLVER_REASONING=high --set MAX_SOLVER_TURNS=${KIMI_TURNS:-150} --set SOLVER_TOKEN_BUDGET=4000000 \
  --set SOLVER_PROVIDER=moonshotai/mxfp4,nebius/fp4,baseten/fp8 \
  --set SOLVER_ATTEMPT_MAX_USD=8.25 --set SOLVER_ATTEMPT_TIMEOUT_S=10800 --set GRADE_TIMEOUT_S=800 \
  --set MAX_RUN_COST_USD=${KIMI_RUN_CAP:-26} --set MIN_REF_MARGIN=0 "$@" > $L/$TAG.out 2>&1
}
count_voids() {
  RUN_ID=$(grep -o -m1 'run [0-9]*-[0-9]*-train' $L/$TAG.out | cut -d' ' -f2)
  python3 -c "
import glob, json
paths = glob.glob('runs/$RUN_ID/tasks/*/rollouts/kimi*.json')
print(sum(1 for p in paths if not (json.load(open(p)).get('grade') or {}).get('checks')) if paths else -1)"
}
run_job ${KIMI_EXTRA:-}
for resume in $(seq 1 $MAX_RESUMES); do
  VOIDS=$(count_voids)
  [ "$VOIDS" -gt 0 ] 2>/dev/null || break
  # count_voids runs in a subshell, so its RUN_ID never reaches here: set it again (under set -u its absence
  # killed the launcher, 12-09 05:07 and 07:14)
  RUN_ID=$(grep -o -m1 'run [0-9]*-[0-9]*-train' $L/$TAG.out | cut -d' ' -f2)
  ROLLOUTS=$(dirname $(ls runs/$RUN_ID/tasks/*/rollouts/kimi*.json | head -1))
  echo "$(date +%H:%M) $TAG: $VOIDS void attempt(s) in $RUN_ID, resume $resume from $ROLLOUTS" >> $L/learnable.log
  mv $L/$TAG.out $L/$TAG.try$resume.out
  run_job --set RESUME_FROM=$ROLLOUTS
done
echo "$(date +%H:%M) $TAG: done | $(grep -E 'pass@|=> |done:' $L/$TAG.out | tail -3 | tr '\n' ' ' | cut -c1-300)" >> $L/learnable.log
