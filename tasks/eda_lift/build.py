"""Lift one EDA Bench task into a bundle, unchanged apart from file paths.

  python3 tasks/eda_lift/build.py <task_id>        # -> tasks/eda_lift/bundle_<task_id>/   (not committed)

Source: https://github.com/EDA-bench/eda-bench, cloned to third_party/eda-bench (the repository carries no
licence of its own, so neither the clone nor the generated bundles are committed; each task's board has the
licence named in its task.toml). The solver gets EDA Bench's own brief and must build a complete KiCad project
(schematic + routed board) from it. The grade is EDA Bench's own verifier (connectors, pads, nets and routed
copper traced and exercised with ngspice against the task's hidden contract), run unmodified in a grading pod.

Known limits of that verifier, documented by its authors: it rejects some electrically equivalent boards (a
uniform track-width change scores 0.25, generic net names 0.65). So a low score is NOT taken as a real failure
here: every failed attempt is also checked for objective defects (shorts, open connections, missing parts,
board and schematic that disagree) before it is counted. See README.
"""
import json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "third_party", "eda-bench")
TASK = sys.argv[1]
SRC = os.path.join(ROOT, "dataset", TASK)
OUT = os.path.join(HERE, f"bundle_{TASK}")
PASS_SCORE = 0.9                                     # EDA Bench's score is 0..1; its reference scores 1.0

GRADER = '''import json, os, shutil, sys, tempfile
from pathlib import Path
import eelib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "oracle", "verifier"))
STEM, PASS_SCORE = @STEM@, @PASS@


def main(g):
    sub = Path(os.path.abspath(sys.argv[1])) / "final_project"
    names = [STEM + e for e in (".kicad_pro", ".kicad_sch", ".kicad_pcb")]
    have = [n for n in names if (sub / n).is_file() and (sub / n).stat().st_size > 0]
    if not g.require("project_files_exist", len(have) == 3, "missing or empty: " + ", ".join(n for n in names if n not in have)):
        return
    from tasks.specs import load_task_spec
    work = Path(tempfile.mkdtemp(prefix="eda_"))
    try:
        ev = load_task_spec(Path(HERE) / "oracle" / "task").evaluate_project(sub, work / "work")
        m = ev.metrics
        score = float(m.get("reward") or 0.0)
        g.require("eda_bench_build_success", bool(m.get("build_success")), "the EDA Bench verifier could not build / parse the project")
        g.check("eda_bench_score", score, lo=PASS_SCORE)
        keep = {k: v for k, v in m.items() if isinstance(v, (int, float, str, bool))}
        print("EDA_METRICS " + json.dumps(keep)[:6000])
        safe = lambda v: ({str(k): safe(x) for k, x in v.items()} if isinstance(v, dict) else [safe(x) for x in v] if isinstance(v, (list, tuple)) else v)
        print("EDA_RAW " + json.dumps(safe(ev.raw), default=str)[:20000])
    finally:
        shutil.rmtree(work, ignore_errors=True)


eelib.guard(main)
'''

NOTES = """

## Sandbox notes (added for this environment; the brief above is EDA Bench's, unchanged apart from paths)
- Work in the current directory; the project folder is `final_project/` (placeholder files are there).
- Installed: KiCad 9 (`kicad-cli`, and the `pcbnew` Python module), ngspice, Python 3. There is no network
  access, and KiCad's symbol and footprint libraries are not installed: symbols and footprints have to be
  written into the project files.
- The result is scored by EDA Bench's own verifier against a hidden reference and contract.
"""


def main():
    toml = open(os.path.join(SRC, "task.toml")).read()
    stem = re.search(r'project_stem = "([^"]+)"', toml).group(1)
    meta_of = lambda k: re.search(rf'{k} = "([^"]*)"', toml).group(1)
    brief = open(os.path.join(SRC, "instruction.md")).read().replace("/workspace/final_project", "final_project")
    files = {"task_prompt.md": brief.rstrip() + NOTES,
             "oracle_grade.py": GRADER.replace("@STEM@", repr(stem)).replace("@PASS@", repr(PASS_SCORE)),
             "oracle/task/task.toml": toml, "oracle/task/instruction.md": open(os.path.join(SRC, "instruction.md")).read()}
    for d, _, fs in os.walk(os.path.join(ROOT, "verifier")):
        for f in fs:
            if f.endswith(".py"):
                p = os.path.join(d, f)
                files["oracle/verifier/" + os.path.relpath(p, os.path.join(ROOT, "verifier"))] = open(p).read()
    for f in os.listdir(os.path.join(SRC, "contract")):
        files["oracle/task/contract/" + f] = open(os.path.join(SRC, "contract", f)).read()
    ref = os.path.join(SRC, "solution", "reference")
    for ext in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
        text = open(os.path.join(ref, stem + ext), errors="replace").read()
        files[f"reference_solution/final_project/{stem}{ext}"] = text
        files[f"oracle/task/solution/reference/{stem}{ext}"] = text
        files[f"workspace/final_project/{stem}{ext}"] = "\n"
    extra = [f for f in os.listdir(ref) if not f.startswith(stem + ".kicad_")]
    files["meta.json"] = json.dumps({
        "title": f"EDA Bench: {meta_of('description')}", "domain": "pcb", "lever_ids": ["eda_bench_lift"],
        "summary": "An EDA Bench task lifted unchanged: build a complete KiCad project from a prose brief; scored by "
                   "EDA Bench's own verifier against its hidden contract.",
        "sanity_cmd": "ls final_project",
        "submission_files": [f"final_project/{stem}{e}" for e in (".kicad_pro", ".kicad_sch", ".kicad_pcb")],
        "fairness": "external_benchmark",
        "parameters": {"benchmark": "EDA Bench (github.com/EDA-bench/eda-bench, commit 5d65bff)", "task": TASK,
                       "difficulty": meta_of("difficulty"), "source_repo_url": meta_of("source_repo_url"),
                       "source_license": meta_of("source_license"), "pass_score": PASS_SCORE,
                       "reference_files_not_copied": extra}}, indent=2) + "\n"
    shutil.rmtree(OUT, ignore_errors=True)
    for rel, text in files.items():
        p = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    print(f"{OUT}: {len(files)} files, {sum(map(len, files.values())) // 1000} kB, stem {stem}, difficulty {meta_of('difficulty')}, other reference files {extra}")


if __name__ == "__main__":
    main()
