"""Runs on a worker pod inside an uploaded bundle (cwd = bundle root): refill and save the blacked-out starter with
KiCad 9 next to its locked project, build the starter DRC baseline and integrity digest with the task's own grader,
and write the refilled starter back in chunks (the pod download skips files over 16 MB).

    python3 pod_build.py <stem>
"""
import os
import subprocess
import sys

import pcbnew

CHUNK_BYTES = 12_000_000
OUT_DIR = "/sandbox/build_out"


def main(stem):
    starter_dir = os.path.join("oracle", "pcb_task", "out", "starter")
    board_path = os.path.join(starter_dir, stem + ".kicad_pcb")
    board = pcbnew.LoadBoard(board_path)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(board_path, board)
    grader = os.path.join("oracle", "pcb_task", "oracle_src", "oracle_grade.py")
    result = subprocess.run([sys.executable, grader, "--build-baselines", os.path.join(OUT_DIR, "oracle")],
                            capture_output=True, text=True)
    print("baselines exit", result.returncode, result.stderr[-2000:], flush=True)
    os.makedirs(os.path.join(OUT_DIR, "starter"), exist_ok=True)
    text = open(board_path, encoding="utf-8").read()
    for index in range(0, len(text), CHUNK_BYTES):
        with open(os.path.join(OUT_DIR, "starter", "part%02d" % (index // CHUNK_BYTES)), "w", encoding="utf-8") as part:
            part.write(text[index:index + CHUNK_BYTES])
    print("starter bytes", len(text), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
    sys.stdout.flush()
    os._exit(0)
