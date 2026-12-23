"""Claude's part of expert review: the review chat and the fairness analysis written when a task enters review.

Both run headless Claude Code on the local subscription with read-only tools (orchestrator/diagnose.py), primed with
the task's review context (orchestrator/review_context.py): Claude's notes, the expert's notes, every run's outcome
and where the bundle, grader, gold and hand-ins are.
"""
import json
import re

from orchestrator import review_context
from orchestrator.config import Cfg
from orchestrator.diagnose import ask_claude
from orchestrator.errors import DiagnoseError
from orchestrator.expert_review import VERDICTS

FILES_NOTE = """Files you can read (paths from the repo root; a folder may be missing if it is still in R2 only, in
which case say so: the expert can press "Fetch files from R2" on the run):
- Each run's task bundle: task_prompt.md (what the solver read), workspace/ (what the solver got), oracle/ and
  oracle_grade.py (the hidden grader), reference_solution/ (gold), FIX_REPORT.md when Ergo re-authored it.
- Each run's output folder: grade.json (every check), deliverable/ (the hand-in), attempt_summary.json, logs.
  Its bundle_dir.txt names the run's task bundle when the list says "unknown"; bundles live under tasks/_ergo_night/.
- Project rules and notes: breaker_loop/masterPrompt/MASTER_AUTHORING_RULES.md, breaker_loop/expert_review.json,
  breaker_loop/result_overrides.json, docs/."""

CHAT_BRIEF = """You are helping a human EE expert review one breaker task: a PCB routing task authored by an AI (Ergo)
that frontier models fail. The expert decides whether each fail is real and what to change in the task or grader.
Check claims against the files before stating them, and say plainly when something is unverified.

Task: {label} (review key {key}; board {board})
Claude's fairness verdict: {verdict}
Claude's fairness notes:
{fairness_notes}

Expert's improvement notes so far:
{improvement_notes}

Runs on this task:
{runs}

{files_note}

Answer the expert's questions. Keep answers short and concrete."""

ANALYSIS_BRIEF = """You are writing the fairness critique of one breaker task for a human EE expert. The task is a PCB
routing task authored by an AI (Ergo); the runs below are frontier models' attempts. Rules the project holds: gold
(reference_solution/) must pass every check; hidden limits are allowed (0.1% skew, spacing tiers of at least 95%
share, skew tiers up to 0.3%); borderline fails count as fails with the reason stated; a fail is unfair when it comes
from a grader bug, a limit gold itself breaks, or information the solver could not have.

Task: {label} (review key {key})
Runs on this task:
{runs}

{files_note}

Read the prompt, the grader (oracle/), gold's grade if recorded, and each run's grade.json. Then write:
1. One paragraph: what the solver must do, what the prompt states, what is hidden, whether gold passes, and whether
   each model's fail is real (cite check names and values).
2. "Hidden from the solver:" bullets (each hidden limit with its value).
3. "Grader issues:" bullets with file:line, or "none found".
4. "Suggested fixes:" bullets.

End your answer with one JSON object on its own, fenced as ```json, with keys "verdict" (one of {verdicts}) and
"fairness_notes" (the whole critique above as one string, sections separated by blank lines, bullets as "• ")."""

JSON_BLOCK_PATTERN = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)


def brief_fields(context):
    """The context's fields as the briefs' placeholders."""
    return {"label": context.get("label") or context["key"], "key": context["key"], "board": context.get("board") or "?",
            "verdict": context.get("verdict") or "not analysed yet",
            "fairness_notes": context.get("fairness_notes") or "(none yet)",
            "improvement_notes": context.get("improvement_notes") or "(none yet)",
            "runs": review_context.runs_text(context), "files_note": FILES_NOTE, "verdicts": ", ".join(VERDICTS)}


def answer(context, message, session_id=None):
    """Claude's reply to one chat message about the review task; returns {"reply", "session_id", "cost_usd"}."""
    cfg = Cfg.load()
    prompt = message if session_id else CHAT_BRIEF.format(**brief_fields(context)) + "\n\nExpert: " + message
    return ask_claude(prompt, session_id, cfg.REVIEW_MODEL, cfg.REVIEW_EFFORT, cfg.DIAGNOSE_TIMEOUT_S)


def analyse(context):
    """Claude's (verdict, fairness notes, cost in USD) for the task; raises DiagnoseError on an unusable answer."""
    cfg = Cfg.load()
    reply = ask_claude(ANALYSIS_BRIEF.format(**brief_fields(context)), None, cfg.REVIEW_MODEL, cfg.REVIEW_EFFORT,
                       cfg.REVIEW_ANALYSIS_TIMEOUT_S)
    blocks = JSON_BLOCK_PATTERN.findall(reply["reply"])
    if not blocks:
        raise DiagnoseError("the analysis ended without its JSON block: " + reply["reply"][-400:])
    result = json.loads(blocks[-1])
    if result.get("verdict") not in VERDICTS or not result.get("fairness_notes"):
        raise DiagnoseError(f"the analysis gave verdict {result.get('verdict')!r} or no notes")
    return result["verdict"], result["fairness_notes"], reply.get("cost_usd")
