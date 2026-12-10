# Code rules for this repository

> Moved to the Windows desktop on 2026-12-10: read `TODO_NEXT_AGENT.md` first (setup, standing rules, open decisions).

These apply to every file outside `tasks/` (orchestrator, scripts, docker, dashboard). A reader should be able to
tell what a function does from its name and its top-level steps, without tracing variables or opening callees.

## Naming
1. Names say what a thing is or does. No single letters or clipped words (`r`, `d`, `p`, `ns`, `sel`, `cfg2`,
   `res`, `tmp`, `vals`, `raw`, `part`), except `i`/`j` loop indices and `e` for a caught exception.
   Write `namespace`, `label_selector`, `pod`, `response`, `env_values`.
2. Names carry units when the value has one: `timeout_s`, `cost_usd`, `max_output_tokens`, `width_mm`.
3. Booleans read as questions: `is_resumed`, `has_grade`, `should_wrap_up`.
4. Functions are verbs (`claim_pod`, `load_config`); data are nouns.

## Constants
5. No magic numbers or strings inside logic. Give each a named module-level constant (UPPER_CASE) with a unit and,
   where not obvious, a one-line comment saying why that value. HTTP statuses, retry counts, sleeps, size limits,
   label keys, file names and format strings all count.
6. Values a user may want to change per run belong in config (`configs/*.env` / `orchestrator/config.py`),
   not in constants.

## Functions
7. One job per function. Aim for 30 lines or fewer; longer functions are split into named steps.
8. A function's top level reads as the steps of what it does; details live in helpers below it.
9. Prefer early returns over deep nesting. No "if soup": move option-building into a helper.
10. Every module, class and non-trivial function has a short docstring saying what it is for (not how).

## Structure
11. Each module has one subject. Shared exception types live in `orchestrator/errors.py`.
12. Cross-module names (anything imported elsewhere, config field names, env keys, file formats, JSON keys
    written to disk, CLI flags) are interfaces: rename them only together with every caller, and keep on-disk
    formats (run folders, rollouts, curation.json, bundle layout) readable by the old reader.
13. `docker/eelib.py` is imported by task graders under `tasks/`: its public function names and return shapes
    must not change.

## Refactoring
14. A refactor does not change behaviour. Check each change with a sanity run (compile, `--smoke`, a regrade
    of an existing bundle, the dashboard loading old runs) before committing.
15. Keep comments that explain why; delete comments that restate the code. Resolve `TODO` notes rather than
    moving them.
