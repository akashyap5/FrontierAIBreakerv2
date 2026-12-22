"""Build Ergo's summary job: Kimi's graded attempts on one or more task versions, rendered as markdown, with the
version prompts and the strategies file. Ergo writes one summary per attempt (grader numbers copied unchanged, turn
references) and a lever analysis (correlation, not cause), so later authoring rounds read summaries instead of raw
traces.

    python3 make_summary_bundle.py OUT_FOLDER CODE SPEC [SPEC ...]

Each SPEC is LABEL=RUN_ID:ROLLOUT[,ROLLOUT...]@PROMPT_PATH, e.g.
    R0=20261208-123144-train:kimi_0,kimi_1,kimi_2@tasks/_ergo_night/kintex_pcie_tx0_cont/task_bundle/task_prompt.md
Writes tasks/_ergo_night/<OUT_FOLDER>/bundle.
"""
import glob
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_learn_bundle import NIGHT, REPO, STRATEGIES, render_attempt  # noqa: E402

SUMMARY_FILES = ["summaries/RUN_SUMMARIES.md", "summaries/LEVER_ANALYSIS.md"]
SUMMARY_MAX_CHARS = 40000      # about 10x smaller than the raw renders; forces a real summary
ANALYSIS_MAX_CHARS = 12000

GRADER = '''"""Deliverables check for a summary job: both files exist, every attempt has its own section, and the files are
short enough to be a summary."""
import os
import sys

import eelib

LABELS = {labels!r}
SUMMARY = "summaries/RUN_SUMMARIES.md"
ANALYSIS = "summaries/LEVER_ANALYSIS.md"
MIN_FILE_BYTES = 200


def read(root, name):
    path = os.path.join(root, name)
    return open(path).read() if os.path.isfile(path) else ""


def main(grader):
    root = os.path.abspath(sys.argv[1])
    summary, analysis = read(root, SUMMARY), read(root, ANALYSIS)
    grader.count("missing_files", sum(len(text) < MIN_FILE_BYTES for text in (summary, analysis)), max=0)
    missing = [label for label in LABELS if "## " + label not in summary]
    grader.count("attempts_without_section", len(missing), max=0)
    if missing:
        grader.error("no section for: " + ", ".join(missing))
    grader.count("summary_chars", len(summary), max={summary_max})
    grader.count("analysis_chars", len(analysis), max={analysis_max})


if __name__ == "__main__":
    result_grader = eelib.Grader()
    main(result_grader)
    result_grader.finish()
'''

PROMPT = """# Summarize Kimi K3.1 Pro's attempts on {code} and analyse the levers

Kimi K3.1 Pro ran {code} in more than one version. Later rounds will author new tasks from your summaries instead of
from the raw traces, so the summaries must keep what an author needs and drop the rest.

## Read (each file whole, once)
1. `notes/kimi_learnable_strategies.md`: goal, levers E1-E6 and the lever history, the round log, and each author's
   strategy report (it says what changed between versions).
2. `versions/<label>/task_prompt.md`: the prompt Kimi saw in each version.
3. `kimi_runs/<label>-A<n>.md`: each attempt with reasoning, commands, output and the grader's verdict.

## Write `summaries/RUN_SUMMARIES.md`
One section per attempt, headed exactly `## <label>-A<n>` ({labels}), at most about 4,000 characters each:
- Outcome line: PASS/FAIL, stop reason, replies, cost.
- Grader verdict: copy every failing check's row from the attempt file unchanged (name, value, limit). Do not round
  or restate numbers. For a pass, copy the 3-4 checks with the smallest margin.
- Approach: what Kimi did, in order, with turn numbers ("turns 12-18: read the stack-up, picked B.Cu").
- Where it went wrong (fails) or what made it work (passes): the decisive turns, with turn numbers and the values
  Kimi saw then.
- Wasted turns: how many turns went where (reading the board, failed scripts, DRC loops).

## Write `summaries/LEVER_ANALYSIS.md` (at most one page)
- What changed between versions, by lever id (E1-E6, or a new lever you name with an id and a one-line definition).
- Which failures disappeared and which remained after the change, with the attempts that show it.
- Your hypothesis for why. Say plainly that this is correlation from a handful of attempts, not cause.
- Lessons for building a new learnable task on a different design: Kimi's recurring failure modes, how many turns
  it needs for a one-lane route, and which levers to try first.

## How to work
Few turns: read with `cat`, write each file in one call. Put scratch files under `/sandbox/scratch`. Stop when both
files are written. Budget: ${budget}.
"""


def parse_spec(spec):
    label, rest = spec.split("=", 1)
    run_part, prompt_path = rest.split("@", 1)
    run_id, rollouts = run_part.split(":", 1)
    return label, run_id, rollouts.split(","), prompt_path


def write_version(workspace, label, run_id, rollouts, prompt_path):
    """versions/<label>/task_prompt.md and kimi_runs/<label>-A<n>.md for each graded rollout; returns the labels."""
    version_dir = os.path.join(workspace, "versions", label)
    os.makedirs(version_dir, exist_ok=True)
    shutil.copy(os.path.join(REPO, prompt_path), os.path.join(version_dir, "task_prompt.md"))
    labels = []
    for name in rollouts:
        path = glob.glob(f"{REPO}/runs/{run_id}/tasks/*/rollouts/{name}.json")[0]
        rollout = json.load(open(path))
        if not (rollout.get("grade") or {}).get("checks"):
            sys.exit(f"{path} has no grade (void attempt)")
        labels.append(f"{label}-A{len(glob.glob(os.path.join(workspace, 'kimi_runs', label + '-A*.md'))) + 1}")
        text = render_attempt(labels[-1], rollout).replace(f"# Kimi attempt {labels[-1]}",
                                                           f"# Kimi attempt {labels[-1]} (run {run_id}, {name})", 1)
        open(os.path.join(workspace, "kimi_runs", labels[-1] + ".md"), "w").write(text)
    return labels


def write_reference(bundle, labels):
    """Placeholder summaries that satisfy the deliverables check, for the harness's stage-1 gate only."""
    folder = os.path.join(bundle, "reference_solution", "summaries")
    os.makedirs(folder)
    sections = "".join(f"## {label}\nReference placeholder for the harness gate.\n" + "." * 200 + "\n" for label in labels)
    open(os.path.join(folder, "RUN_SUMMARIES.md"), "w").write(sections)
    open(os.path.join(folder, "LEVER_ANALYSIS.md"), "w").write("Reference placeholder for the harness gate.\n" + "." * 300)


def build(out_folder, code, specs, budget="1.5", prompt_path=None):
    """prompt_path: a prompt file with the same fields, used instead of PROMPT (e.g. the breaker summary)."""
    bundle = os.path.join(NIGHT, out_folder, "bundle")
    shutil.rmtree(bundle, ignore_errors=True)
    workspace = os.path.join(bundle, "workspace")
    os.makedirs(os.path.join(workspace, "kimi_runs"))
    os.makedirs(os.path.join(workspace, "notes"))
    os.makedirs(os.path.join(workspace, "summaries"))
    for name in SUMMARY_FILES:                      # the harness needs a starter for each submission file
        open(os.path.join(workspace, name), "w").write("(to write)\n")
    shutil.copy(STRATEGIES, os.path.join(workspace, "notes"))
    labels = []
    for spec in specs:
        labels += write_version(workspace, *parse_spec(spec))
    write_reference(bundle, labels)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(
        GRADER.format(labels=labels, summary_max=SUMMARY_MAX_CHARS, analysis_max=ANALYSIS_MAX_CHARS))
    open(os.path.join(bundle, "task_prompt.md"), "w").write(
        (open(prompt_path).read() if prompt_path else PROMPT).format(code=code, labels=", ".join(labels), budget=budget))
    who = "frontier" if prompt_path else "Kimi K3.1 Pro"
    meta = {"title": f"[LEARNABLE SUMMARY 12-08] Ergo 1.0 summarizes {code} ({who} attempts, ${budget})",
            "domain": "pcb_si", "lever_ids": [], "fairness": "authoring_run",
            "submission_files": SUMMARY_FILES, "sanity_cmd": "test -d summaries",
            "summary": f"Ergo summarizes Kimi's {len(labels)} graded attempts on {code} and analyses the levers."}
    json.dump(meta, open(os.path.join(bundle, "meta.json"), "w"), indent=1)
    print(bundle, labels)
    return bundle


if __name__ == "__main__":
    arguments = sys.argv[1:]
    prompt_override = None
    if "--prompt" in arguments:                       # --prompt PATH: another summary prompt with the same fields
        index = arguments.index("--prompt")
        prompt_override = arguments[index + 1]
        del arguments[index:index + 2]
    build(arguments[0], arguments[1], arguments[2:], prompt_path=prompt_override)
