# You are working inside the worker container

The guides in `docs/` were written for an author working on a Mac that sends jobs to worker pods. You are already
inside such a worker (KiCad 9 `pcbnew` + `kicad-cli`, ngspice, Python 3 with numpy and scipy, openEMS + CSXCAD;
2 CPUs, 2 GB memory, no network). Translate the guides' commands as follows.

| Guide says | Do this here |
|---|---|
| `.venv/bin/python scripts/sbx.py DIR "cmd"` | run `cmd` directly in this container (e.g. `cd DIR && python3 script.py`) |
| `scripts/grade_controls.py BUNDLE CONTROLS --only NAME` | `cd pcb_task/bundle && PYTHONPATH=/sandbox/workspace python3 oracle_grade.py ../controls/NAME` (prints the grading JSON as its last line; eelib.py is in /sandbox/workspace) |
| `build.py`'s `refill_in_pod()` (uses sbx) | replace it with an in-process refill (below); `build.py` must then run here with `python3 build.py` |
| `tasks/pkg_substrate_route_v3/` (template) | `template/` in this workspace (geometry.py, board_gen.py, build.py, oracle_src/, zdiff2d.py, dev_3d/, probes/) |
| `tasks/<your_task>/` | `pcb_task/` in this workspace: create it and put everything there |
| `/tmp/<your_task>/` | `/sandbox/scratch/` (NOT /tmp: see disk limits below) |

In-process refill (replaces `refill_in_pod`; KiCad reads rules from `<board name>.kicad_pro/.kicad_dru` next to it):

```python
import os, shutil, pcbnew
def refill_here(boards, staging):            # boards: {name: KiCad text}; returns {name: KiCad-saved text}
    os.makedirs(staging, exist_ok=True); saved = {}
    for name, text in boards.items():
        path = os.path.join(staging, name + ".kicad_pcb")
        open(path, "w").write(text)
        open(os.path.join(staging, name + ".kicad_pro"), "w").write(PROJECT_TEXT)    # your project JSON
        open(os.path.join(staging, name + ".kicad_dru"), "w").write(RULES_TEXT)      # your DRC rules
        board = pcbnew.LoadBoard(path)
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
        pcbnew.SaveBoard(path, board)
        saved[name] = open(path).read()
    return saved
```

Limits: every shell command you run is killed after 300 s. For longer jobs (grading all controls, an openEMS run) start
them in the background (`nohup python3 job.py > job.log 2>&1 &`) and check the log in later turns. pcbnew prints
harmless "Debug: Adding duplicate image handler" lines.

**Disk limits (an earlier author lost all its work to this):** `/tmp` holds at most 256 MB and `/sandbox` at most
512 MB. Going over either evicts this container immediately and every file you made is gone. Refilled 12-layer
boards are several MB each, so stage builds and grading copies in `/sandbox/scratch/`, delete each staging folder
when a build or grade finishes, start every command with `mkdir -p /sandbox/scratch && export TMPDIR=/sandbox/scratch` (the template grader's
`tempfile.mkdtemp` folders are never deleted; clear `/sandbox/scratch/sub_* /sandbox/scratch/ref_*` after grading), and run `du -sh /tmp /sandbox` every
few builds. Keep `pcb_task/` itself small: generated boards are rebuilt from code, so do not keep them.

What is collected at the end: only the files listed in the task prompt's deliverables (and up to 80 small text files),
so keep your task's source, report and grade records in `pcb_task/` as plain text. Boards are regenerated from code.
