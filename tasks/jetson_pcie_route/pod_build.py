"""Runs in one worker pod (uploaded by build.py): refill + save the starter with KiCad 9, take its integrity snapshot
and its DRC baseline, and write the saved board back in chunks (the pod download skips files over 16 MB).

  python3 pod_build.py            (cwd holds starter_raw.kicad_pcb, locked.kicad_pro, locked.kicad_dru,
                                   board_checks.py, build_inputs.json)
"""
import json
import os
import shutil
import sys

import pcbnew

import board_checks as checks

CHUNK_BYTES = 12_000_000
OUT_DIR = "out"


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    inputs = json.load(open("build_inputs.json"))
    name = inputs["board_name"]
    shutil.copy("starter_raw.kicad_pcb", name + ".kicad_pcb")
    shutil.copy("locked.kicad_pro", name + ".kicad_pro")
    shutil.copy("locked.kicad_dru", name + ".kicad_dru")
    board = pcbnew.LoadBoard(name + ".kicad_pcb")
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard("starter_saved.kicad_pcb", board)
    saved_text = open("starter_saved.kicad_pcb").read()
    write_chunks(saved_text)
    write_snapshot(saved_text, inputs["target_nets"])
    write_drc_baseline()
    print(json.dumps({"saved_bytes": len(saved_text)}), flush=True)


def write_chunks(text):
    for index in range(0, len(text), CHUNK_BYTES):
        with open(os.path.join(OUT_DIR, f"starter.part{index // CHUNK_BYTES:02d}"), "w") as part:
            part.write(text[index:index + CHUNK_BYTES])


def write_snapshot(saved_text, target_nets):
    """The snapshot of the saved starter as the grader loads it (with the locked project next to it)."""
    os.makedirs("snap", exist_ok=True)
    board, _ = checks.load_with_project("starter_saved.kicad_pcb", "locked.kicad_pro", "locked.kicad_dru", "snap")
    json.dump(checks.snapshot(board, saved_text, target_nets), open(os.path.join(OUT_DIR, "starter_snapshot.json"), "w"))


def write_drc_baseline():
    """Error violations of the saved starter after refill, keyed as the grader keys them."""
    os.makedirs("drc", exist_ok=True)
    board, copy = checks.load_with_project("starter_saved.kicad_pcb", "locked.kicad_pro", "locked.kicad_dru", "drc")
    report = checks.refill_and_drc(board, copy)
    errors = [v for v in report["violations"] if v.get("severity") == "error"]
    baseline = {"error_keys": [checks.violation_key(v) for v in errors],
                "error_types": sorted({v["type"] for v in errors}),
                "violation_count": len(report["violations"]), "unconnected_count": len(report["unconnected_items"])}
    json.dump(baseline, open(os.path.join(OUT_DIR, "drc_baseline.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
