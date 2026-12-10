#!/bin/zsh
# Check one Astra-written bundle with the pipeline and run Kimi K3.1 Pro on it once. If the pipeline's first check
# rejects it, hand the verdict back to Astra for ONE repair and try again. No Kimi run starts after the deadline.
# usage: verify.sh N GEN_DIR DEADLINE_EPOCH
cd "$(dirname "$0")/../.."; N=$1; G=$2; DEADLINE=$3; D=tasks/design_budget; CODEX=/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex
for try in 1 2; do
  [ -f $G/bundle/meta.json ] || { echo "[g$N] no bundle written"; exit 0; }
  if (( $(date +%s) > DEADLINE )); then echo "[g$N] past the start deadline, not run (try $try)"; exit 0; fi
  rm -rf $D/bundle_g$N; cp -R $G/bundle $D/bundle_g$N
  .venv/bin/python -m orchestrator.main --mode training --env configs/local.env --recheck $D/bundle_g$N --set MAX_REPAIR_RETRIES=0 --set "SOLVER_LADDER=kimi=moonshotai/kimi-k3.1-pro@1" --set SOLVER_REASONING=max --set SOLVER_MAX_PRICE=1.5,9.5 --set MAX_SOLVER_TURNS=80 --set SOLVER_TOKEN_BUDGET=300000 --set SOLVER_REPLY_MAX_TOKENS=32000 --set SOLVER_CMD_TIMEOUT_S=300 --set GRADE_TIMEOUT_S=600 --set MAX_RUN_COST_USD=2.5 2>&1 | grep -v -i "sk-or\|api_key" > $D/run_g${N}_try$try.log
  echo "[g$N] try $try $(date +%H:%M)"; grep -E "run 2026|stage1|stage2|pass@|failure|=> " $D/run_g${N}_try$try.log | cut -c1-300
  grep -q "rejected_stage1\|=> error\|invalid" $D/run_g${N}_try$try.log || exit 0
  [ $try = 2 ] && exit 0
  R=$(grep -o "runs/2026[0-9-]*-train" $D/run_g${N}_try1.log | head -1)
  .venv/bin/python - $R > $G/feedback.txt <<'PY'
import json,glob,sys
for f in sorted(glob.glob(sys.argv[1]+"/tasks/*/gates/attempt_*.json")):
    d=json.load(open(f)); s=d.get("stage1") or {}
    print("PIPELINE VERDICT (stage 1):", "ok" if s.get("ok") else "REJECTED")
    for c in s.get("checks",[]):
        if not c.get("ok"): print("- FAILED CHECK", c["name"], ":", str(c.get("detail"))[:3000])
    print(str(d.get("feedback") or "")[:6000])
PY
  ( cd $G && $CODEX --search exec -m gpt-6.2-astra -c model_reasoning_effort=high --skip-git-repo-check --sandbox workspace-write "Read FAMILY_PROMPT.md and feedback.txt in this folder. The pipeline rejected your bundle; fix exactly what feedback.txt reports, make sure the real-design section of FAMILY_PROMPT.md is met (use web search for the datasheet figures and fill in real_basis), rewrite the affected files under bundle/, then stop." < /dev/null > out_repair.txt 2> stderr_repair.txt )
done
