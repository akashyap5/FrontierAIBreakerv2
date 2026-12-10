"""Lift one PCBWorld D3 routing problem unchanged: the board as PCBWorld prepares it, PCBWorld's clean-pass rule.

  .venv/bin/python tasks/pcbworld_lift/prepare.py mavbridge_mavbridge      # PCBWorld's own preparation, in a pod
  .venv/bin/python tasks/pcbworld_lift/build.py mavbridge_mavbridge 0344    # -> bundle_<board>/ and controls_<board>/

PCBWorld (arXiv 2607.05915, github.com/LGAI-Research/PCBWorld) scores a routed board as a clean pass when it is fully
connected and KiCad's DRC reports no error-level violation under the board's own project rules. Every language-model
agent in the paper scores 0.00 clean pass on the ten D3-B evaluation boards (best of five attempts, GPT-5.4 family and
Qwen3.5, in PCBWorld's step-by-step routing tool).

What is the same as PCBWorld: the board file (`processed_v9_guide_v3_unrouted.kicad_pcb`), its project rules, the pass
rule, and the track and via sizes its router uses (the net-class sizes). What differs: the solver works through
KiCad's Python API and `kicad-cli` in our pod instead of PCBWorld's routing tool (which needs a custom KiCad build),
our pod has KiCad 9.0.2 where PCBWorld builds 9.0.8, and one attempt is run, not five. The solver holds the complete
check; nothing is hidden. Board content stays out of git (third_party/, bundle_*/ and controls_*/ are ignored).
"""
import json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
NAME, RANK = sys.argv[1], sys.argv[2]
PREP = os.path.join(ROOT, "third_party", "pcbworld-prepared", NAME)
OUT, CTRL = os.path.join(HERE, "bundle_" + NAME), os.path.join(HERE, "controls_" + NAME)
rd = lambda *p: open(os.path.join(*p), errors="replace").read()

UNROUTED, ROUTED = rd(PREP, "processed_v9_guide_v3_unrouted.kicad_pcb"), rd(PREP, "processed_v9_guide_v3.kicad_pcb")
PRO_TEXT = rd(PREP, "processed_v9_guide_v3.kicad_pro")
PRO, SRC = json.loads(PRO_TEXT), json.load(open(os.path.join(PREP, "lift_source.json")))["source"]
CHECK = rd(HERE, "lift_check.py")
classes = {c["name"]: c for c in PRO["net_settings"]["classes"]}
net_class = {p["pattern"]: p["netclass"] for p in PRO["net_settings"].get("netclass_patterns") or []}
SIZES = {"default_width": classes["Default"]["track_width"], "via_size": classes["Default"]["via_diameter"], "via_drill": classes["Default"]["via_drill"],
         "net_width": {n: classes[c]["track_width"] for n, c in net_class.items()}}
N_PARTS, N_NETS = len(re.findall(r"\(footprint ", UNROUTED)), len(set(re.findall(r'\(net (\d+) "[^"]+"\)', UNROUTED)))
N_SEG, N_VIA = len(re.findall(r"\(segment\b", ROUTED)), len(re.findall(r"\(via\b", ROUTED))
N_ZONE = len(re.findall(r"\(zone\s+\(net\b", UNROUTED))      # real pours only, not the (zone_...) setup keys


def block(text, start):
    """End index of the s-expression that opens at text[start]."""
    depth, i, in_str = 0, start, False
    while i < len(text):
        ch = text[i]
        if ch == '"' and text[i - 1] != "\\":
            in_str = not in_str
        elif not in_str:
            depth += ch == "("
            depth -= ch == ")"
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced")


def controls():
    seg = [m.start() for m in re.finditer(r"\(segment", ROUTED)]
    a = seg[len(seg) // 2]
    removed = ROUTED[:a] + ROUTED[block(ROUTED, a):]
    thin = ROUTED[:seg[0]] + re.sub(r"\(width [\d.]+\)", "(width 0.12)", ROUTED[seg[0]:block(ROUTED, seg[0])], count=1) + ROUTED[block(ROUTED, seg[0]):]
    fp = ROUTED.index("(footprint ")
    at = re.search(r"\(at ([\d.\-]+) ([\d.\-]+)", ROUTED[fp:])
    moved = ROUTED[:fp + at.start()] + f"(at {float(at.group(1)) + 1.0:g} {at.group(2)}" + ROUTED[fp + at.end():]
    pts = [(float(x), float(y)) for x, y in re.findall(r"\(segment\s*\(start ([\d.\-]+) ([\d.\-]+)\)", ROUTED)]
    p, q = min(pts), max(pts)
    net = re.search(r"\(segment[\s\S]*?\(net (\d+)\)", ROUTED).group(1)
    extra = f'\t(segment (start {p[0]} {p[1]}) (end {q[0]} {q[1]}) (width 0.25) (layer "F.Cu") (net {net}) (uuid "00000000-0000-4000-8000-00000000c0de"))\n'
    end = ROUTED.rstrip().rfind(")")
    shorted = ROUTED[:end] + extra + ROUTED[end:]
    return {"reference_original_routing": ROUTED, "unrouted": UNROUTED, "one_track_removed": removed, "one_track_too_thin": thin,
            "one_part_moved": moved, "track_across_the_board": shorted}


def measure():
    """Run the check on the unrouted and the originally routed board in a pod."""
    from orchestrator.config import Cfg
    from orchestrator.sandbox_client import SandboxPool
    pool = SandboxPool(Cfg.load(os.path.join(ROOT, "configs", "local.env")), "dev")
    files = {"m/check_board.py": CHECK, "m/board_unrouted.kicad_pcb": UNROUTED, "m/board.kicad_pro": PRO_TEXT, "m/sizes.json": json.dumps(SIZES),
             "m/routed.kicad_pcb": ROUTED}
    with pool.claim() as sb:
        sb.push(files)
        a = sb.exec("cd m && python3 check_board.py board_unrouted.kicad_pcb 2>&1 | grep -E 'unconnected items|CLEAN PASS|error-level|undersized|FAILED|did not run|does not parse|Traceback|Error' | head -20", timeout=300)
        b = sb.exec("cd m && python3 check_board.py routed.kicad_pcb 2>&1 | grep -E 'unconnected items|CLEAN PASS|error-level|undersized|FAILED|did not run|does not parse|Traceback|Error' | head -20", timeout=300)
    print("unrouted board under the check:\n" + a["stdout"] + a["stderr"][-500:])
    n = int(re.search(r"unconnected items: (\d+)", a["stdout"]).group(1))
    assert "CLEAN PASS" in b["stdout"] and "NOT A CLEAN PASS" not in b["stdout"], b["stdout"] + b["stderr"]
    return n, b["stdout"]


GRADER = '''import json, os, sys, eelib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "oracle"))
import lift_check as L


def main(g):
    f = os.path.join(os.path.abspath(sys.argv[1]), "board.kicad_pcb")
    if not g.require("file_exists", os.path.isfile(f), "board.kicad_pcb missing"):
        return
    sizes = json.load(open(os.path.join(HERE, "oracle", "sizes.json")))
    r = L.check(f, os.path.join(HERE, "oracle", "board_unrouted.kicad_pcb"), os.path.join(HERE, "oracle", "board.kicad_pro"), sizes)
    if not g.require("board_parses", r["parses"], r["error"]):
        return
    for name, ok, detail in r["fixed"]:
        g.require(name, ok, "" if ok else detail)
    g.count("undersized_tracks_or_vias", len(r["size_errors"]), max=0)
    if r["size_errors"]:
        g.checks[-1]["detail"] = "; ".join(r["size_errors"][:4])
    if not g.require("drc_ran", r["drc_ok"], r["error"]):
        return
    g.count("drc_errors", len(r["violations"]), max=0)
    if r["violations"]:
        g.checks[-1]["detail"] = "; ".join(sorted({v["type"] for v in r["violations"]}))
    g.count("unconnected_items", len(r["unconnected"]), max=0)
    passed = all(c["passed"] for c in g.checks) and not g.errors
    routability = max(0.0, 1 - len(r["unconnected"]) / sizes["n_required"])     # PCBWorld's Rout.
    print(json.dumps({"passed": passed, "reward": 1.0 if passed else round(0.8 * routability, 3), "checks": g.checks, "margins": {},
                      "errors": g.errors, "routability": round(routability, 3), "tracks": r["n_tracks"], "vias": r["n_vias"]}))
    sys.stdout.flush()
    sys.exit(0)


eelib.guard(main)
'''


def prompt(n_required):
    POURS = f"{N_ZONE} copper pours" if N_ZONE else "the board has no copper pours"
    rows = "\n".join(f"| {c} | {', '.join(sorted(n for n, k in net_class.items() if k == c)) if c != 'Default' else 'every net not listed below'} | "
                     f"{classes[c]['track_width']:.2f} mm | {classes[c]['clearance']:.2f} mm |" for c in sorted(classes, key=lambda c: classes[c]["track_width"]))
    lic = (SRC.get("licenses") or {}).get("spdx_id")
    return f"""# Route a real two-layer circuit board to a clean pass (PCBWorld benchmark, D3-B board {RANK})

`board.kicad_pcb` is the layout of a real open-source board (the `{NAME.split('_')[0]}` project by {SRC.get('author')}, {lic} licence), exactly as the
PCBWorld routing benchmark prepares it: the {N_PARTS} parts are placed, the {N_NETS} nets are defined ({POURS}), and
every track and via has been removed. KiCad reports {n_required} unconnected items on it. Route the board.

## Goal: PCBWorld's "clean pass"

The board is fully connected and has zero error-level design-rule violations. This is checked with KiCad's own DRC
under the board's own project rules (`board.kicad_pro`), after any copper pours have been refilled.

## What you may change

Add tracks and vias on F.Cu and B.Cu, and nothing else. Footprints, pads, the net list, the board outline and the pour
definitions must stay exactly as they are. Do not edit `board.kicad_pro`; the grader uses its own copy. Do not add
graphic items on copper layers.

## Track and via sizes

PCBWorld routes every net at the size of its net class. Every track must be at least as wide as its net class says:

| Net class | Nets | Track width | Clearance |
|---|---|---|---|
{rows}

Vias: at least {SIZES['via_size']} mm in diameter with a drill of at least {SIZES['via_drill']} mm.

## How it is checked

`python3 check_board.py` runs everything the grader runs on `board.kicad_pcb`: the comparison of the fixed objects
with `board_unrouted.kicad_pcb`, the size rule above, the pour refill and
`kicad-cli pcb drc --severity-error --all-track-errors`. It prints the counts and the first violations and ends with
`CLEAN PASS` or `NOT A CLEAN PASS`. Nothing else is graded.

The original designer's routing used {N_SEG} track segments and {N_VIA} vias and is a clean pass under these rules, so the
board is routable.

## Hand-in

`board.kicad_pcb` in the workspace, as it stands when you finish. `board_unrouted.kicad_pcb` is a spare copy of the
starting board.
"""


def main():
    n_required, ref_out = measure()
    sizes = dict(SIZES, n_required=n_required)
    meta = {"title": f"Route PCBWorld D3-B board {RANK} ({NAME}) to a clean pass", "domain": "pcb_routing",
            "lever_ids": ["external_benchmark_lift", "routing_at_scale"],
            "summary": f"PCBWorld (arXiv 2607.05915) D3-B evaluation board {RANK}, prepared by PCBWorld's own scripts: {N_PARTS} parts, {N_NETS} nets, "
                       f"{n_required} unconnected items, every track and via removed. Pass rule as in PCBWorld: fully connected and zero "
                       f"error-level DRC violations under the board's own project rules, plus net-class track and via sizes. The solver "
                       f"has the complete check.",
            "sanity_cmd": "test -s board.kicad_pcb", "submission_files": ["board.kicad_pcb"],
            "parameters": {"source": SRC, "pcbworld_commit": "57738250415db0d409f44aca36dd43af25432971", "kicad": "9.0.2 (PCBWorld: 9.0.8)",
                           "sizes": sizes, "reference_tracks": N_SEG, "reference_vias": N_VIA},
            "fairness": "external_benchmark"}
    files = {"task_prompt.md": prompt(n_required), "meta.json": json.dumps(meta, indent=2) + "\n", "oracle_grade.py": GRADER,
             "workspace/board.kicad_pcb": UNROUTED, "workspace/board_unrouted.kicad_pcb": UNROUTED, "workspace/board.kicad_pro": PRO_TEXT,
             "workspace/check_board.py": CHECK, "workspace/sizes.json": json.dumps(sizes, indent=1) + "\n",
             "oracle/lift_check.py": CHECK, "oracle/board_unrouted.kicad_pcb": UNROUTED, "oracle/board.kicad_pro": PRO_TEXT,
             "oracle/sizes.json": json.dumps(sizes, indent=1) + "\n",
             "reference_solution/board.kicad_pcb": ROUTED, "trivial_baselines/unrouted/board.kicad_pcb": UNROUTED}
    ctl = controls()
    for base, tree in ((OUT, files), (CTRL, {f"{k}/board.kicad_pcb": v for k, v in ctl.items()})):
        shutil.rmtree(base, ignore_errors=True)
        for rel, text in tree.items():
            p = os.path.join(base, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
    print(f"{OUT}: {len(files)} files; {N_PARTS} parts, {N_NETS} nets, {N_ZONE} pours, {n_required} unconnected items; reference {N_SEG} tracks, {N_VIA} vias")
    print("reference under the check:\n" + ref_out)
    print("controls:", ", ".join(ctl))


if __name__ == "__main__":
    main()
