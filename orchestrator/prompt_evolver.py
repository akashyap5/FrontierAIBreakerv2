"""Stage 4b: periodic meta-prompt evolution.

The generator prompt has two marked regions. CORE (schema, grader contract, fairness rules) is immutable:
an evolved prompt is rejected unless its CORE block is byte-identical to the parent's. Only the EVOLVABLE
block is rewritten, from aggregated lever telemetry, and its growth per step is bounded."""
import json, os, re
from .generator import PROMPTS, active_prompt
from .telemetry import PromptVersion

CORE_RE = re.compile(r"<!-- CORE:BEGIN.*?<!-- CORE:END -->", re.S)
EVO_RE = re.compile(r"(<!-- EVOLVABLE:BEGIN[^\n]*-->\n)(.*?)(\n<!-- EVOLVABLE:END -->)", re.S)

SYSTEM = """You are the Meta-Prompt Optimizer of an automated EE task factory. A Task Generator LLM is driven
by a system prompt with an immutable CORE section (shown for context only) and an EVOLVABLE guidance
section that you rewrite. You are given telemetry on how recent generated tasks fared:
- stage 1 = the task compiled, the unmodified starter failed and the reference passed (after <= N repairs)
- stage 2 = an independent judge found the task fair and fully specified
- band    = frontier solver pass-rate class: golden (learnable, the goal), too_easy, easy, frontier_hard,
            unfair_hard / rejected (wasted generation)

Rewrite the EVOLVABLE section so that future tasks more often pass stages 1-2 on the first try AND land in
the golden band. Do this by: adding short, concrete anti-ambiguity / anti-bug guardrails for failure causes
that actually recur in the telemetry; promoting lever combinations and task shapes with high golden yield;
discouraging saturated (too_easy) or wasteful patterns; adjusting the difficulty guidance. Keep every rule
that is still useful, delete rules that the data no longer supports, never contradict the CORE section,
and stay concise (bullets). Do not invent telemetry.

Reply with exactly:
<<<EVOLVABLE>>>
...new section body (markdown, starts with a '## Current generation guidance (vK)' heading)...
<<<END>>>
<<<RATIONALE>>>
...2-5 sentences on what changed and which data motivated it...
<<<END>>>"""


def split(text):
    core, evo = CORE_RE.search(text), EVO_RE.search(text)
    if not core or not evo:
        raise ValueError("generator prompt is missing CORE / EVOLVABLE markers")
    return core.group(0), evo.group(2)


def due(cfg, tel):
    n = cfg.EVOLVE_EVERY_N_TASKS
    return n > 0 and tel.task_count() - tel.last_evolution_at() >= n


def evolve(cfg, llm, tel, log=print):
    """Write prompts/generator_prompt_v{k+1}.md. Returns the new version number, or None if rejected."""
    version, text = active_prompt()
    core, evo = split(text)
    stats, recent = tel.lever_stats(), tel.recent_tasks(max(cfg.EVOLVE_EVERY_N_TASKS, 20))
    table = [{"lever": k, **{m: (round(v, 2) if isinstance(v, float) else v) for m, v in s.items()}}
             for k, s in sorted(stats.items())]
    slim = [{k: t.get(k) for k in ("lever_ids", "title", "status", "band", "pass_rate", "repairs",
                                   "stage1_first_try", "stage2_fair", "failure_modes")} for t in recent]
    user = (f"Current prompt version: v{version}\n\n=== CORE (immutable, context only) ===\n{core}\n\n"
            f"=== CURRENT EVOLVABLE SECTION ===\n{evo}\n\n=== LEVER TELEMETRY (all time) ===\n"
            f"{json.dumps(table, indent=1)}\n\n=== RECENT TASKS (newest first) ===\n{json.dumps(slim, indent=1)[:14000]}")
    limit = max(2500, int(len(evo) * cfg.EVOLVE_MAX_GROWTH))
    user += f"\n\nHard limit: the new EVOLVABLE section must be at most {limit} characters."
    raw = llm.text(cfg.EVOLVER_MODEL, SYSTEM, user, temperature=0.4, tag="evolver",
                   reasoning=cfg.GENERATOR_REASONING)
    m = re.search(r"<<<EVOLVABLE>>>\s*\n(.*?)\n<<<END>>>", raw, re.S)
    r = re.search(r"<<<RATIONALE>>>\s*\n(.*?)\n<<<END>>>", raw, re.S)
    new_evo = (m.group(1).strip() if m else "")
    # structural diff constraints: only the evolvable body may change, bounded growth, no marker/format drift
    problems = []
    if not new_evo:
        problems.append("no EVOLVABLE block in reply")
    if len(new_evo) > limit:
        problems.append(f"section too long ({len(new_evo)} > {limit} chars)")
    if re.search(r"CORE:|EVOLVABLE:|<<<FILE", new_evo):
        problems.append("section contains reserved markers")
    if problems:
        log(f"[evolver] rejected candidate v{version + 1}: {'; '.join(problems)}")
        return None
    new_text = EVO_RE.sub(lambda g: g.group(1) + new_evo + g.group(3), text, count=1)
    if split(new_text)[0] != core:
        log("[evolver] rejected: CORE block drifted")
        return None
    path = os.path.join(PROMPTS, f"generator_prompt_v{version + 1}.md")
    with open(path, "w") as f:
        f.write(new_text)
    tel.save(PromptVersion(version=version + 1, path=os.path.relpath(path), tasks_seen=tel.task_count(),
                           rationale=(r.group(1).strip() if r else "")))
    log(f"[evolver] wrote {os.path.relpath(path)}")
    return version + 1
