"""Build the JETSON-PCIE-1 bundle and its calibration controls.

  .venv/bin/python tasks/jetson_pcie_route/build.py [--repod]

1. From Antmicro's KiCad 8 board (third_party/jetson-orin-baseboard-dl): remove the tracks and vias of the four
   PCIE0_TX0 nets (the starter) and keep them (the gold); black out the impedance in the net-class names and the
   PCIe pair width / gap rules.
2. In one worker pod (pod_build.py): KiCad 9 refills and saves the starter, takes its integrity snapshot and its DRC
   baseline. Cached in build_staging/pulled; --repod forces a new pod run.
3. Controls are the saved starter plus item blocks appended as text (the grader refills, so they need no KiCad save).
4. Write bundle/ and controls/<name>/<board>.kicad_pcb and controls_expected.json.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import source_board as S  # noqa: E402
import controls as K  # noqa: E402

REPO_ROOT = S.REPO_ROOT
BUNDLE_DIR = os.path.join(HERE, "bundle")
CONTROLS_DIR = os.path.join(HERE, "controls")
STAGING_DIR = os.path.join(HERE, "build_staging")
PULLED_DIR = os.path.join(STAGING_DIR, "pulled")
PYTHON = os.path.join(REPO_ROOT, ".venv", "bin", "python")
SBX = os.path.join(REPO_ROOT, "scripts", "sbx.py")
POD_TIMEOUT_S = 600
BOARD_FILE = S.BOARD_NAME + ".kicad_pcb"
ATTRIBUTION = """# Attribution

The board in this workspace is Antmicro's open-hardware Jetson Orin Baseboard (github.com/antmicro/jetson-orin-baseboard,
revision 1.3.4), licensed under the Apache License 2.0 (see LICENSE). Modifications for this exercise: the tracks and
vias of the nets PCIE0_TX0_P/N and /M.2/C_PCIE0_TX0_P/N were removed, net-class names were shortened, some design
rules were removed from the .kicad_dru, and the board was re-saved (zones refilled) with KiCad 9.
"""


def source_files():
    board = S.read(os.path.join(S.SOURCE_DIR, BOARD_FILE))
    project = S.blackout_project(S.read(os.path.join(S.SOURCE_DIR, S.BOARD_NAME + ".kicad_pro")))
    rules = S.blackout_rules(S.read(os.path.join(S.SOURCE_DIR, S.BOARD_NAME + ".kicad_dru")))
    return board, project, rules


def pod_stage(starter_raw, project, rules, force):
    """Refill + save the starter, snapshot, DRC baseline in one pod; cached by input hash."""
    inputs_hash = hashlib.sha1((starter_raw + project + rules + S.read(os.path.join(HERE, "oracle_src", "board_checks.py"))
                                + S.read(os.path.join(HERE, "pod_build.py"))).encode()).hexdigest()
    stamp = os.path.join(PULLED_DIR, "inputs.sha1")
    if not force and os.path.isfile(stamp) and S.read(stamp) == inputs_hash:
        print("pod stage cached")
    else:
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        S.write(os.path.join(STAGING_DIR, "starter_raw.kicad_pcb"), starter_raw)
        S.write(os.path.join(STAGING_DIR, "locked.kicad_pro"), project)
        S.write(os.path.join(STAGING_DIR, "locked.kicad_dru"), rules)
        shutil.copy(os.path.join(HERE, "oracle_src", "board_checks.py"), STAGING_DIR)
        shutil.copy(os.path.join(HERE, "pod_build.py"), STAGING_DIR)
        S.write(os.path.join(STAGING_DIR, "build_inputs.json"),
                json.dumps({"board_name": S.BOARD_NAME, "target_nets": list(S.TARGET_NETS)}))
        subprocess.run([PYTHON, SBX, STAGING_DIR, "mkdir -p out && python3 pod_build.py", "--timeout",
                        str(POD_TIMEOUT_S), "--pull", PULLED_DIR], check=True)
        S.write(stamp, inputs_hash)
    parts = sorted(name for name in os.listdir(PULLED_DIR) if name.startswith("starter.part"))
    saved = "".join(S.read(os.path.join(PULLED_DIR, name)) for name in parts)
    snapshot = S.read(os.path.join(PULLED_DIR, "starter_snapshot.json"))
    baseline = S.read(os.path.join(PULLED_DIR, "drc_baseline.json"))
    return saved, snapshot, baseline


def write_bundle(saved_starter, golden_text, project, rules, snapshot, baseline):
    shutil.rmtree(BUNDLE_DIR, ignore_errors=True)
    workspace, oracle = os.path.join(BUNDLE_DIR, "workspace"), os.path.join(BUNDLE_DIR, "oracle")
    S.write(os.path.join(workspace, BOARD_FILE), saved_starter)
    S.write(os.path.join(workspace, S.BOARD_NAME + ".kicad_pro"), project)
    S.write(os.path.join(workspace, S.BOARD_NAME + ".kicad_dru"), rules)
    shutil.copy(os.path.join(S.SOURCE_DIR, "LICENSE"), os.path.join(workspace, "LICENSE"))
    S.write(os.path.join(workspace, "ATTRIBUTION.md"), ATTRIBUTION)
    S.write(os.path.join(BUNDLE_DIR, "reference_solution", BOARD_FILE), golden_text)
    S.write(os.path.join(oracle, "locked.kicad_pro"), project)
    S.write(os.path.join(oracle, "locked.kicad_dru"), rules)
    S.write(os.path.join(oracle, "starter_snapshot.json"), snapshot)
    S.write(os.path.join(oracle, "drc_baseline.json"), baseline)
    S.write(os.path.join(oracle, "constants.json"), json.dumps(K.grader_constants(), indent=1))
    for source in ("oracle_src/board_checks.py", "zdiff2d.py", "REVIEW_RULES.md"):
        shutil.copy(os.path.join(HERE, source), oracle)
    shutil.copy(os.path.join(HERE, "oracle_src", "oracle_grade.py"), os.path.join(BUNDLE_DIR, "oracle_grade.py"))
    shutil.copy(os.path.join(HERE, "task_prompt.md"), os.path.join(BUNDLE_DIR, "task_prompt.md"))
    meta = {"title": "Route PCIE0_TX0 on the Jetson Orin baseboard (JETSON-PCIE-1)", "domain": "pcb_si",
            "lever_ids": [], "fairness": "hidden_review", "submission_files": [BOARD_FILE],
            "sanity_cmd": f"kicad-cli pcb drc --output /tmp/drc.json {BOARD_FILE}",
            "summary": "Route one PCIe Gen4 TX pair J15 -> AC caps -> M.2 on Antmicro's 8-layer board; hidden SI review."}
    S.write(os.path.join(BUNDLE_DIR, "meta.json"), json.dumps(meta, indent=1))


def main():
    force = "--repod" in sys.argv
    board, project, rules = source_files()
    starter_raw, gold_blocks = S.split_target_items(board)
    saved, snapshot, baseline = pod_stage(starter_raw, project, rules, force)
    gold_blocks = S.renumber_blocks(gold_blocks, S.net_numbers(board), S.net_numbers(saved))
    controls = K.control_boards(saved, gold_blocks)
    write_bundle(saved, controls["golden"][0], project, rules, snapshot, baseline)
    shutil.rmtree(CONTROLS_DIR, ignore_errors=True)
    expectations = {}
    for name, (text, expected) in controls.items():
        S.write(os.path.join(CONTROLS_DIR, name, BOARD_FILE), text)
        expectations[name] = expected
    S.write(os.path.join(HERE, "controls_expected.json"), json.dumps(expectations, indent=1))
    print("bundle and", len(expectations), "controls written")


if __name__ == "__main__":
    main()
