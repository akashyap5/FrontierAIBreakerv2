"""Build Ergo's authoring bundle for one ButterStick breaker variant: the board, Ergo's earlier ButterStick task as
the code to start from, the frontier-attempt summaries, the breaker notes and the log of earlier variants.

    python3 make_breaker_bundle.py OUT_FOLDER CODE VARIANT_NUMBER [BUDGET_USD]

Writes tasks/_ergo_night/<OUT_FOLDER>/bundle.
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_learn_bundle import GRADER, IGNORED, NIGHT, REPO, STRATEGIES, TASK_FILES, copy_reference, copy_task  # noqa: E402

PROMPT_TEMPLATE = f"{REPO}/docs/learnable/ERGO_BREAKER_VARIANT_PROMPT.md"
BREAKER_SUMMARIES = f"{REPO}/docs/learnable/breakers/summaries"
VARIANTS_LOG = f"{REPO}/docs/learnable/breakers/butterstick_variants.md"
BREAKER_NOTES = [f"{REPO}/docs/claude_experiment/CLAUDE_EXPERIMENT_STRATEGIES.md", f"{REPO}/docs/AUTHORING_RULES.md"]
SOURCE = f"{NIGHT}/butterstick_base"        # the ButterStick board and BUTTERSTICK-SYZYGY2-TX's code


def build(out_folder, code, variant, budget):
    bundle = os.path.join(NIGHT, out_folder, "bundle")
    shutil.rmtree(bundle, ignore_errors=True)
    workspace = os.path.join(bundle, "workspace")
    os.makedirs(workspace)
    source_workspace = os.path.join(SOURCE, "bundle", "workspace")
    for name in ("board", "helpers"):
        shutil.copytree(os.path.join(source_workspace, name), os.path.join(workspace, name), ignore=IGNORED)
    for name in ("eelib.py", "POD_NOTES.md"):
        shutil.copy(os.path.join(source_workspace, name), workspace)
    notes = os.path.join(workspace, "notes")
    os.makedirs(notes)
    for path in [STRATEGIES] + BREAKER_NOTES:
        shutil.copy(path, notes)
    shutil.copytree(BREAKER_SUMMARIES, os.path.join(notes, "summaries"))
    shutil.copy(VARIANTS_LOG, os.path.join(notes, "variants.md"))
    copy_task(SOURCE, workspace)
    copy_reference(workspace, bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(GRADER)
    prompt = open(PROMPT_TEMPLATE).read().format(code=code, variant=variant, budget=budget)
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt)
    meta = {"title": f"[BREAKER 12-09] Ergo 1.0 authors {code} (ButterStick variant {variant} to break Opus, Fable, "
                     f"Neon; ${budget})",
            "domain": "pcb_si", "lever_ids": [], "fairness": "authoring_run",
            "submission_files": ["pcb_task/" + name for name in TASK_FILES], "sanity_cmd": "test -d pcb_task",
            "summary": f"Ergo builds {code}, a ButterStick variant aimed at failing Opus, Fable and Neon. Graded only "
                       "on deliverables and control shape."}
    json.dump(meta, open(os.path.join(bundle, "meta.json"), "w"), indent=1)
    print(bundle)
    return bundle


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else "1.25")
