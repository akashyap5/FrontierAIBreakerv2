"""Stage 4b: periodic meta-prompt evolution.

The generator prompt has two marked regions. CORE (schema, grader contract, fairness rules) is immutable: an evolved
prompt is rejected unless its CORE block is byte-identical to the parent's. Only the EVOLVABLE block is rewritten,
from aggregated lever telemetry, and its growth per step is bounded."""
import json
import os
import re

from .generator import PROMPTS, active_prompt
from .telemetry import PromptVersion

CORE_BLOCK = re.compile(r"<!-- CORE:BEGIN.*?<!-- CORE:END -->", re.S)
EVOLVABLE_BLOCK = re.compile(r"(<!-- EVOLVABLE:BEGIN[^\n]*-->\n)(.*?)(\n<!-- EVOLVABLE:END -->)", re.S)
REPLY_EVOLVABLE_SECTION = re.compile(r"<<<EVOLVABLE>>>\s*\n(.*?)\n<<<END>>>", re.S)
REPLY_RATIONALE_SECTION = re.compile(r"<<<RATIONALE>>>\s*\n(.*?)\n<<<END>>>", re.S)
RESERVED_MARKERS = re.compile(r"CORE:|EVOLVABLE:|<<<FILE")
EVOLVED_PROMPT_FILE = "generator_prompt_v{version}.md"

MIN_RECENT_TASKS = 20
MIN_SECTION_LIMIT_CHARS = 2500
RECENT_TASKS_CHARS = 14000
EVOLVER_TEMPERATURE = 0.4
RECENT_TASK_FIELDS = ("lever_ids", "title", "status", "band", "pass_rate", "repairs", "stage1_first_try", "stage2_fair",
                      "failure_modes")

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


def split(prompt_text):
    """(CORE block, EVOLVABLE body) of a generator prompt."""
    core, evolvable = CORE_BLOCK.search(prompt_text), EVOLVABLE_BLOCK.search(prompt_text)
    if not core or not evolvable:
        raise ValueError("generator prompt is missing CORE / EVOLVABLE markers")
    return core.group(0), evolvable.group(2)


def due(cfg, telemetry):
    """True once EVOLVE_EVERY_N_TASKS tasks were recorded since the last evolution (0 = never)."""
    every_n_tasks = cfg.EVOLVE_EVERY_N_TASKS
    return every_n_tasks > 0 and telemetry.task_count() - telemetry.last_evolution_at() >= every_n_tasks


def evolve(cfg, llm, telemetry, log=print):
    """Write prompts/generator_prompt_v{k+1}.md. Returns the new version number, or None if rejected."""
    version, prompt_text = active_prompt()
    core, evolvable = split(prompt_text)
    section_limit_chars = max(MIN_SECTION_LIMIT_CHARS, int(len(evolvable) * cfg.EVOLVE_MAX_GROWTH))
    request = _evolution_request(cfg, telemetry, version, core, evolvable, section_limit_chars)
    reply = llm.text(cfg.EVOLVER_MODEL, SYSTEM, request, temperature=EVOLVER_TEMPERATURE, tag="evolver",
                     reasoning=cfg.GENERATOR_REASONING)
    evolvable_match, rationale_match = REPLY_EVOLVABLE_SECTION.search(reply), REPLY_RATIONALE_SECTION.search(reply)
    new_evolvable = evolvable_match.group(1).strip() if evolvable_match else ""
    problems = _candidate_problems(new_evolvable, section_limit_chars)
    if problems:
        log(f"[evolver] rejected candidate v{version + 1}: {'; '.join(problems)}")
        return None
    new_prompt_text = EVOLVABLE_BLOCK.sub(lambda match: match.group(1) + new_evolvable + match.group(3), prompt_text,
                                          count=1)
    if split(new_prompt_text)[0] != core:
        log("[evolver] rejected: CORE block drifted")
        return None
    rationale = rationale_match.group(1).strip() if rationale_match else ""
    return _save_new_version(telemetry, version + 1, new_prompt_text, rationale, log)


def _evolution_request(cfg, telemetry, version, core, evolvable, section_limit_chars):
    lever_table = [{"lever": lever_id, **{metric: (round(value, 2) if isinstance(value, float) else value)
                                          for metric, value in lever_stats.items()}}
                   for lever_id, lever_stats in sorted(telemetry.lever_stats().items())]
    recent_tasks = [{field: task.get(field) for field in RECENT_TASK_FIELDS}
                    for task in telemetry.recent_tasks(max(cfg.EVOLVE_EVERY_N_TASKS, MIN_RECENT_TASKS))]
    return (f"Current prompt version: v{version}\n\n=== CORE (immutable, context only) ===\n{core}\n\n"
            f"=== CURRENT EVOLVABLE SECTION ===\n{evolvable}\n\n=== LEVER TELEMETRY (all time) ===\n"
            f"{json.dumps(lever_table, indent=1)}\n\n=== RECENT TASKS (newest first) ===\n"
            f"{json.dumps(recent_tasks, indent=1)[:RECENT_TASKS_CHARS]}"
            f"\n\nHard limit: the new EVOLVABLE section must be at most {section_limit_chars} characters.")


def _candidate_problems(new_evolvable, section_limit_chars):
    """Structural constraints: only the evolvable body may change, bounded growth, no marker/format drift."""
    problems = []
    if not new_evolvable:
        problems.append("no EVOLVABLE block in reply")
    if len(new_evolvable) > section_limit_chars:
        problems.append(f"section too long ({len(new_evolvable)} > {section_limit_chars} chars)")
    if RESERVED_MARKERS.search(new_evolvable):
        problems.append("section contains reserved markers")
    return problems


def _save_new_version(telemetry, new_version, prompt_text, rationale, log):
    path = os.path.join(PROMPTS, EVOLVED_PROMPT_FILE.format(version=new_version))
    with open(path, "w") as prompt_file:
        prompt_file.write(prompt_text)
    telemetry.save(PromptVersion(version=new_version, path=os.path.relpath(path), tasks_seen=telemetry.task_count(),
                                 rationale=rationale))
    log(f"[evolver] wrote {os.path.relpath(path)}")
    return new_version
