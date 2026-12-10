#!/bin/bash
# Restart after the 09:31 kill: Astra's CP-1 review (third try) and TIA-1 re-check, together, both by 11:35.
set -u
P=/Users/user/ee-rlvr-project
CODEX=/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex
DEADLINE_NOTE="Hard deadline: append your REVIEW.md section by 11:35 local time (check with \`date\`); everything is stopped at 11:50 and an unwritten review is lost. If time runs short, write the verdict with the evidence you have and list what you could not check."
RESUME_NOTE="Your previous attempts were cut off (a usage limit, then a killed process) before writing the review; reuse the probes and results already saved in that folder where they are still valid."

astra() {   # astra OUT_DIR PREFIX PROMPT
  $CODEX exec -m gpt-6.2-astra -c model_reasoning_effort=high -c model_reasoning_summary=detailed -s workspace-write \
    -c sandbox_workspace_write.network_access=true --skip-git-repo-check -C $P --json -o $1/$2_last.txt "$3" \
    < /dev/null > $1/$2_events.jsonl 2> $1/$2_stderr.txt
  echo "$(date +%H:%M) $1 $2 exit $? | $(tail -1 $1/$2_last.txt 2>/dev/null)"
}
cd $P
mkdir -p tasks/tia_optical/astra_review/recheck
echo "$(date +%H:%M) starting CP-1 review and TIA-1 re-check"
astra tasks/chargepump_pll/astra_review run3 "Read tasks/chargepump_pll/ASTRA_REVIEW_BRIEF.md and carry out the review it describes. $RESUME_NOTE $DEADLINE_NOTE" &
astra tasks/tia_optical/astra_review recheck "Read tasks/tia_optical/ASTRA_RECHECK_BRIEF.md and do what it says. $DEADLINE_NOTE" &
wait
grep -l "usage limit" tasks/chargepump_pll/astra_review/run3_events.jsonl tasks/tia_optical/astra_review/recheck_events.jsonl 2>/dev/null
echo "$(date +%H:%M) Astra jobs done"
