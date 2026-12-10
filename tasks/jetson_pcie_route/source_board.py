"""Text-level access to Antmicro's jetson-orin-baseboard files (KiCad 8 source, KiCad 9 saved starter).

The source board is 36 MB; everything here is plain string work so it runs on the Mac without KiCad:
remove the target nets' tracks and vias (the starter), pull out Antmicro's own routing of them (the gold),
append new tracks and vias as KiCad s-expressions (controls), and black out the impedance in net-class names and
the PCIe pair-geometry rules.
"""
import json
import math
import os
import re
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
SOURCE_DIR = os.path.join(REPO_ROOT, "third_party", "jetson-orin-baseboard-dl")
BOARD_NAME = "jetson-orin-baseboard"

TARGET_NETS = ("PCIE0_TX0_P", "PCIE0_TX0_N", "/M.2/C_PCIE0_TX0_P", "/M.2/C_PCIE0_TX0_N")
CLASS_PREFIXES = ("85Ohm-diff_", "100Ohm-diff_")     # impedance in the class names; replaced by "diff_"
NEW_CLASS_PREFIX = "diff_"
REMOVED_RULES = ("(pcie_inner", "(pcie_outer")       # the PCIe class's pair width / gap rules
ITEM_BLOCK = re.compile(r"\n\t\((segment|arc|via)\n.*?\n\t\)", re.S)
NET_IN_BLOCK = re.compile(r"\n\t\t\(net (\d+)\)")


def read(path):
    with open(path) as source:
        return source.read()


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as output:
        output.write(text)


def net_numbers(board_text):
    """{net name: number} from the board's net table."""
    head = board_text[:board_text.index("\n\t(footprint")]
    return {name: int(number) for number, name in re.findall(r'\n\t\(net (\d+) "((?:[^"\\]|\\.)*)"\)', head)}


def split_target_items(board_text, nets=TARGET_NETS):
    """(board without the nets' segment / arc / via blocks, [removed blocks])."""
    numbers = {net_numbers(board_text)[net] for net in nets}
    removed, kept, cursor = [], [], 0
    for match in ITEM_BLOCK.finditer(board_text):
        net = NET_IN_BLOCK.search(match.group(0))
        if net and int(net.group(1)) in numbers:
            kept.append(board_text[cursor:match.start()])
            removed.append(match.group(0))
            cursor = match.end()
    kept.append(board_text[cursor:])
    return "".join(kept), removed


def renumber_blocks(blocks, old_numbers, new_numbers):
    """Rewrite '(net N)' in item blocks from one board's numbering to another's (by net name)."""
    by_old = {old_numbers[name]: new_numbers[name] for name in old_numbers if name in new_numbers}
    return [NET_IN_BLOCK.sub(lambda m: f"\n\t\t(net {by_old[int(m.group(1))]})", block) for block in blocks]


def append_blocks(board_text, blocks):
    """The board with item blocks inserted before its final closing parenthesis."""
    body = board_text.rstrip()
    assert body.endswith(")")
    return body[:-1] + "".join(blocks) + "\n)\n"


def fmt(value):
    return f"{value:.6f}".rstrip("0").rstrip(".")


def segment_block(net_number, layer, start, end, width):
    return (f"\n\t(segment\n\t\t(start {fmt(start[0])} {fmt(start[1])})\n\t\t(end {fmt(end[0])} {fmt(end[1])})\n"
            f"\t\t(width {fmt(width)})\n\t\t(layer \"{layer}\")\n\t\t(net {net_number})\n"
            f"\t\t(uuid \"{uuid.uuid4()}\")\n\t)")


def via_block(net_number, position, size=0.45, drill=0.1, layers=("F.Cu", "B.Cu")):
    layer_text = " ".join(f'"{layer}"' for layer in layers)
    return (f"\n\t(via\n\t\t(at {fmt(position[0])} {fmt(position[1])})\n\t\t(size {fmt(size)})\n"
            f"\t\t(drill {fmt(drill)})\n\t\t(layers {layer_text})\n\t\t(net {net_number})\n"
            f"\t\t(uuid \"{uuid.uuid4()}\")\n\t)")


# --- parsed gold geometry --------------------------------------------------------------------------------------------

def parse_block(block):
    """{kind, net, layer, start, mid, end, width} or {kind: via, net, at, size, drill, layers} from one item block."""
    kind = block.split("(", 2)[1].split("\n")[0].strip()

    def numbers(key):
        found = re.search(r"\(" + key + r" ([-\d. ]+)\)", block)
        return [float(v) for v in found.group(1).split()] if found else None
    net = int(NET_IN_BLOCK.search(block).group(1))
    if kind == "via":
        layers = re.findall(r'"([^"]+)"', re.search(r"\(layers ([^)]*)\)", block).group(1))
        return {"kind": "via", "net": net, "at": numbers("at"), "size": numbers("size")[0],
                "drill": numbers("drill")[0], "layers": layers}
    layer = re.search(r'\(layer "([^"]+)"\)', block).group(1)
    return {"kind": kind, "net": net, "layer": layer, "start": numbers("start"), "mid": numbers("mid"),
            "end": numbers("end"), "width": numbers("width")[0]}


def arc_points(item, max_chord=0.02):
    """Polyline approximation of an arc item (start ... end)."""
    start, mid, end = item["start"], item["mid"], item["end"]
    ax, ay = start
    bx, by = mid
    cx, cy = end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    radius = math.dist((ux, uy), start)
    a0, am, a1 = (math.atan2(p[1] - uy, p[0] - ux) for p in (start, mid, end))
    sweep = (a1 - a0) % (2 * math.pi)
    if (am - a0) % (2 * math.pi) > sweep:
        sweep -= 2 * math.pi
    count = max(2, int(abs(sweep) * radius / max_chord) + 1)
    points = [[ux + radius * math.cos(a0 + sweep * k / count), uy + radius * math.sin(a0 + sweep * k / count)]
              for k in range(count + 1)]
    points[0], points[-1] = list(start), list(end)
    return points


def blackout_project(project_text):
    """Net-class names without the impedance prefix."""
    for prefix in CLASS_PREFIXES:
        project_text = project_text.replace(prefix, NEW_CLASS_PREFIX)
    return project_text


def blackout_rules(rules_text):
    """Class names without the impedance prefix, and the PCIe pair width / gap rules removed."""
    for prefix in CLASS_PREFIXES:
        rules_text = rules_text.replace(prefix, NEW_CLASS_PREFIX)
    for rule_name in REMOVED_RULES:
        start = rules_text.index(f'(rule "{rule_name}"')
        end = rules_text.index("\n)\n", start) + 3
        rules_text = rules_text[:start] + rules_text[end:]
    return rules_text
