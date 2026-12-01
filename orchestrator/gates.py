"""Quality gates for a generated task bundle.

Stage 1: deterministic, in a sandbox: the starter and reference compile/simulate, do-nothing submissions fail, and
the reference passes the oracle with margin, twice with identical results.
Stage 2: fairness audit: static checks plus an LLM judge.
"""
import json
import os
import re

from .llm import extract_json

PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts")
HIDDEN_REVIEW_JUDGE_PROMPT = os.path.join(PROMPTS_DIR, "quality_judge_hidden_review.md")
ORACLE_COMMAND = "python3 oracle_grade.py submission"
DEFAULT_GRADE_TIMEOUT_S = 180
EMPTY_SUBMISSION_MARKER = "submission/.keep"     # keeps the submission directory present when no file is submitted

# Text limits for feedback sent back to the generator / judge
CLIP_CHARS = 1800
DIGEST_CHARS = 2200
DIGEST_DIAGNOSTIC_LINES = 30
DIGEST_TAIL_LINES = 25
GRADE_JSON_CHARS = 1200
FAILED_CHECKS_CHARS = 1500
REFERENCE_GRADE_CHARS = 3000
TRAJECTORIES_CHARS = 12000
JUDGE_ATTEMPTS = 2
REFERENCE_LEAK_FRACTION = 0.5          # more than this share of the reference's lines in the prompt = leaked
MIN_SIGNIFICANT_LINE_CHARS = 12        # shorter reference lines (e.g. "end") are too generic to count as leaks
COMMENT_PREFIXES = ("*", "//", "#")
NUMERIC_LIMITS_HINT_PREFIX = "numeric limits used in oracle_grade.py"

# Simulator output that means the run failed even when the exit code is 0
SOLVER_ERROR_PATTERN = re.compile(r"(singular matrix|timestep too small|fatal error|%error|no such file|"
                                  r"unknown subckt|could not find include|syntax error|simulation\(s\) aborted|"
                                  r"can't find model|unable to find definition)", re.I)
REFERENCE_ERROR_LINE = re.compile(r"(?mi)^\s*error\b")
DIAGNOSTIC_LINE = re.compile(r"error|fail|abort|warning|fatal|singular|too small|unknown|not found|no such|undefined|"
                             r"cannot|can't|traceback|exception", re.I)
NGSPICE_DATA_ROW = re.compile(r"^\s*\d+\s+[-+]?\d\.\d+e[-+]\d+")      # ngspice .print table rows
NETWORK_MODULES = re.compile(r"\b(urllib|requests|socket|http\.client)\b")
GRADER_LIMIT_VALUE = re.compile(r"(?:lo|hi)\s*=\s*(-?\d+\.?\d*(?:e-?\d+)?)")


def clip(text, max_chars=CLIP_CHARS):
    """Keep the head and tail of a long text."""
    text = text or ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars // 2] + "\n...[truncated]...\n" + text[-max_chars // 2:]


def digest_output(output, max_chars=DIGEST_CHARS):
    """Simulator output condensed for LLM repair feedback: diagnostic lines first, then the tail, with printed data
    tables stripped (they otherwise bury the one line that matters)."""
    lines = [line for line in (output or "").splitlines() if line.strip() and not NGSPICE_DATA_ROW.match(line)]
    diagnostic_lines = [line for line in lines if DIAGNOSTIC_LINE.search(line)][:DIGEST_DIAGNOSTIC_LINES]
    tail_lines = lines[-DIGEST_TAIL_LINES:]
    return clip("diagnostic lines:\n" + ("\n".join(diagnostic_lines) or "(none)")
                + "\n\nlast lines of output:\n" + "\n".join(tail_lines), max_chars)


def parse_grade(exec_result):
    """Last JSON-object line of the grader's stdout -> dict, or None if the oracle broke protocol."""
    for line in reversed((exec_result.get("stdout") or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and "passed" in parsed:
            return parsed
    return None


def grade(sandbox, bundle, tree, tag, timeout=DEFAULT_GRADE_TIMEOUT_S):
    """Grade a submission tree inside `sandbox`. The oracle and the submission are uploaded into a fresh directory
    grade_<tag>; returns {"grade": dict|None, "raw": exec result}."""
    files = dict(bundle.oracle_files)
    files.update({"submission/" + path: content for path, content in tree.items()})
    files.setdefault(EMPTY_SUBMISSION_MARKER, "")
    grading_dir = f"grade_{tag}"
    sandbox.push(files, grading_dir)
    exec_result = sandbox.exec(ORACLE_COMMAND, cwd=grading_dir, timeout=timeout)
    return {"grade": parse_grade(exec_result), "raw": exec_result}


def failed_checks(grade_result):
    return [check for check in (grade_result or {}).get("checks", []) if not check.get("passed")]


# --- stage 1 -------------------------------------------------------------------------------------------------------

class CheckList:
    """Stage 1 check results in order: [{"name", "ok", "detail"}]."""

    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)


def stage1(pool, bundle, cfg):
    """Returns {"ok": bool, "checks": [{name, ok, detail}], "feedback": str, "reference_grade": dict, "tools": ...}."""
    checks = CheckList()
    structure_errors = bundle.validate()
    if not checks.add("structure", not structure_errors, "; ".join(structure_errors)):
        return stage1_result(checks.checks, None)
    with pool.claim() as sandbox:
        worker_tools = sandbox.health().get("tools", {})
        check_starter_and_reference_run(sandbox, bundle, cfg, checks)
        check_do_nothing_submissions_fail(sandbox, bundle, cfg, checks)
        reference_grade = check_reference_passes(sandbox, bundle, cfg, checks)
    result = stage1_result(checks.checks, reference_grade)
    result["tools"] = worker_tools
    return result


def check_starter_and_reference_run(sandbox, bundle, cfg, checks):
    """Compile / mesh / convergence: the starter and the reference both run through the headless solver."""
    for label, tree in (("starter", bundle.submission()), ("reference", bundle.submission(bundle.reference))):
        ok, detail = _sanity_run(sandbox, bundle.meta["sanity_cmd"], label, tree, cfg)
        checks.add(f"compile_{label}", ok, detail)


def _sanity_run(sandbox, sanity_cmd, label, tree, cfg):
    """(ok, detail) of running the bundle's sanity command on one tree."""
    run_dir = f"sanity_{label}"
    sandbox.push(tree, run_dir)
    run = sandbox.exec(sanity_cmd, cwd=run_dir, timeout=cfg.GRADE_TIMEOUT_S)
    output = run["stdout"] + "\n" + run["stderr"]
    if run["exit_code"] != 0:
        return False, (f"`{sanity_cmd}` exited {run['exit_code']}" + (" (timeout)" if run["timed_out"] else "")
                       + f"\n{digest_output(output)}")
    solver_error = SOLVER_ERROR_PATTERN.search(output)
    if solver_error:       # hard solver failures are fatal for the starter as well
        return False, f"`{sanity_cmd}` printed a solver error ('{solver_error.group(0)}'):\n{digest_output(output)}"
    if label == "reference" and REFERENCE_ERROR_LINE.search(output):
        return False, ("the reference run printed Error lines (every measurement must evaluate cleanly for the "
                       f"reference):\n{digest_output(output)}")
    return True, ""


def check_do_nothing_submissions_fail(sandbox, bundle, cfg, checks):
    """The unmodified starter, an empty submission and every declared trivial baseline must FAIL cleanly."""
    do_nothing = [("starter", bundle.submission()), ("empty", bundle.submission(drop=True))]
    do_nothing += [(f"baseline_{name}", bundle.submission(files)) for name, files in bundle.baselines.items()]
    for label, tree in do_nothing:
        graded = grade(sandbox, bundle, tree, f"nop_{label}", cfg.GRADE_TIMEOUT_S)
        if graded["grade"] is None:
            checks.add(f"nop_{label}", False, "oracle_grade.py did not print a result JSON for this submission "
                       f"(it must grade ANY input without crashing). exit={graded['raw']['exit_code']}\n"
                       f"{digest_output(graded['raw']['stdout'] + graded['raw']['stderr'])}")
        elif graded["grade"].get("passed") or float(graded["grade"].get("reward") or 0) > 0:
            checks.add(f"nop_{label}", False, f"the oracle PASSED the '{label}' submission — task is trivially "
                       f"solved / grader is exploitable. result: {clip(json.dumps(graded['grade']), GRADE_JSON_CHARS)}")
        else:
            checks.add(f"nop_{label}", True)


def check_reference_passes(sandbox, bundle, cfg, checks):
    """The golden reference must pass, with margin, deterministically (graded twice). Returns its grade."""
    first = grade(sandbox, bundle, bundle.submission(bundle.reference), "ref1", cfg.GRADE_TIMEOUT_S)
    second = grade(sandbox, bundle, bundle.submission(bundle.reference), "ref2", cfg.GRADE_TIMEOUT_S)
    reference_grade = first["grade"]
    if reference_grade is None:
        checks.add("oracle_reference", False, f"oracle_grade.py printed no result JSON for the reference. "
                   f"exit={first['raw']['exit_code']}\n{digest_output(first['raw']['stdout'] + first['raw']['stderr'])}")
        return None
    if not reference_grade.get("passed"):
        checks.add("oracle_reference", False, "the reference solution FAILS the oracle. failed checks: "
                   f"{clip(json.dumps(failed_checks(reference_grade)), FAILED_CHECKS_CHARS)} errors: "
                   f"{clip(json.dumps(reference_grade.get('errors')), GRADE_JSON_CHARS)}")
        return reference_grade
    checks.add("oracle_reference", True)
    _check_reference_margin(reference_grade, cfg, checks)
    is_deterministic = second["grade"] is not None and second["grade"].get("checks") == reference_grade.get("checks")
    checks.add("oracle_deterministic", is_deterministic, "two gradings of the same reference produced different results")
    return reference_grade


def _check_reference_margin(reference_grade, cfg, checks):
    margins = {name: value for name, value in (reference_grade.get("margins") or {}).items()
               if isinstance(value, (int, float))}
    count_checks = [check for check in reference_grade.get("checks", []) if check.get("kind") == "count"]
    if not margins and count_checks:
        checks.add("oracle_margin", True)      # purely discrete task (e.g. DRC error counts): no margin concept
    elif not margins:
        checks.add("oracle_margin", False, "the oracle reports no numeric margins; use eelib.Grader.check() "
                   "for every numeric limit so engineering margin can be verified")
    else:
        tightest = min(margins, key=margins.get)
        checks.add("oracle_margin", margins[tightest] >= cfg.MIN_REF_MARGIN,
                   f"reference clears '{tightest}' by only {margins[tightest]:.2%} (need >= {cfg.MIN_REF_MARGIN:.0%}; "
                   f"margin is relative to |limit| for one-sided limits and to the window width for lo/hi windows); "
                   f"improve the reference or relax that limit. margins={json.dumps(margins)}")


def stage1_result(checks, reference_grade):
    failed = [check for check in checks if not check["ok"]]
    feedback = "\n\n".join(f"[STAGE 1 FAILED: {check['name']}]\n{check['detail']}" for check in failed)
    return {"ok": not failed, "checks": checks, "feedback": feedback, "reference_grade": reference_grade}


# --- stage 2 -------------------------------------------------------------------------------------------------------

def static_audit(bundle):
    """Deterministic fairness checks. Returns (hard_issues, hints_for_judge)."""
    prompt, oracle = bundle.files["task_prompt.md"], bundle.files["oracle_grade.py"]
    hard_issues = _unnamed_submission_files(bundle, prompt)
    if re.search(r"reference_solution|trivial_baselines", oracle):
        hard_issues.append("oracle_grade.py references reference_solution/ or trivial_baselines/ (not present at grading time)")
    if NETWORK_MODULES.search(oracle):
        hard_issues.append("oracle_grade.py uses network modules; sandboxes have no egress")
    if re.search(r"\brandom\b", oracle) and not re.search(r"seed\(", oracle):
        hard_issues.append("oracle_grade.py uses randomness without a fixed seed (grading must be deterministic)")
    hard_issues += _leaked_references(bundle, prompt)
    return hard_issues, _unstated_limit_hints(prompt, oracle)


def _unnamed_submission_files(bundle, prompt):
    prompt_lower = prompt.lower()
    return [f"task_prompt.md never names the file the solver must edit: {path}"
            for path in bundle.meta["submission_files"] if path.split("/")[-1].lower() not in prompt_lower]


def _leaked_references(bundle, prompt):
    """Reference files whose significant lines mostly appear in the prompt (and not already in the starter)."""
    issues = []
    for name, reference_text in bundle.reference.items():
        significant_lines = [line.strip() for line in reference_text.splitlines()
                             if len(line.strip()) > MIN_SIGNIFICANT_LINE_CHARS
                             and not line.strip().startswith(COMMENT_PREFIXES)]
        leaked = [line for line in significant_lines if line in prompt and line not in bundle.workspace.get(name, "")]
        if significant_lines and len(leaked) / len(significant_lines) > REFERENCE_LEAK_FRACTION:
            issues.append(f"task_prompt.md leaks most of the reference solution for {name}")
    return issues


def _unstated_limit_hints(prompt, oracle):
    """Numeric limits in the grader that the prompt never mentions: the judge must look closely."""
    limit_values = set(GRADER_LIMIT_VALUE.findall(oracle))
    missing = sorted(value for value in limit_values if value.rstrip("0").rstrip(".") not in prompt and value not in prompt)
    if not missing:
        return []
    return [f"{NUMERIC_LIMITS_HINT_PREFIX} that do not appear verbatim in task_prompt.md "
            f"(may be stated with a different unit prefix — verify each): {missing}"]


def stage2(llm, bundle, cfg, judge_system, ref_grade=None, trajectories=None):
    """LLM-as-judge fairness audit. Returns {"fair", "issues", "patch_suggestion", "feedback", ...}."""
    hard_issues, hints = static_audit(bundle)
    if bundle.meta.get("fairness") == "hidden_review":      # unspoken-rule tasks are judged by a second standard
        with open(HIDDEN_REVIEW_JUDGE_PROMPT) as extra_prompt:
            judge_system = judge_system + "\n\n" + extra_prompt.read()
        hints = [hint for hint in hints if not hint.startswith(NUMERIC_LIMITS_HINT_PREFIX)]
    judge_request = _judge_request(bundle, ref_grade, hints, trajectories)
    verdict = _ask_judge(llm, cfg, judge_system, judge_request)
    return _finalize_verdict(bundle, verdict, hard_issues)


def _judge_request(bundle, ref_grade, hints, trajectories):
    parts = ["Audit this task bundle.", bundle.render()]
    if ref_grade:
        parts.append("Grader output on the reference solution (verified in sandbox):\n"
                     + json.dumps(ref_grade)[:REFERENCE_GRADE_CHARS])
    if hints:
        parts.append("Static-audit hints:\n- " + "\n- ".join(hints))
    if trajectories:
        parts.append("ALL solver rollouts FAILED this task. Decide whether that is because the task is unfair, "
                     "underspecified or physically impossible (fair=false), or merely hard (fair=true). "
                     "Failure summaries:\n" + "\n---\n".join(trajectories)[:TRAJECTORIES_CHARS])
    return "\n\n".join(parts)


def _ask_judge(llm, cfg, judge_system, judge_request):
    """The judge's verdict dict; a reply without a boolean "fair" is retried, then counted as unfair."""
    for _ in range(JUDGE_ATTEMPTS):
        reply = llm.text(cfg.JUDGE_MODEL, judge_system, judge_request, temperature=0, tag="judge",
                         reasoning=cfg.JUDGE_REASONING)
        verdict = extract_json(reply)
        if isinstance(verdict, dict) and isinstance(verdict.get("fair"), bool):
            return verdict
    return {"fair": False, "issues": ["judge returned no parseable verdict"], "patch_suggestion": ""}


def _finalize_verdict(bundle, verdict, hard_issues):
    issues = [str(issue) for issue in (verdict.get("issues") or [])]
    if hard_issues:
        verdict["fair"] = False
        issues = [f"[static] {issue}" for issue in hard_issues] + issues
    if bundle.meta.get("fairness") == "external_benchmark" and not hard_issues:
        # A task lifted unchanged from a published benchmark: the judge's findings are recorded, not enforced. Its
        # fairness is decided per failed attempt, by hand (README: every failure is checked for objective defects).
        verdict["advisory_unfair"], verdict["fair"] = not verdict["fair"], True
    verdict["issues"] = issues
    verdict.setdefault("patch_suggestion", "")
    verdict["feedback"] = "" if verdict["fair"] else (
        "[STAGE 2 FAILED: fairness / quality audit]\nIssues:\n- " + "\n- ".join(issues)
        + f"\nSuggested patch: {verdict['patch_suggestion']}")
    return verdict
