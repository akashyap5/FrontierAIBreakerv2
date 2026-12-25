"""Claude's explanation of one problem the board viewer shows, asked for with its "Explain failure" button.

The viewer has already measured the problem, so Claude gets those facts, the failing checks and where the files are,
and mainly has to put them into words. Each explanation is kept, so asking again costs nothing.
"""
import json
import os
import re
import threading

from orchestrator import board_files, run_bundle
from orchestrator.board_view import load_view, read_checks
from orchestrator.config import Cfg
from orchestrator.diagnose import ask_claude
from orchestrator.errors import DiagnoseError

EXPLANATIONS_FILE = "explanations.json"
CHECKS_IN_BRIEF = 12
CHECK_DETAIL_CHARS = 700
FACT_KEYS = ("title", "sub", "text", "layer", "nets", "box", "side_view", "original_layer", "is_original_near")
BRIEF = """An EE expert is looking at one problem on a routed circuit board in a viewer and pressed "Explain failure".
The board was handed in by an AI model for a PCB routing task and graded by a hidden grader. Explain this one problem.

Problem, measured from the board (box is x0, y0, x1, y1 in mm; original_layer is the layer the real product's routing
uses there, and is_original_near says whether that routing passes this spot):
{facts}

How the nets are routed on the handed-in board ("submitted") and on the real product ("original"):
{routes}

Failing checks behind it (name = value, limits, detail; long details were cut off when they were saved):
{checks}

Files, if you need them. Read as little as you can: usually only the part of the grader that makes these checks, and a
search of the prompt for whether the rule was stated.
- Task prompt the model was given: {prompt}
- Grader source: {grader}
- Full grade: {grade}
- Handed-in board: {submitted} (huge; search it, never read it whole)

The project's rules on fairness: limits the prompt does not state are allowed, and a narrow miss still counts as a
fail (say how narrow it is). A fail is unfair only when it comes from a grader mistake, from a limit the original
routing itself breaks, or from information the model could not have had.

Answer in plain text without markdown, at most 170 words, as exactly these four parts, each starting with its label:
What is wrong: what is physically on the board at this spot.
Why it matters: the electrical effect, in one or two sentences.
Compared with the original: what the original does differently here.
Fair fail: start with "Yes", "No" or "Unclear" by the rules above, then why, how large the miss is, whether it matters
electrically, and whether the prompt stated the rule.
Do not repeat the check names. Say so if something is not certain from what you saw."""

_ask_locks = {}                     # (run id, problem id) -> lock, so a second click waits for the first answer
_locks_guard = threading.Lock()


def explain(run_id, run_info, problem_id):
    """The kept or a new explanation of a problem: {reply, session_id, cost_usd}."""
    view = load_view(run_id, run_info)
    problem = next((one for one in view["problems"] if one["id"] == problem_id), None)
    if problem is None:
        raise DiagnoseError("no such problem on this board")
    with _locks_guard:
        lock = _ask_locks.setdefault((run_id, problem_id), threading.Lock())
    with lock:
        kept = read_explanations(run_id).get(problem_id)
        if kept:
            return kept
        explanation = ask(brief(problem, view, board_files.open_files(run_id, run_info)))
        keep_explanation(run_id, problem_id, explanation)
        return explanation


def follow_up(message, session_id):
    """Claude's answer to a question about an explanation it gave in that session."""
    return ask(message, session_id)


def ask(prompt, session_id=None):
    """One turn with Claude at the settings for explanations."""
    cfg = Cfg.load()
    return ask_claude(prompt, session_id, cfg.EXPLAIN_MODEL, cfg.EXPLAIN_EFFORT, cfg.EXPLAIN_TIMEOUT_S)


# ---- the brief ---------------------------------------------------------------------------------------------
def brief(problem, view, files):
    """The question about one problem, with its facts and files."""
    failing = [check for check in read_checks(files.grade) if check["name"] in problem["checks"]]
    routes = {net: view["routes"][net] for net in problem["nets"] if net in view["routes"]}
    return BRIEF.format(facts=json.dumps({key: problem.get(key) for key in FACT_KEYS}, indent=1), routes=json.dumps(routes, indent=1),
                        checks="\n".join(check_line(check) for check in failing[:CHECKS_IN_BRIEF]), prompt=repo_path(files.prompt),
                        grader=", ".join(repo_path(path) for path in files.grader) or "not available",
                        grade=repo_path(files.grade), submitted=repo_path(files.submitted))


def check_line(check):
    """One failing check as a line of the brief."""
    detail = re.sub(r"\s+", " ", str(check.get("detail") or ""))[:CHECK_DETAIL_CHARS]
    return f"- {check['name']} = {check.get('value')} (low {check.get('lo')}, high {check.get('hi')}) {detail}"


def repo_path(path):
    """A path from the repo root, or a note that there is none."""
    return os.path.relpath(path, run_bundle.PROJECT_ROOT) if path else "not available"


# ---- kept explanations -------------------------------------------------------------------------------------
def read_explanations(run_id):
    """{problem id: explanation} given so far for a run."""
    try:
        with open(os.path.join(board_files.view_dir(run_id), EXPLANATIONS_FILE)) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def keep_explanation(run_id, problem_id, explanation):
    """Add one explanation to the run's kept ones."""
    with _locks_guard:
        explanations = read_explanations(run_id) | {problem_id: explanation}
        path = os.path.join(board_files.view_dir(run_id), EXPLANATIONS_FILE)
        with open(path + ".part", "w") as handle:
            json.dump(explanations, handle, indent=1)
        os.replace(path + ".part", path)
