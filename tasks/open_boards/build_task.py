"""Build one open-boards routing task from a spec (tasks/open_boards/specs/<task>.json):

  1. blackout: remove only the target nets' top-level segments, arcs and vias from the published board (text edit,
     KiCad 9 file); placement, zones and every other net stay;
  2. check every endpoint pad (reference, pad number, net, copper layer) against the board, and every reference
     designator named in the prompt;
  3. assemble the bundle (meta, prompt, wrapper, oracle with the generalised x4-v2 grader, gold, workspace);
  4. on a fresh pod: refill + save the starter, build the starter DRC baseline and integrity digest.

    python3 build_task.py specs/<task>.json [--skip-pod]
"""
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
GRADER_SRC = os.path.join(HERE, "grader_src")
GRADER_FILES = ("si_checks.py", "oracle_grade.py", "drc_baseline.py", "board_integrity.py", "zdiff2d.py")
NET_DECLARATION = re.compile(r'^\t\(net (\d+) "((?:[^"\\]|\\.)*)"\)$', re.M)
COPPER_HEADS = ("\t(segment", "\t(arc", "\t(via")
EMPTY_RULES = "(version 1)\n"
POD_BUILD_DIR = "/sandbox/openboard_build"
POD_TIMEOUT_S = 290

WRAPPER = '''"""Runs the {code} grader (oracle/pcb_task/oracle_src/oracle_grade.py: the fixed JETSON-PCIE-X4 v2 grader,
generalised to read oracle/task_nets.json) on a submission folder: python3 oracle_grade.py <submission dir containing
{board}>. Its last stdout line is the eelib grading JSON. Locked rules come from oracle/pcb_task/out/starter; the
starter baselines are precomputed in oracle/."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GRADER = os.path.join(HERE, "oracle", "pcb_task", "oracle_src", "oracle_grade.py")
BOARD_NAME = "{board}"

board = os.path.join(os.path.abspath(sys.argv[1]), BOARD_NAME)
environment = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
result = subprocess.run([sys.executable, GRADER, "--board", board], env=environment,
                        capture_output=True, text=True)
sys.stderr.write(result.stderr[-4000:])
sys.stdout.write(result.stdout)
sys.exit(result.returncode)
'''


def top_level_items(text):
    """(start, end) character spans of the top-level items of a pcbnew-saved board (each starts at '\\n\\t(')."""
    starts = [match.start() + 1 for match in re.finditer(r"\n\t\(", text)]
    closing = text.rindex("\n)")
    return list(zip(starts, starts[1:] + [closing]))


def blackout(text, target_nets):
    """Board text without the target nets' segments, arcs and vias; and the count removed per net."""
    codes = {code: name for code, name in NET_DECLARATION.findall(text) if name in target_nets}
    missing = set(target_nets) - set(codes.values())
    if missing:
        raise SystemExit("nets not on the board: %s" % sorted(missing))
    removed = {name: 0 for name in target_nets}
    kept, cursor = [], 0
    for start, end in top_level_items(text):
        item = text[start:end]
        if item.startswith(COPPER_HEADS):
            match = re.search(r"\n\t\t\(net (\d+)\)", item)
            if match and match.group(1) in codes:
                kept.append(text[cursor:start])
                cursor = end
                removed[codes[match.group(1)]] += 1
    kept.append(text[cursor:])
    return "".join(kept), removed


def footprint_pads(text):
    """{(reference, pad number): (net name, [copper layers])} for every pad of every footprint."""
    pads = {}
    for start, end in top_level_items(text):
        item = text[start:end]
        if not item.startswith("\t(footprint"):
            continue
        reference = re.search(r'\(property "Reference" "([^"]+)"', item).group(1)
        for pad in re.finditer(r'\n\t\t\(pad "([^"]*)"(.*?)\n\t\t\)', item, re.S):
            net = re.search(r'\(net (?:\d+ )?"((?:[^"\\]|\\.)*)"\)', pad.group(2))
            layers = re.search(r"\(layers ([^)]*)\)", pad.group(2))
            copper = [layer.strip('"') for layer in (layers.group(1).split() if layers else []) if ".Cu" in layer]
            pads.setdefault((reference, pad.group(1)), (net.group(1) if net else "", copper))
    return pads


def check_endpoints(text, spec):
    """Every endpoint 'REF.PAD (LAYER)' must be a pad of that footprint, on that net, with that copper layer."""
    pads = footprint_pads(text)
    problems = []
    for section in spec["task_nets"]["sections"]:
        for net, entries in section["endpoints"].items():
            for entry in entries:
                reference, number = entry.split()[0].split(".", 1)
                layer = entry.split("(")[1].rstrip(")")
                pad_net, copper = pads.get((reference, number), (None, []))
                if pad_net != net or not (layer in copper or "*.Cu" in copper):
                    problems.append("%s on %s: board has net %r layers %s" % (entry, net, pad_net, copper))
    references = {reference for reference, _ in pads}
    return problems, references


def check_prompt(prompt, references, spec):
    """Every reference designator and pad number named in the prompt exists on the board."""
    problems = []
    for designator in sorted(set(re.findall(r"\b([A-Z]{1,3}\d{1,4})\b", prompt))):
        if designator not in references and designator not in spec.get("prompt_non_designators", []):
            problems.append("prompt names %s, which is not a footprint on the board" % designator)
    return problems


def write(path, content, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as handle:
        handle.write(content)


def assemble(spec, task_dir, gold_text, starter_text, project_text, rules_text):
    stem = spec["task_nets"]["stem"]
    if os.path.exists(task_dir):
        shutil.rmtree(task_dir)
    project_files = {".kicad_pro": project_text, ".kicad_dru": rules_text}
    for folder, board_text in (("reference_solution", gold_text), ("workspace", starter_text),
                               ("workspace/starter", starter_text), ("oracle/pcb_task/out/starter", starter_text)):
        write(os.path.join(task_dir, folder, stem + ".kicad_pcb"), board_text)
        for suffix, content in project_files.items():
            write(os.path.join(task_dir, folder, stem + suffix), content)
    shutil.copy(spec["licence_file"], os.path.join(task_dir, "workspace", "LICENSE"))
    write(os.path.join(task_dir, "workspace", "ATTRIBUTION.md"), spec["attribution"] + "\n")
    os.makedirs(os.path.join(task_dir, "oracle", "pcb_task", "oracle_src"), exist_ok=True)
    for name in GRADER_FILES:
        shutil.copy(os.path.join(GRADER_SRC, name), os.path.join(task_dir, "oracle", "pcb_task", "oracle_src", name))
    write(os.path.join(task_dir, "oracle", "task_nets.json"), json.dumps(spec["task_nets"], indent=1) + "\n")
    write(os.path.join(task_dir, "oracle_grade.py"), WRAPPER.format(code=spec["code"], board=stem + ".kicad_pcb"))
    write(os.path.join(task_dir, "task_prompt.md"), open(os.path.join(HERE, spec["prompt_file"])).read())
    meta = {"title": spec["title"], "domain": "pcb_si", "lever_ids": [], "fairness": "hidden_review",
            "submission_files": [stem + ".kicad_pcb", stem + ".kicad_pro", stem + ".kicad_dru"],
            "sanity_cmd": "test -f starter/%s.kicad_pcb" % stem, "summary": spec["summary"]}
    write(os.path.join(task_dir, "meta.json"), json.dumps(meta, indent=1) + "\n")


def read_tree(root, skip=()):
    files = {}
    for directory, _, names in os.walk(root):
        if any(part in directory for part in skip):
            continue
        for name in names:
            if name.endswith(".pyc") or name == ".DS_Store":
                continue
            path = os.path.join(directory, name)
            files[os.path.relpath(path, root)] = open(path).read()
    return files


def build_on_pod(task_dir, stem, run_id):
    """Refill the starter and build its baselines on a fresh pod; write them into the bundle."""
    sys.path.insert(0, REPO)
    from orchestrator.config import Cfg
    from orchestrator.sandbox_client import SandboxPool
    cfg = Cfg.load(os.path.join(REPO, "configs", "local.env"))
    with SandboxPool(cfg, run_id).claim() as sandbox:
        print("pod", sandbox.pod, flush=True)
        files = read_tree(task_dir, skip=("reference_solution", "workspace"))
        files["pod_build.py"] = open(os.path.join(HERE, "pod_build.py")).read()
        sandbox.push(files, POD_BUILD_DIR)
        result = sandbox.exec("rm -rf /sandbox/build_out; mkdir -p /sandbox/scratch; export TMPDIR=/sandbox/scratch; "
                              "python3 pod_build.py %s" % stem, cwd=POD_BUILD_DIR, timeout=POD_TIMEOUT_S)
        print(result["stdout"][-3000:], result.get("stderr", "")[-2000:], "exit", result.get("exit_code"),
              "s", result.get("seconds"), flush=True)
        pulled = sandbox.pull("build_out")
    parts = sorted(name for name in pulled if name.startswith("starter/part"))
    starter_text = "".join(pulled[name] for name in parts)
    if not starter_text.startswith("(kicad_pcb"):
        raise SystemExit("pod build returned no starter")
    for folder in ("workspace", "workspace/starter", "oracle/pcb_task/out/starter"):
        write(os.path.join(task_dir, folder, stem + ".kicad_pcb"), starter_text)
    for name in ("starter_drc_baseline.json", "starter_integrity_digest.json"):
        write(os.path.join(task_dir, "oracle", name), pulled["oracle/" + name])
    return len(starter_text)


def main():
    spec_path = os.path.abspath(sys.argv[1])
    spec = json.load(open(spec_path))
    task_dir = os.path.join(REPO, "tasks", spec["task_folder"])
    stem = spec["task_nets"]["stem"]
    gold_text = open(spec["source_board"], encoding="utf-8").read()
    target_nets = [net for section in spec["task_nets"]["sections"] for net in section["nets"]]
    starter_text, removed = blackout(gold_text, target_nets)
    print("removed copper items per net:", removed)
    if not all(removed.values()):
        raise SystemExit("a target net had no copper to remove")
    problems, references = check_endpoints(gold_text, spec)
    prompt = open(os.path.join(HERE, spec["prompt_file"])).read()
    problems += check_prompt(prompt, references, spec)
    print("endpoint/prompt problems:", problems or "none")
    if problems:
        raise SystemExit(1)
    rules_text = open(spec["source_rules"]).read() if spec.get("source_rules") else EMPTY_RULES
    assemble(spec, task_dir, gold_text, starter_text, open(spec["source_project"]).read(), rules_text)
    print("assembled", task_dir)
    if "--skip-pod" not in sys.argv:
        print("refilled starter bytes", build_on_pod(task_dir, stem, "openboards-build"))


if __name__ == "__main__":
    main()
