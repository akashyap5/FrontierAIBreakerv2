"""Build MODEL_HISTORY.md: pass/fail of the frontier models on the routing frontier-breaker tasks, for task authors.

Reads every run (its folder under runs/, or the run store once the folder has moved to R2) and keeps only the frontier breakers:
outside runs (Fable, Opus, Astra, Neon through their subscription CLIs) on high-speed routing tasks. Analog
tasks, harness-model runs, authoring jobs and the non-breaker boards (motor driver, PCBWorld, ...) are left out.
It writes one markdown file with
  1. totals per base model and per model as run (pass / fail / void),
  2. which checks each model failed most,
  3. the task versions that separate models (one passed where another failed),
  4. one row per task version with each model's results,
  5. the levers each task used (from breaker_loop/routing_levers.json) and the frontier results on them.
It also writes JETSON_BREAK_LEVERS.md: the same lever table limited to the tasks from the first Jetson break on.
A task version is one exact task_prompt.md; edits to a prompt make a new version.

Usage: python scripts/model_history.py [RUNS_DIR] [OUTPUT_MD]
"""
import collections
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator import run_records  # noqa: E402  (needs the repo root on the path)

DEFAULT_RUNS_DIR = "runs"
DEFAULT_OUTPUT_PATH = "breaker_loop/MODEL_HISTORY.md"
LEVER_CATALOG_PATH = "breaker_loop/routing_levers.json"
OVERRIDES_PATH = "breaker_loop/result_overrides.json"   # operator verdicts by run id
SKIP = "skip"
IGNORED_CHECKS_KEY = "ignored_failed_checks"   # override field: check-name prefixes ruled unfair on that run
READABLE_MODEL_NAMES = {"claude-fable-5-2": "Fable 5.2", "claude-opus-5-5": "Opus 5.5", "gemini-4-neon": "Neon 4",
                        "gpt-6-2-astra": "Astra 6.2", "gpt-6-3-astra": "Astra 6.3"}
DIFFICULTY_KIND = "difficulty"
BREAK_LEVERS_PATH = "breaker_loop/JETSON_BREAK_LEVERS.md"
BREAK_SCOPE_KEY = "since_jetson_break"
VERSION_ID_LENGTH = 8           # hex characters of the prompt hash shown per task version
# The run launcher appends its own section (paths, reply and dollar budget) that differs per solver; the task
# version is the prompt above it.
LAUNCHER_SECTION = re.compile(r"^## (?:Where the files are|How to work|Environment|Budget)", re.M)
TOP_FAILED_CHECKS = 6           # failed-check categories listed per model
MIN_RUNS_FOR_RATE = 1

PASS, FAIL, VOID, CONTESTED = "pass", "fail", "void", "contested"
FAIL_LABELS = {"fail", "candidate_failed", "no_candidate"}
RESULT_MARK = {PASS: "P", FAIL: "F", VOID: "v", CONTESTED: "c"}
CONTESTED_BREAK_CREDIT = 0.5    # user 12-18: a contested fail counts half a lever break, a clear fail a whole one
# Task codes such as THOR-PCIE-1 or CM4-STK-H-1 in run titles; BREAKER is the loop tag, not a code.
TASK_CODE = re.compile(r"\b([A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+)\b")
NOT_TASK_CODES = {"BREAKER"}
# Effort suffixes on run model names (claude-fable-5-2-high); stripped, with the provider prefix, for the roll-up.
EFFORT_SUFFIX = re.compile(r"-(?:low|medium|high|xhigh|max)$")
FRONTIER_RUN_MARK = "-outside-"      # run ids of frontier models run through their own CLIs
BREAKER_HEADING_STARTS = ("route ", "break out ")
NOT_BREAKER_WORDS = ("motor driver", "pcbworld", "two-layer", "finished board")   # routing tasks, but not breakers


def main(arguments):
    """Collect every run, then write the history file."""
    runs_dir = arguments[0] if arguments else DEFAULT_RUNS_DIR
    output_path = arguments[1] if len(arguments) > 1 else DEFAULT_OUTPUT_PATH
    results = apply_overrides([record for record in collect_results(runs_dir) if is_routing_breaker(record)])
    versions = describe_versions(results)
    sections = [header(results), base_model_totals(results), model_totals(results), failed_checks(results),
                separating_versions(results, versions), version_table(results, versions),
                lever_section(results, versions, json.load(open(LEVER_CATALOG_PATH)))]
    with open(output_path, "w") as output_file:
        output_file.write("\n\n".join(sections) + "\n")
    print(f"wrote {output_path}: {len(results)} runs, {len(versions)} task versions")
    write_break_levers(results, versions, json.load(open(LEVER_CATALOG_PATH)))


def write_break_levers(results, versions, catalog):
    """Write the lever table for the tasks from the first Jetson break on, with where each lever started."""
    scope = catalog[BREAK_SCOPE_KEY]
    task_levers = {code: ids for code, ids in catalog["tasks"].items() if code in scope["tasks"]}
    lever_ids = [lever_id for lever_id in catalog["levers"] if any(lever_id in ids for ids in task_levers.values())]
    levers = {lever_id: dict(catalog["levers"][lever_id], introduced_in=scope["introduced_in"].get(lever_id, "?"))
              for lever_id in lever_ids}
    break_results = [record for record in results if versions[record["version"]]["code"] in scope["tasks"]]
    sections = ["# Levers since the first Jetson break\n\n"
                "Generated by `scripts/model_history.py` from `routing_levers.json`; do not edit by hand.\n"
                f"{scope['_doc']}\nTasks: {', '.join(scope['tasks'])}.",
                "## Models on these tasks\n\n" + model_task_breakdown(break_results, versions, scope["tasks"]),
                "## Which lever broke which model\n\n" + lever_breaks(break_results, versions, levers, task_levers,
                                                                   catalog["unfinished_check_prefixes"],
                                                                   scope.get("run_weight_cap_per_model", {})),
                "## Levers\n\n" + lever_table(results, versions, levers, task_levers)]
    with open(BREAK_LEVERS_PATH, "w") as output_file:
        output_file.write("\n\n".join(sections) + "\n")
    print(f"wrote {BREAK_LEVERS_PATH}: {len(levers)} levers")


# --- Collecting --------------------------------------------------------------------------------------

def collect_results(runs_dir):
    """One record per rollout: model, result, task version, title, run id, failed check categories.
    Runs whose folder has moved to R2 are read from the run store; records keep the on-disk path order."""
    keyed_records = []
    for run_id in run_records.list_run_ids(runs_dir):
        for task in run_records.read_run_tasks(runs_dir, run_id):
            for file_name, rollout in task["rollouts"]:
                record = read_record(task, rollout)
                if record:
                    keyed_records.append((rollout_sort_key(run_id, task["task_id"], file_name), record))
    return [record for _, record in sorted(keyed_records, key=lambda keyed: keyed[0])]


def rollout_sort_key(run_id, task_id, file_name):
    """The rollout's path under the runs folder, the order the history has always listed runs in."""
    return "/".join((run_id, "tasks", task_id, "rollouts", file_name))


def read_record(task, rollout):
    """The record for one rollout, or None when the rollout or its task prompt cannot be read."""
    prompt_text = task["prompt_text"]
    if rollout is None or prompt_text is None:
        return None
    return {"model": rollout.get("model") or "unknown", "result": classify(rollout),
            "version": task_version(prompt_text),
            "heading": prompt_heading(prompt_text), "title": bundle_title(task["meta"]),
            "run": task["task_id"].rsplit("-t", 1)[0], "failed": failed_check_categories(rollout),
            "failed_checks": failed_check_names(rollout)}


def apply_overrides(results):
    """Results with the operator's verdicts from result_overrides.json applied; skipped runs removed."""
    overrides = json.load(open(OVERRIDES_PATH))
    for record in results:
        override = overrides.get(record["run"])
        if isinstance(override, dict):
            record["result"] = override["result"]
            drop_ignored_checks(record, tuple(override.get(IGNORED_CHECKS_KEY, ())))
    return [record for record in results if record["result"] != SKIP]


def drop_ignored_checks(record, ignored_prefixes):
    """Remove failed checks the operator ruled unfair on this run, so no lever is credited with them."""
    if ignored_prefixes:
        record["failed_checks"] = [name for name in record["failed_checks"] if not name.startswith(ignored_prefixes)]
        record["failed"] = {name.split("_")[0] for name in record["failed_checks"]}


def is_routing_breaker(record):
    """True for a frontier-model run on a high-speed routing breaker task."""
    heading = record["heading"].lower().split(": ", 1)[-1]   # "CM4-STK-H-1: route ..." counts too
    return (FRONTIER_RUN_MARK in record["run"] and heading.startswith(BREAKER_HEADING_STARTS)
            and not any(word in heading for word in NOT_BREAKER_WORDS))


def classify(rollout):
    """pass, fail or void (infrastructure error, stopped before a grade, or never labelled)."""
    label = rollout.get("label")
    if label == PASS or rollout.get("passed") is True:
        return PASS
    return FAIL if label in FAIL_LABELS else VOID


def task_version(prompt_text):
    """Short hash of the task text above the launcher's section, whitespace-normalised."""
    task_text = LAUNCHER_SECTION.split(prompt_text, maxsplit=1)[0]
    return hashlib.md5(" ".join(task_text.split()).encode()).hexdigest()[:VERSION_ID_LENGTH]


def prompt_heading(prompt_text):
    """The prompt's first non-empty line without markdown heading marks."""
    for line in prompt_text.splitlines():
        if line.strip():
            return line.strip().lstrip("#").strip()
    return "(empty prompt)"


def bundle_title(meta):
    """The run title stored in the bundle's meta.json, or an empty string."""
    return (meta or {}).get("title") or ""


def failed_check_categories(rollout):
    """The distinct categories (first word of the check name) of the checks this rollout failed."""
    return {name.split("_")[0] for name in failed_check_names(rollout)}


def failed_check_names(rollout):
    """Full names of the checks this rollout failed (empty when the grade holds no check list)."""
    grade = rollout.get("grade") or {}
    attempt = grade.get("attempt") if isinstance(grade.get("attempt"), dict) else grade
    checks = attempt.get("checks") if isinstance(attempt, dict) else None
    if not isinstance(checks, list):
        return []
    return [str(check.get("name", "")) for check in checks if isinstance(check, dict) and check.get("passed") is False]


# --- Describing task versions ------------------------------------------------------------------------

def describe_versions(results):
    """Per task version: display name (task code if any run title names one, else the heading)."""
    versions = {}
    for record in results:
        entry = versions.setdefault(record["version"], {"codes": collections.Counter(), "heading": record["heading"]})
        entry["codes"].update(code for code in TASK_CODE.findall(record["title"]) if code not in NOT_TASK_CODES)
    for entry in versions.values():
        code = entry["codes"].most_common(1)[0][0] if entry["codes"] else ""
        entry["code"] = code
        entry["name"] = f"{code}: {entry['heading']}" if code else entry["heading"]
    return versions



# --- Sections ----------------------------------------------------------------------------------------

def header(results):
    """Title and how to read the file."""
    return ("# Model history: frontier models on the routing frontier breakers\n\n"
            "Generated by `scripts/model_history.py` from the dashboard's run folders; do not edit by hand.\n"
            f"{len(results)} runs: Fable, Opus, Astra and Neon through their own CLIs, high-speed routing tasks only. P = pass, F = fail, c = contested (operator verdict in `result_overrides.json`), v = void (infrastructure error or stopped before a grade; "
            "not a model result). Hand-graded runs carry their hand grade. A task version is one exact prompt; "
            "the version id is the start of its hash. Why runs failed is in `LEARNED_LEVERS.md`.")


def base_model_totals(results):
    """Roll-up per base model: every effort level and harness of one model counted together."""
    rows = ["## 1. Totals per base model (all efforts and harnesses together)", "",
            "| base model | runs | pass | fail | void | pass rate (of graded) | runs as |", "|---|---|---|---|---|---|---|"]
    by_base = collections.defaultdict(collections.Counter)
    variants = collections.defaultdict(set)
    for record in results:
        by_base[base_model(record["model"])][record["result"]] += 1
        variants[base_model(record["model"])].add(record["model"])
    for base, counts in sorted(by_base.items(), key=lambda item: -sum(item[1].values())):
        rows.append(f"| {base} | {sum(counts.values())} | {counts[PASS]} | {counts[FAIL]} | {counts[VOID]} | "
                    f"{pass_rate(counts)} | {', '.join(sorted(variants[base]))} |")
    return "\n".join(rows)


def base_model(model):
    """The model without provider prefix or effort suffix, dots as dashes: gpt-6-2-astra, claude-fable-5-2.
    Only subscription-CLI names (no provider prefix) carry an effort suffix; qwen4-max keeps its "max"."""
    name = model.split("/")[-1] if "/" in model else EFFORT_SUFFIX.sub("", model)
    return name.replace(".", "-")


def model_totals(results):
    """Table of pass / fail / void counts and pass rate per model as run (effort and harness)."""
    rows = ["## 1b. Totals per model as run (effort level and harness)", "", "| model | runs | pass | fail | contested | void | pass rate (of graded) |",
            "|---|---|---|---|---|---|---|"]
    for model, counts in sorted(count_by(results, "model").items(), key=lambda item: -sum(item[1].values())):
        rows.append(f"| {model} | {sum(counts.values())} | {counts[PASS]} | {counts[FAIL]} | {counts[CONTESTED]} | "
                    f"{counts[VOID]} | {pass_rate(counts)} |")
    return "\n".join(rows)



def failed_checks(results):
    """Per model, the check categories it failed most often, counted once per failed run."""
    rows = ["## 2. What each model fails (check category: failed runs)", ""]
    by_model = collections.defaultdict(collections.Counter)
    for record in results:
        if record["result"] == FAIL:
            by_model[record["model"]].update(record["failed"])
    for model in sorted(by_model):
        top = ", ".join(f"{category} {count}" for category, count in by_model[model].most_common(TOP_FAILED_CHECKS))
        rows.append(f"- **{model}**: {top or 'no check details recorded'}")
    return "\n".join(rows)


def separating_versions(results, versions):
    """Task versions where at least one model passed and another model failed."""
    rows = ["## 3. Tasks that separate models (someone passed, someone else failed)", "",
            "Best starting points for a breaker aimed at one model: the failing model's weak spot is already shown.",
            "", "| task version | passed | failed |", "|---|---|---|"]
    for version, by_model in sorted(results_by_version(results).items()):
        passed = sorted(model for model, marks in by_model.items() if PASS in marks)
        failed = sorted(model for model, marks in by_model.items() if FAIL in marks and PASS not in marks)
        if passed and failed:
            rows.append(f"| {versions[version]['name'][:90]} ({version}) | {', '.join(passed)} | {', '.join(failed)} |")
    return "\n".join(rows)


def version_table(results, versions):
    """One row per task version: every model's results in run order."""
    rows = ["## 4. Every task version", "", "| task version | results (model: marks in run order) |",
            "|---|---|"]
    for version, by_model in sorted(results_by_version(results).items(), key=lambda item: versions[item[0]]["name"]):
        cells = "; ".join(f"{model}: {''.join(RESULT_MARK[mark] for mark in marks)}"
                          for model, marks in sorted(by_model.items()))
        rows.append(f"| {versions[version]['name'][:90]} ({version}) | {cells} |")
    return "\n".join(rows)


def lever_section(results, versions, catalog):
    """Lever counts, then per lever: the tasks that used it and the frontier results on those tasks."""
    return "## 5. Levers of the routing breakers\n\n" + lever_table(results, versions, catalog["levers"], catalog["tasks"])


def model_task_breakdown(results, versions, task_codes):
    """Totals per model as run, then a task x base-model grid of result marks in run order."""
    totals = model_totals(results).split("\n", 2)[2]   # the table without its section heading
    by_task = collections.defaultdict(lambda: collections.defaultdict(list))
    for record in sorted(results, key=lambda record: record["run"]):
        by_task[versions[record["version"]]["code"]][base_model(record["model"])].append(RESULT_MARK[record["result"]])
    models = sorted({base_model(record["model"]) for record in results})
    grid = ["| task | " + " | ".join(models) + " |", "|---" * (len(models) + 1) + "|"]
    for code in task_codes:
        grid.append(f"| {code} | " + " | ".join("".join(by_task[code][model]) or "-" for model in models) + " |")
    return (totals + "\n\nPer task (P pass, F fail, c contested, v void, in run order; all efforts of a model together):\n\n"
            + "\n".join(grid))


def lever_breaks(results, versions, levers, task_levers, unfinished_prefixes, weight_caps):
    """Per lever: runs broken / runs that faced it, all models together, then per model as run (with effort).
    On a task in weight_caps each model counts at most that many runs; its runs share that weight equally."""
    broke, faced, clean = (collections.defaultdict(collections.Counter) for _ in range(3))
    unfinished, graded = collections.Counter(), collections.Counter()
    graded_records = [record for record in results if record["result"] in (PASS, FAIL, CONTESTED)]
    weights = run_weights(graded_records, versions, weight_caps)
    for record in graded_records:
        weight = weights[id(record)]
        model, used = display_model(record["model"]), task_levers.get(versions[record["version"]]["code"], [])
        hit = [lever_id for lever_id in used if any(check_enforces(levers[lever_id], name) for name in record["failed_checks"])]
        is_unfinished = any(name.startswith(tuple(unfinished_prefixes)) for name in record["failed_checks"])
        credit = break_credit(record)
        for lever_id in used:
            faced[lever_id][model] += weight
            broke[lever_id][model] += weight * credit * (lever_id in hit)
            clean[lever_id][model] += weight * credit * (hit == [lever_id] and not is_unfinished)
        graded[model] += weight
        unfinished[model] += weight * is_unfinished
    capped = ", ".join(f"{code} (at most {cap} runs per model; extra runs share that weight)"
                       for code, cap in weight_caps.items())
    rows = [f"Weighted: {capped}. " if capped else "",
            "Broken / used: runs that failed a check of the lever / graded runs on tasks that used it. Clean = the "
            "only lever failed, on a finished route (the strongest evidence; most fails hit several levers at once). "
            f"A contested run counts {count(CONTESTED_BREAK_CREDIT)} of a break; Thor's impedance fails on In4 are "
            "contestable, its broadside fails are not. "
            "Check-to-lever mapping: `routing_levers.json` (`checks`).", "",
            "| lever | all models (broken / used) | by model (broken / used) |", "|---|---|---|"]
    ranked = sorted((lever_id for lever_id in levers if "checks" in levers[lever_id] and faced[lever_id]),
                    key=lambda lever_id: -sum(broke[lever_id].values()))
    for lever_id in ranked:
        total_broke, total_faced, total_clean = (sum(counter[lever_id].values()) for counter in (broke, faced, clean))
        per_model = "; ".join(f"{model} {count(broke[lever_id][model])}/{count(faced[lever_id][model])}"
                              + (f" ({count(clean[lever_id][model])} clean)" if clean[lever_id][model] else "")
                              for model in sorted(faced[lever_id]))
        aggregate = (f"**{count(total_broke)}/{count(total_faced)}**"
                     + (f" ({count(total_clean)} clean)" if total_clean else ""))
        rows.append(f"| {levers[lever_id]['name']} | {aggregate} | {per_model} |")
    per_model = "; ".join(f"{model} {count(unfinished[model])}/{count(graded[model])}" for model in sorted(graded))
    rows.append(f"| Did not finish the route (no lever) | **{count(sum(unfinished.values()))}/"
                f"{count(sum(graded.values()))}** | {per_model} |")
    rows += ["", "Levers with no check of their own (they shape the route but a fail cannot be pinned on them): times used.",
             "", "| lever | all models (used) | by model (used) |", "|---|---|---|"]
    for lever_id in (lever_id for lever_id in levers if "checks" not in levers[lever_id] and faced[lever_id]):
        per_model = "; ".join(f"{model} {count(faced[lever_id][model])}" for model in sorted(faced[lever_id]))
        rows.append(f"| {levers[lever_id]['name']} | **{count(sum(faced[lever_id].values()))}** | {per_model} |")
    return "\n".join(rows)


def break_credit(record):
    """Share of a break a run earns for the levers it failed: a clear fail counts whole, a contested one part."""
    return CONTESTED_BREAK_CREDIT if record["result"] == CONTESTED else 1.0


def run_weights(records, versions, weight_caps):
    """Weight per record (by id): 1, or cap / runs for a model with more than cap runs on a capped task."""
    runs_per_key = collections.Counter((versions[record["version"]]["code"], record["model"]) for record in records)
    weights = {}
    for record in records:
        key = (versions[record["version"]]["code"], record["model"])
        cap = weight_caps.get(key[0])
        weights[id(record)] = min(1.0, cap / runs_per_key[key]) if cap else 1.0
    return weights


def count(value):
    """A weighted count for display: whole numbers plain, otherwise one decimal."""
    return f"{value:.0f}" if abs(value - round(value)) < 1e-9 else f"{value:.1f}"


def display_model(model):
    """Readable model name with effort: claude-fable-5-2-xhigh -> Fable 5.2 xhigh."""
    base = base_model(model)
    effort_suffix = model.split("/")[-1][len(base):]   # "-xhigh"; base keeps the name's length (dots became dashes)
    return f"{READABLE_MODEL_NAMES.get(base, base)}{effort_suffix.replace('-', ' ')}"


def check_enforces(lever, check_name):
    """True when the named grader check belongs to the lever (prefix or fragment match from its catalog entry)."""
    rule = lever.get("checks", {})
    return (check_name.startswith(tuple(rule.get("prefixes", ())))
            or any(fragment in check_name for fragment in rule.get("contains", ())))


def lever_table(results, versions, levers, task_levers):
    """Count line and one row per lever (difficulty first): kind, tasks, frontier results, where it started if known."""
    difficulty_ids = [lever_id for lever_id, lever in levers.items() if lever["kind"] == DIFFICULTY_KIND]
    rows = [f"{len(levers)} distinct levers: {len(difficulty_ids)} difficulty levers and "
            f"{len(levers) - len(difficulty_ids)} grading levers (fairness and anti-gaming, not difficulty). "
            "Results are every frontier run on a task that used the lever (pass / fail by base model); a fail on "
            "such a task is not proof that the lever caused it, see `LEARNED_LEVERS.md` for the failing checks.", "",
            "| lever | kind | first used in | what it does | tasks | frontier results on those tasks |",
            "|---|---|---|---|---|---|"]
    for lever_id in difficulty_ids + [lever_id for lever_id in levers if lever_id not in difficulty_ids]:
        lever = levers[lever_id]
        tasks = sorted(code for code, ids in task_levers.items() if lever_id in ids)
        rows.append(f"| {lever['name']} (`{lever_id}`) | {lever['kind']} | {lever.get('introduced_in', '-')} | "
                    f"{lever['what']} | {', '.join(tasks)} | {results_on_tasks(results, versions, tasks)} |")
    return "\n".join(rows)


def results_on_tasks(results, versions, task_codes):
    """'model P/F' for every base model with a graded run on any of the given task codes."""
    counters = collections.defaultdict(collections.Counter)
    for record in results:
        if versions[record["version"]]["code"] in task_codes and record["result"] in (PASS, FAIL):
            counters[base_model(record["model"])][record["result"]] += 1
    return "; ".join(f"{model} {counts[PASS]}/{counts[FAIL]}" for model, counts in sorted(counters.items())) or "no runs"


# --- Helpers -----------------------------------------------------------------------------------------

def count_by(results, key):
    """Result counters keyed by one record field."""
    counters = collections.defaultdict(collections.Counter)
    for record in results:
        counters[record[key]][record["result"]] += 1
    return counters


def results_by_version(results):
    """task version -> model -> list of results in run order."""
    grouped = collections.defaultdict(lambda: collections.defaultdict(list))
    for record in sorted(results, key=lambda record: record["run"]):
        grouped[record["version"]][record["model"]].append(record["result"])
    return grouped


def pass_rate(counts):
    """Passes over graded runs as a percentage, or a dash when nothing was graded."""
    graded_runs = counts[PASS] + counts[FAIL]
    return f"{100 * counts[PASS] / graded_runs:.0f}%" if graded_runs >= MIN_RUNS_FOR_RATE else "-"


if __name__ == "__main__":
    main(sys.argv[1:])
