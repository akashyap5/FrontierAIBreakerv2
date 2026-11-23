"""Stage 1 (compile / NOP / oracle, deterministic, in-sandbox) and Stage 2 (static audit + LLM judge)."""
import json, os, re
from .llm import extract_json

ERR_PATTERNS = re.compile(r"(singular matrix|timestep too small|fatal error|%error|no such file|"
                          r"unknown subckt|could not find include|syntax error|simulation\(s\) aborted|"
                          r"can't find model|unable to find definition)", re.I)


def _clip(s, n=1800):
    s = s or ""
    return s if len(s) <= n else s[:n // 2] + "\n...[truncated]...\n" + s[-n // 2:]


_DIAG = re.compile(r"error|fail|abort|warning|fatal|singular|too small|unknown|not found|no such|undefined|"
                   r"cannot|can't|traceback|exception", re.I)
_TABLE = re.compile(r"^\s*\d+\s+[-+]?\d\.\d+e[-+]\d+")      # ngspice .print data rows


def _digest(out, n=2200):
    """Solver output condensed for LLM repair feedback: diagnostic lines first, then the tail, with
    printed data tables stripped (they otherwise bury the one line that matters)."""
    lines = [l for l in (out or "").splitlines() if l.strip() and not _TABLE.match(l)]
    diag = [l for l in lines if _DIAG.search(l)][:30]
    tail = lines[-25:]
    return _clip("diagnostic lines:\n" + ("\n".join(diag) or "(none)") + "\n\nlast lines of output:\n" + "\n".join(tail), n)


def parse_grade(res):
    """Last JSON-object line of the grader's stdout -> dict, or None if the oracle broke protocol."""
    for line in reversed((res.get("stdout") or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
                if isinstance(d, dict) and "passed" in d:
                    return d
            except json.JSONDecodeError:
                pass
    return None


def grade(sb, bundle, tree, tag, timeout=180):
    """Grade a submission tree inside sandbox `sb`. The oracle and the submission are uploaded into a
    fresh directory; returns {"grade": dict|None, "raw": exec result}."""
    files = dict(bundle.oracle_files)
    files.update({"submission/" + k: v for k, v in tree.items()})
    files.setdefault("submission/.keep", "")
    d = f"grade_{tag}"
    sb.push(files, d)
    res = sb.exec("python3 oracle_grade.py submission", cwd=d, timeout=timeout)
    return {"grade": parse_grade(res), "raw": res}


def _failed_checks(g):
    return [c for c in (g or {}).get("checks", []) if not c.get("passed")]


def stage1(pool, bundle, cfg):
    """Returns {"ok": bool, "checks": [{name, ok, detail}], "feedback": str, "reference_grade": dict}."""
    checks, ref_grade = [], None

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    errs = bundle.validate()
    if not add("structure", not errs, "; ".join(errs)):
        return _s1_result(checks, None)

    meta = bundle.meta
    with pool.claim() as sb:
        tools = sb.health().get("tools", {})
        # 1. compile / mesh / convergence: starter and reference both run through the headless solver
        for label, tree in (("starter", bundle.submission()), ("reference", bundle.submission(bundle.reference))):
            sb.push(tree, f"sanity_{label}")
            r = sb.exec(meta["sanity_cmd"], cwd=f"sanity_{label}", timeout=cfg.GRADE_TIMEOUT_S)
            out = r["stdout"] + "\n" + r["stderr"]
            ok = r["exit_code"] == 0
            detail = "" if ok else f"`{meta['sanity_cmd']}` exited {r['exit_code']}" + (" (timeout)" if r["timed_out"] else "") + f"\n{_digest(out)}"
            m = ERR_PATTERNS.search(out) if ok else None
            if m:      # hard solver failures are fatal for the starter as well
                ok, detail = False, f"`{meta['sanity_cmd']}` printed a solver error ('{m.group(0)}'):\n{_digest(out)}"
            elif ok and label == "reference" and re.search(r"(?mi)^\s*error\b", out):
                ok, detail = False, ("the reference run printed Error lines (every measurement must evaluate "
                                     f"cleanly for the reference):\n{_digest(out)}")
            add(f"compile_{label}", ok, detail)

        # 2. NOP: unmodified starter, empty submission and every declared trivial baseline must FAIL cleanly
        nops = [("starter", bundle.submission()), ("empty", bundle.submission(drop=True))]
        nops += [(f"baseline_{n}", bundle.submission(files)) for n, files in bundle.baselines.items()]
        for label, tree in nops:
            g = grade(sb, bundle, tree, f"nop_{label}", cfg.GRADE_TIMEOUT_S)
            if g["grade"] is None:
                add(f"nop_{label}", False, "oracle_grade.py did not print a result JSON for this submission "
                    f"(it must grade ANY input without crashing). exit={g['raw']['exit_code']}\n"
                    f"{_digest(g['raw']['stdout'] + g['raw']['stderr'])}")
            elif g["grade"].get("passed") or float(g["grade"].get("reward") or 0) > 0:
                add(f"nop_{label}", False, f"the oracle PASSED the '{label}' submission — task is trivially "
                    f"solved / grader is exploitable. result: {_clip(json.dumps(g['grade']), 1200)}")
            else:
                add(f"nop_{label}", True)

        # 3. oracle: golden reference must pass, with margin, deterministically
        g1 = grade(sb, bundle, bundle.submission(bundle.reference), "ref1", cfg.GRADE_TIMEOUT_S)
        g2 = grade(sb, bundle, bundle.submission(bundle.reference), "ref2", cfg.GRADE_TIMEOUT_S)
        ref_grade = g1["grade"]
        if ref_grade is None:
            add("oracle_reference", False, f"oracle_grade.py printed no result JSON for the reference. "
                f"exit={g1['raw']['exit_code']}\n{_digest(g1['raw']['stdout'] + g1['raw']['stderr'])}")
        elif not ref_grade.get("passed"):
            add("oracle_reference", False, "the reference solution FAILS the oracle. failed checks: "
                f"{_clip(json.dumps(_failed_checks(ref_grade)), 1500)} errors: {_clip(json.dumps(ref_grade.get('errors')), 1200)}")
        else:
            add("oracle_reference", True)
            margins = {k: v for k, v in (ref_grade.get("margins") or {}).items() if isinstance(v, (int, float))}
            counts = [c for c in ref_grade.get("checks", []) if c.get("kind") == "count"]
            if not margins and counts:
                add("oracle_margin", True)      # purely discrete task (e.g. DRC error counts): no margin concept
            elif not margins:
                add("oracle_margin", False, "the oracle reports no numeric margins; use eelib.Grader.check() "
                    "for every numeric limit so engineering margin can be verified")
            else:
                worst = min(margins, key=margins.get)
                add("oracle_margin", margins[worst] >= cfg.MIN_REF_MARGIN,
                    f"reference clears '{worst}' by only {margins[worst]:.2%} (need >= {cfg.MIN_REF_MARGIN:.0%}; margin is relative to |limit| "
                    f"for one-sided limits and to the window width for lo/hi windows); "
                    f"improve the reference or relax that limit. margins={json.dumps(margins)}")
            same = g2["grade"] is not None and g2["grade"].get("checks") == ref_grade.get("checks")
            add("oracle_deterministic", same, "two gradings of the same reference produced different results")
    res = _s1_result(checks, ref_grade)
    res["tools"] = tools
    return res


def _s1_result(checks, ref_grade):
    bad = [c for c in checks if not c["ok"]]
    fb = "\n\n".join(f"[STAGE 1 FAILED: {c['name']}]\n{c['detail']}" for c in bad)
    return {"ok": not bad, "checks": checks, "feedback": fb, "reference_grade": ref_grade}


# ----------------------------------------------------------------------------- stage 2

def static_audit(bundle):
    """Deterministic fairness checks. Returns (hard_issues, hints_for_judge)."""
    hard, hints = [], []
    prompt = bundle.files["task_prompt.md"]
    oracle = bundle.files["oracle_grade.py"]
    low = prompt.lower()
    for f in bundle.meta["submission_files"]:
        if f.split("/")[-1].lower() not in low:
            hard.append(f"task_prompt.md never names the file the solver must edit: {f}")
    if re.search(r"reference_solution|trivial_baselines", oracle):
        hard.append("oracle_grade.py references reference_solution/ or trivial_baselines/ (not present at grading time)")
    if re.search(r"\b(urllib|requests|socket|http\.client)\b", oracle):
        hard.append("oracle_grade.py uses network modules; sandboxes have no egress")
    if re.search(r"\brandom\b", oracle) and not re.search(r"seed\(", oracle):
        hard.append("oracle_grade.py uses randomness without a fixed seed (grading must be deterministic)")
    for name, ref in bundle.reference.items():
        body = [l.strip() for l in ref.splitlines() if len(l.strip()) > 12 and not l.strip().startswith(("*", "//", "#"))]
        leaked = [l for l in body if l in prompt and l not in bundle.workspace.get(name, "")]
        if body and len(leaked) / len(body) > 0.5:
            hard.append(f"task_prompt.md leaks most of the reference solution for {name}")
    # numeric limits in the grader that the prompt never mentions -> judge must look closely
    nums = set(re.findall(r"(?:lo|hi)\s*=\s*(-?\d+\.?\d*(?:e-?\d+)?)", oracle))
    missing = sorted(n for n in nums if n.rstrip("0").rstrip(".") not in prompt and n not in prompt)
    if missing:
        hints.append("numeric limits used in oracle_grade.py that do not appear verbatim in task_prompt.md "
                     f"(may be stated with a different unit prefix — verify each): {missing}")
    return hard, hints


def stage2(llm, bundle, cfg, judge_system, ref_grade=None, trajectories=None):
    """LLM-as-judge fairness audit. Returns {"fair": bool, "issues": [...], "patch_suggestion": str}."""
    hard, hints = static_audit(bundle)
    if bundle.meta.get("fairness") == "hidden_review":      # unspoken-rule tasks are judged by a second standard
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts",
                               "quality_judge_hidden_review.md")) as f:
            judge_system = judge_system + "\n\n" + f.read()
        hints = [h for h in hints if not h.startswith("numeric limits used in oracle_grade.py")]
    user = ["Audit this task bundle.", bundle.render()]
    if ref_grade:
        user.append("Grader output on the reference solution (verified in sandbox):\n" + json.dumps(ref_grade)[:3000])
    if hints:
        user.append("Static-audit hints:\n- " + "\n- ".join(hints))
    if trajectories:
        user.append("ALL solver rollouts FAILED this task. Decide whether that is because the task is unfair, "
                    "underspecified or physically impossible (fair=false), or merely hard (fair=true). "
                    "Failure summaries:\n" + "\n---\n".join(trajectories)[:12000])
    verdict = None
    for _ in range(2):
        raw = llm.text(cfg.JUDGE_MODEL, judge_system, "\n\n".join(user), temperature=0, tag="judge",
                       reasoning=cfg.JUDGE_REASONING)
        verdict = extract_json(raw)
        if isinstance(verdict, dict) and isinstance(verdict.get("fair"), bool):
            break
        verdict = None
    if verdict is None:
        verdict = {"fair": False, "issues": ["judge returned no parseable verdict"], "patch_suggestion": ""}
    issues = [str(i) for i in (verdict.get("issues") or [])]
    if hard:
        verdict["fair"] = False
        issues = [f"[static] {h}" for h in hard] + issues
    if bundle.meta.get("fairness") == "external_benchmark" and not hard:
        # a task lifted unchanged from a published benchmark: the judge's findings are recorded, not enforced.
        # Its fairness is decided per failed attempt, by hand (README: every failure is checked for objective defects).
        verdict["advisory_unfair"], verdict["fair"] = not verdict["fair"], True
    verdict["issues"] = issues
    verdict.setdefault("patch_suggestion", "")
    verdict["feedback"] = "" if verdict["fair"] else (
        "[STAGE 2 FAILED: fairness / quality audit]\nIssues:\n- " + "\n- ".join(issues) +
        f"\nSuggested patch: {verdict['patch_suggestion']}")
    return verdict
