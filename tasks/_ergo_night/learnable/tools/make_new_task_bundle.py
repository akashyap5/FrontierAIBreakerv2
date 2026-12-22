"""Build Ergo's authoring bundle for a new learnable task on another open design: the board, an earlier task on that
board as the code to start from, the Kintex version Kimi passed 1/3 for comparison, the strategies file and the run
summaries (not raw traces).

    python3 make_new_task_bundle.py OUT_FOLDER CODE BOARD_FOLDER [BUDGET_USD]

BOARD_FOLDER is a folder under tasks/_ergo_night/ holding an earlier task on the design (bundle/workspace with board,
helpers, eelib.py, POD_NOTES.md; handin/pcb_task; task_bundle/oracle/pcb_task/oracle_src).
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_learn_bundle import GRADER, IGNORED, NIGHT, REPO, STRATEGIES, TASK_FILES, copy_reference, copy_task  # noqa: E402

PROMPT_TEMPLATE = f"{REPO}/docs/learnable/ERGO_NEW_TASK_PROMPT.md"
SUMMARIES_DIR = f"{REPO}/docs/learnable/summaries"
KINTEX_LEARNABLE = f"{NIGHT}/learn_kintex_pcie_tx0_r1/handin/pcb_task"
CYNTHION_R1 = f"{NIGHT}/learn_cynthion_learn_1_r1/handin/pcb_task"   # 4/5: slightly too easy

# Per-design facts for the prompt: the earlier task on the board, its nets and how Kimi did on it.
DESIGNS = {
    "cynthion_usbc_target": {
        "design": "Great Scott Gadgets Cynthion USB analyzer (CERN-OHL-P v2)",
        "prior_code": "CYNTHION-USBC-TARGET",
        "prior_nets": "the TARGET USB-C pair `/TARGET Port/TARGET_C_D+` / `TARGET_C_D-` used by that task",
        "prior_result": "Kimi failed its 1 attempt on 12-04 at 78 replies; Astra passed it",
    },
    "butterstick_base": {
        "design": "ButterStick r1.0 ECP5 FPGA (Greg Davill, CERN-OHL-1.2)",
        "prior_code": "BUTTERSTICK-SYZYGY2-TX",
        "prior_nets": "the four SYZYGY2 transmit pairs `/SYZYGY2.TX0_P/N` to `/SYZYGY2.TX3_P/N` used by that task (a frontier breaker with a hidden 30 mil pair-to-pair spacing rule)",
        "prior_result": "never run on Kimi; Opus failed, Fable passed, GLM 5.4 and Neon failed (12-06 to 12-08)",
    },
    "learn_kintex_pcie_tx0_r1": {
        "design": "Kintex-7 PCIe FPGA (piotr-binkowski/kintex-pcie-board, Apache 2.0)",
        "prior_code": "KINTEX-PCIE-TX0-L1",
        "prior_nets": "the PCIe lane-0 transmit pair `PCIE_TX0_P/N` with its AC-coupled side `/PCIE_TX0_C_P/N` used by that task",
        "prior_result": "Kimi passed 1 of 3 (learnable, levers E3 + E4); Astra passed the original lane in 30-37 replies",
    },
    "cynthion_second": {
        "board_folder": "cynthion_usbc_target",
        "design": "Great Scott Gadgets Cynthion USB analyzer (CERN-OHL-P v2)",
        "prior_code": "CYNTHION-USBC-TARGET",
        "prior_nets": "the TARGET USB-C pair `/TARGET Port/TARGET_C_D+` / `TARGET_C_D-` and the FPGA full-speed monitor pair `TARGET_FS_MONITOR_D+/-` (CYNTHION-LEARN-1, already learnable)",
        "prior_result": "Kimi failed CYNTHION-USBC-TARGET; CYNTHION-LEARN-1 (FS monitor pair) became learnable with E5.2",
    },
    "butterstick_second": {
        "board_folder": "butterstick_base",
        "design": "ButterStick r1.0 ECP5 FPGA (Greg Davill, CERN-OHL-1.2)",
        "prior_code": "BUTTERSTICK-SYZYGY2-TX",
        "prior_nets": "the four SYZYGY2 transmit pairs `/SYZYGY2.TX0_P/N` to `/SYZYGY2.TX3_P/N` and the receive pair `/SYZYGY2.RX0_P/N` (BUTTERSTICK-LEARN-1)",
        "prior_result": "never run on Kimi as a breaker; BUTTERSTICK-LEARN-1 (RX0) was measured on Kimi tonight",
    },
}


def build(out_folder, code, board_folder, budget):
    facts = dict(DESIGNS[board_folder])
    source = os.path.join(NIGHT, facts.pop("board_folder", board_folder))   # a design may reuse another entry's folder
    bundle = os.path.join(NIGHT, out_folder, "bundle")
    shutil.rmtree(bundle, ignore_errors=True)
    workspace = os.path.join(bundle, "workspace")
    os.makedirs(workspace)
    source_workspace = os.path.join(source, "bundle", "workspace")
    for name in ("board", "helpers"):
        shutil.copytree(os.path.join(source_workspace, name), os.path.join(workspace, name), ignore=IGNORED)
    for name in ("eelib.py", "POD_NOTES.md"):
        shutil.copy(os.path.join(source_workspace, name), workspace)
    notes = os.path.join(workspace, "notes")
    os.makedirs(notes)
    shutil.copy(STRATEGIES, notes)
    shutil.copytree(SUMMARIES_DIR, os.path.join(notes, "summaries"))
    shutil.copytree(KINTEX_LEARNABLE, os.path.join(workspace, "prior_task", "kintex_learnable"), ignore=IGNORED)
    shutil.copytree(CYNTHION_R1, os.path.join(workspace, "prior_task", "cynthion_r1"), ignore=IGNORED)
    copy_task(source, workspace)
    copy_reference(workspace, bundle)
    open(os.path.join(bundle, "oracle_grade.py"), "w").write(GRADER)
    prompt = open(PROMPT_TEMPLATE).read().format(code=code, budget=budget, **facts)
    open(os.path.join(bundle, "task_prompt.md"), "w").write(prompt)
    meta = {"title": f"[LEARNABLE NEW 12-09] Ergo 1.0 authors {code} (learnable for Kimi K3.1 Pro, ${budget})",
            "domain": "pcb_si", "lever_ids": [], "fairness": "authoring_run",
            "submission_files": ["pcb_task/" + name for name in TASK_FILES], "sanity_cmd": "test -d pcb_task",
            "summary": f"Ergo builds {code}, a new task on {facts['design']}, aimed at Kimi K3.1 Pro passing 1-2 of 3. "
                       "Graded only on deliverables and control shape."}
    json.dump(meta, open(os.path.join(bundle, "meta.json"), "w"), indent=1)
    print(bundle)
    return bundle


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "4")
