# Summarize frontier models' attempts on {code} and say what could break them

Frontier models (Claude Opus 5.5 high, Claude Fable 5.2 high, Gemini 4 Neon high) ran {code}, a PCB routing task
on the {board} board. Later rounds will author harder variants from your summaries instead of from the raw
traces, so the summaries must keep what an author needs and drop the rest. The attempt files are headed "Kimi
attempt" for historical reasons; the label says the model (OPUS, FABLE, NEON).

## Read (each file whole, once)
1. `./MASTER_AUTHORING_RULES.md` and `./DOCUMENTED_FRONTIER_BREAKS.md`: the authoring rules and the failures
   recorded so far.
2. `versions/<label>/task_prompt.md`: the prompt the models saw.
3. `kimi_runs/<label>-A<n>.md`: each attempt with reasoning, commands, output and the grader's verdict.

## Write `summaries/RUN_SUMMARIES.md`
One section per attempt, headed exactly `## <label>-A<n>` ({labels}), at most about 4,000 characters each:
- Outcome line: PASS/FAIL, stop reason, replies, cost.
- Grader verdict: copy every failing check's row from the attempt file unchanged (name, value, limit). For a pass,
  copy the 3-4 checks with the smallest margin. Do not round or restate numbers.
- Approach, with turn numbers: what the model checked, what it computed, how it routed.
- Where it went wrong (fails) or what made it work (passes): the decisive turns and the values the model saw then.
  Say whether the model ever looked for the hidden criterion it failed.

## Write `summaries/LEVER_ANALYSIS.md` (at most one page)
- Each model's margin on every check that came close (value against limit), from the passes and the fails.
- What the passing models did that the failing models did not.
- Candidate changes that would make a careful engineer still pass but the observed models fail: which hidden
  engineering criterion, which longer or denser stretch, which coupled constraints, with the attempt evidence.
  Say plainly that this is a handful of attempts, not proof.

## How to work
Few turns: read with `cat`, write each file in one call. Put scratch files under `/sandbox/scratch`. Stop when both
files are written. Budget: ${budget}.
