"""Prepare one PCBWorld D3 board exactly as PCBWorld does, by running its own scripts inside a worker pod.

  .venv/bin/python tasks/pcbworld_lift/prepare.py mavbridge_mavbridge

Inputs (both git-ignored, see docs/TASKS_AND_PROBLEM_FAMILIES.md):
  third_party/pcbworld-dl/PCBWorld          github.com/LGAI-Research/PCBWorld, BSD-3-Clause
  third_party/pcbench-corpus-dl/PCBench     github.com/PCBench/PCBench, MIT; each board keeps its own licence

Steps 0 to 2 of tools/datagen/pcbench_prep/ run unchanged: convert_v9.py (pcbnew load and save into KiCad 9 form),
drc_fix_v9.py (the project-rule patch under which the original routing passes DRC) and make_guide.py (per-net track
widths folded into the net classes, plus the copy with all tracks and vias removed). The only stand-in is
configs/loader/cli.py: the scripts import StrictArgumentParser from the repository's config package, which is
replaced here by a plain argparse parser. Output: third_party/pcbworld-prepared/<board>/.
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from orchestrator.config import Cfg
from orchestrator.sandbox_client import SandboxPool

name = sys.argv[1]
PW = os.path.join(ROOT, "third_party", "pcbworld-dl", "PCBWorld", "tools", "datagen", "pcbench_prep")
SRC = os.path.join(ROOT, "third_party", "pcbench-corpus-dl", "PCBench", "PCBs", name)
OUT = os.path.join(ROOT, "third_party", "pcbworld-prepared", name)

files = {"pw/tools/datagen/pcbench_prep/" + f: open(os.path.join(PW, f)).read()
         for f in ("convert_v9.py", "drc_fix_v9.py", "make_guide.py", "kicad_tools.py", "netclass_defaults.py")}
files["pw/configs/__init__.py"] = ""
files["pw/configs/loader/__init__.py"] = ""
files["pw/configs/loader/cli.py"] = "import argparse\n\n\nclass StrictArgumentParser(argparse.ArgumentParser):\n    pass\n"
for f in ("processed.kicad_pcb", "metadata.json", "final.json"):
    files[f"data/PCBench/PCBs/{name}/{f}"] = open(os.path.join(SRC, f), errors="replace").read()

CMD = """set -e
W=$PWD
export PCBENCH_PCBS_ROOT=$W/data/PCBench/PCBs PCBENCH_V9_ROOT=$W/data/work/v9 PCBENCH_NEWDRC_OUT=$W/data/work/newdrc
export KICAD_CLI=$(which kicad-cli) PCBNEW_PYTHON=$(which python3)
export PYTHONPATH=$W/pw            # drc_fix_v9.py and make_guide.py import configs.loader.cli from the repository root
kicad-cli --version
cd pw
echo "== step 0 convert"; python3 tools/datagen/pcbench_prep/convert_v9.py --workers 1
echo "== step 1 drc patch"; python3 tools/datagen/pcbench_prep/drc_fix_v9.py --workers 1
echo "== step 2 guide"; python3 tools/datagen/pcbench_prep/make_guide.py --base-dir $PCBENCH_NEWDRC_OUT --stem processed_v9 --suffix _guide_v3 --workers 1 --log $W/data/work/make_guide_log.json
echo "== outputs"; ls -la $PCBENCH_NEWDRC_OUT/*/
cat $W/data/work/make_guide_log.json | head -c 1500
"""
pool = SandboxPool(Cfg.load(os.path.join(ROOT, "configs", "local.env")), "dev")
with pool.claim() as sb:
    sb.push(files)
    r = sb.exec(CMD, timeout=900)
    print("exit", r["exit_code"], "seconds", r.get("seconds"))
    print(r["stdout"][-6000:])
    if r["exit_code"] != 0:
        print("STDERR", r["stderr"][-3000:])
        sys.exit(1)
    got = sb.pull(f"data/work/newdrc/{name}")
os.makedirs(OUT, exist_ok=True)
for rel, text in got.items():
    with open(os.path.join(OUT, os.path.basename(rel)), "w") as f:
        f.write(text)
json.dump({"board": name, "source": json.load(open(os.path.join(SRC, "metadata.json")))}, open(os.path.join(OUT, "lift_source.json"), "w"), indent=1)
print("saved:", sorted(os.listdir(OUT)))
