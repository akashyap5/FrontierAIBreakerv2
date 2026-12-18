"""Render the copper a solver added to a KiCad board, one SVG per copper layer, inside the worker image.

  python3 board_render_in_container.py SUBMITTED.kicad_pcb STARTER.kicad_pcb OUT_DIR [GRADE.json]

Each layer is plotted by KiCad itself (kicad-cli pcb export svg), cropped to the added copper plus a margin, and the
added tracks and vias are drawn over it in a highlight colour. Output is deterministic for a given pair of boards:
KiCad's date stamp is removed and items are written in sorted order. Writes OUT_DIR/render.json describing the
images (or saying that no copper was added).

With a grade, the failing checks are marked in cyan: a circle at each place the grader records a position (spacing
violations with the copper they come too close to, return vias), and a cyan halo around the added copper of each net a
failing check names (skew, reference plane, impedance). render.json lists every failing check.
"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile

import pcbnew

MARGIN_MM = 1.5                 # board shown around the added copper
PIXELS_PER_MM = 24              # on-screen size of the SVG (its content stays vector)
ARC_SEGMENT_DEG = 5.0           # arcs are drawn as polylines with this step
HIGHLIGHT_COLOUR = "#FFD400"
HIGHLIGHT_OPACITY = 0.55
BACKGROUND_COLOUR = "#101418"
LABEL_SIZE_MM = 0.6
OUTLINE_LAYER = "Edge.Cuts"
RENDER_INFO_FILE = "render.json"
KICAD_TITLE_PATTERN = re.compile(r"<title>.*?</title>\s*", re.S)   # carries the plot date, so it is dropped
SVG_HEADER_PATTERN = re.compile(r'width="[^"]*"\s+height="[^"]*"\s+viewBox="[^"]*"')
NANOMETRES_PER_MM = 1e6
FAILURE_COLOUR = "#00E5FF"      # cyan: KiCad already plots copper in red
FAILURE_HALO_EXTRA_MM = 0.12    # the cyan halo is this much wider than the track it surrounds
MIN_MARKER_RADIUS_MM = 0.35
MARKER_RADIUS_SHARE = 0.025     # a marker's radius as a share of the image width, so it shows in the full view
MARKER_STROKE_SHARE = 0.15      # stroke width as a share of the marker radius
NEIGHBOUR_STROKE_MM = 0.05      # the other copper a spacing violation is measured against
MARKER_MERGE_MM = 0.2           # violation points closer than this draw one marker
INNERMOST_RECORD_PATTERN = re.compile(r"\{[^{}]*\}")
MIN_GAP_PATTERN = re.compile(r'"min_gap_mm":\s*(-?[\d.]+)')
REQUIRED_GAPS_PATTERN = re.compile(r'"required_mm":\s*\{([^}]*)\}')
LAYER_VALUE_PATTERN = re.compile(r'"([^"]+)":\s*(-?[\d.]+)')
SUMMARY_MAX_CHARS = 160
# Optional settings (environment), used to draw a second board in the same frame (the original routing beside a
# hand-in): RENDER_BOX "x0,y0,x1,y1" in mm fixes the view, RENDER_LAYERS "F.Cu,In3.Cu" fixes the layers drawn,
# RENDER_PREFIX prefixes the file names, RENDER_LABEL replaces the layer caption, RENDER_MEASURE_ONLY=1 writes
# render.json (box and layers) without plotting, RENDER_PAD_NETS "NET_A,NET_B" highlights the pads of those nets
# (the starter has no added copper to highlight, so its pads show what had to be connected).
BOX_ENV, LAYERS_ENV, PREFIX_ENV, LABEL_ENV, MEASURE_ONLY_ENV, PAD_NETS_ENV = (
    "RENDER_BOX", "RENDER_LAYERS", "RENDER_PREFIX", "RENDER_LABEL", "RENDER_MEASURE_ONLY", "RENDER_PAD_NETS")
DEFAULT_LABEL = "added copper yellow, failures cyan"
TEXT_POSITION_PATTERN = re.compile(r"\bat \((-?\d+\.?\d*), (-?\d+\.?\d*)\)")   # e.g. "junction at (92.40, 163.58)"


def main():
    """Find the added copper, then plot and highlight each layer it is on."""
    submitted_path, starter_path, out_dir = sys.argv[1:4]
    os.makedirs(out_dir, exist_ok=True)
    submitted = pcbnew.LoadBoard(submitted_path)
    added = added_copper(submitted, pcbnew.LoadBoard(starter_path))
    nets = sorted({item["net"] for item in added})
    failures = failing_checks(sys.argv[4], nets) if len(sys.argv) > 4 else []
    images = []
    natural_box = bounding_box(added) if added else None
    natural_layers = layers_with_tracks(submitted, added)
    box = env_box() or natural_box
    if box and not os.environ.get(MEASURE_ONLY_ENV):
        for layer in env_layers() or natural_layers:
            images.append(render_layer(submitted_path, submitted, layer, added, box, out_dir, failures))
    info = {"added_tracks": sum(item["kind"] != "via" for item in added),
            "added_vias": sum(item["kind"] == "via" for item in added),
            "nets": nets, "images": images, "natural_box_mm": natural_box, "natural_layers": natural_layers,
            "failures": [{key: failure[key] for key in ("check", "nets", "value", "limit", "summary")}
                         | {"located": len(failure["markers"])}
                         for failure in failures]}
    with open(os.path.join(out_dir, RENDER_INFO_FILE), "w") as handle:
        json.dump(info, handle, indent=1, sort_keys=True)


def added_copper(submitted, starter):
    """Tracks, arcs and vias of the submitted board that the starter does not have, in a stable order."""
    starter_keys = {item_key(item) for item in starter.GetTracks()}
    added = [describe(submitted, item) for item in submitted.GetTracks() if item_key(item) not in starter_keys]
    return sorted(added, key=lambda item: json.dumps(item, sort_keys=True))


def item_key(item):
    """What makes two copper items the same: type, geometry, width, layer and net."""
    key = [item.GetClass(), item.GetStart().x, item.GetStart().y, item.GetEnd().x, item.GetEnd().y,
           copper_width(item), item.GetLayer(), item.GetNetname()]
    if item.GetClass() == "PCB_ARC":
        key += [item.GetMid().x, item.GetMid().y]
    return tuple(key)


def describe(board, item):
    """A plain record of one added item, in millimetres."""
    record = {"net": item.GetNetname(), "width_mm": mm(copper_width(item))}
    if item.GetClass() == "PCB_VIA":
        return dict(record, kind="via", centre=point_mm(item.GetStart()))
    record.update(kind="track", layer=board.GetLayerName(item.GetLayer()))
    if item.GetClass() == "PCB_ARC":
        return dict(record, points=arc_points(item))
    return dict(record, points=[point_mm(item.GetStart()), point_mm(item.GetEnd())])


def copper_width(item):
    """Track width, or a via's pad diameter on the top layer (vias need a layer to say)."""
    if item.GetClass() == "PCB_VIA":
        return item.GetWidth(pcbnew.F_Cu)
    return item.GetWidth()


def arc_points(arc):
    """Points along an arc from its start, through its middle, to its end."""
    centre = point_mm(arc.GetCenter())
    radius = mm(arc.GetRadius())
    start, middle, end = (angle_deg(centre, point_mm(p)) for p in (arc.GetStart(), arc.GetMid(), arc.GetEnd()))
    sweep = (end - start) % 360
    if (middle - start) % 360 > sweep:          # the arc runs the other way round
        sweep -= 360
    steps = max(2, int(abs(sweep) / ARC_SEGMENT_DEG) + 1)
    return [[round(centre[0] + radius * math.cos(math.radians(start + sweep * i / steps)), 4),
             round(centre[1] + radius * math.sin(math.radians(start + sweep * i / steps)), 4)] for i in range(steps + 1)]


def env_box():
    """The view fixed by RENDER_BOX, or None."""
    text = os.environ.get(BOX_ENV)
    return [float(value) for value in text.split(",")] if text else None


def env_layers():
    """The layers fixed by RENDER_LAYERS, or None."""
    text = os.environ.get(LAYERS_ENV)
    return [layer for layer in text.split(",") if layer] if text else None


def bounding_box(added):
    """[x0, y0, x1, y1] around every added item, plus the margin."""
    xs, ys = [], []
    for item in added:
        for x, y in item.get("points") or [item["centre"]]:
            xs.append(x)
            ys.append(y)
    return [round(min(xs) - MARGIN_MM, 3), round(min(ys) - MARGIN_MM, 3),
            round(max(xs) + MARGIN_MM, 3), round(max(ys) + MARGIN_MM, 3)]


def layers_with_tracks(board, added):
    """Copper layers that carry added tracks, top to bottom."""
    names = {item["layer"] for item in added if item["kind"] == "track"}
    return [board.GetLayerName(layer) for layer in board.GetEnabledLayers().CuStack() if board.GetLayerName(layer) in names]


def render_layer(board_path, board, layer, added, box, out_dir, failures):
    """One layer plotted by KiCad, cropped to box, with the added copper and the failures marked; returns its record."""
    plotted = plot_layer(board_path, layer)
    svg = crop(KICAD_TITLE_PATTERN.sub("", plotted), box)
    overlay = failure_halos(layer, added, failures) + highlight(layer, added) + failure_markers(layer, failures, box)
    overlay += pad_highlights(board, layer) + label(layer, box)
    svg = svg.replace("</svg>", overlay + "</svg>")
    file_name = f"{os.environ.get(PREFIX_ENV, '')}{safe_name(layer)}.svg"
    with open(os.path.join(out_dir, file_name), "w") as handle:
        handle.write(svg)
    nets = sorted({item["net"] for item in added if item.get("layer") == layer})
    return {"layer": layer, "file": file_name, "box_mm": box, "nets": nets}


def plot_layer(board_path, layer):
    """KiCad's own SVG plot of one copper layer and the board outline, in board coordinates (mm)."""
    with tempfile.TemporaryDirectory() as scratch:
        svg_path = os.path.join(scratch, "layer.svg")
        subprocess.run(["kicad-cli", "pcb", "export", "svg", "--layers", f"{layer},{OUTLINE_LAYER}", "--mode-single",
                        "--page-size-mode", "1", "--exclude-drawing-sheet", "-o", svg_path, board_path],
                       check=True, capture_output=True)
        with open(svg_path) as handle:
            return handle.read()


def crop(svg, box):
    """Point the SVG's view at box and give it a dark background."""
    width, height = box[2] - box[0], box[3] - box[1]
    header = (f'width="{width * PIXELS_PER_MM:.0f}" height="{height * PIXELS_PER_MM:.0f}" '
              f'viewBox="{box[0]:.3f} {box[1]:.3f} {width:.3f} {height:.3f}"')
    svg = SVG_HEADER_PATTERN.sub(header, svg, count=1)
    background = (f'<rect x="{box[0]:.3f}" y="{box[1]:.3f}" width="{width:.3f}" height="{height:.3f}" '
                  f'fill="{BACKGROUND_COLOUR}"/>\n')
    body_start = svg.index(">", svg.index("<svg")) + 1
    return svg[:body_start] + "\n" + background + svg[body_start:]


def highlight(layer, added):
    """The added tracks on this layer and every added via, drawn over KiCad's plot."""
    shapes = []
    for item in added:
        if item["kind"] == "via":
            x, y = item["centre"]
            shapes.append(f'<circle cx="{x:.4f}" cy="{y:.4f}" r="{item["width_mm"] / 2:.4f}"/>')
        elif item["layer"] == layer:
            points = " ".join(f"{x:.4f},{y:.4f}" for x, y in item["points"])
            shapes.append(f'<polyline points="{points}" fill="none" stroke-width="{item["width_mm"]:.4f}"/>')
    return (f'<g fill="{HIGHLIGHT_COLOUR}" stroke="{HIGHLIGHT_COLOUR}" opacity="{HIGHLIGHT_OPACITY}" '
            f'stroke-linecap="round" stroke-linejoin="round">\n' + "\n".join(shapes) + "\n</g>\n")


def pad_highlights(board, layer):
    """The pads on this layer that belong to the nets named by RENDER_PAD_NETS; '' when none are named."""
    nets = {net for net in os.environ.get(PAD_NETS_ENV, "").split(",") if net}
    layer_id = board.GetLayerID(layer)
    boxes = [pad.GetBoundingBox() for pad in board.GetPads() if pad.GetNetname() in nets and pad.IsOnLayer(layer_id)]
    shapes = [f'<rect x="{mm(box.GetLeft()):.4f}" y="{mm(box.GetTop()):.4f}" '
              f'width="{mm(box.GetWidth()):.4f}" height="{mm(box.GetHeight()):.4f}"/>' for box in boxes]
    return f'<g fill="{HIGHLIGHT_COLOUR}">\n' + "\n".join(shapes) + "\n</g>\n" if shapes else ""


def label(layer, box):
    """Layer name in the top-left corner."""
    return (f'<text x="{box[0] + LABEL_SIZE_MM:.3f}" y="{box[1] + 2 * LABEL_SIZE_MM:.3f}" fill="#FFFFFF" '
            f'font-family="sans-serif" font-size="{LABEL_SIZE_MM}">{layer} ({os.environ.get(LABEL_ENV, DEFAULT_LABEL)})</text>\n')


# ---- failing checks ----------------------------------------------------------------------------------------
def failing_checks(grade_path, nets):
    """Each failing check of the grade: its name, value, the added nets it names, and its located markers."""
    with open(grade_path) as handle:
        grade = json.load(handle)
    checks = (grade.get("attempt") or grade).get("checks", [])
    return [{"check": check["name"], "value": check.get("value"), "limit": limit_text(check),
             "summary": detail_summary(check.get("detail")), "nets": nets_named(check["name"], nets),
             "markers": located_markers(check.get("detail"))}
            for check in checks if check.get("passed") is False]


def limit_text(check):
    """The check's bound as text ('>= 1.0 ratio', '<= 0'), or '' when the limit is only in its detail."""
    unit = (" " + check["unit"]) if check.get("unit") else ""
    bounds = [f">= {check['lo']}{unit}" if check.get("lo") is not None else "",
              f"<= {check['hi']}{unit}" if check.get("hi") is not None else ""]
    return ", ".join(bound for bound in bounds if bound)


def detail_summary(detail):
    """A short reading of a detail: the spacing gap against its per-layer minimum, else the detail's first words."""
    if not isinstance(detail, str) or not detail:
        return ""
    gap = MIN_GAP_PATTERN.search(detail)
    required = REQUIRED_GAPS_PATTERN.search(detail)
    if gap and required:
        minimums = ", ".join(f"{layer} {float(value):.3f} mm" for layer, value in LAYER_VALUE_PATTERN.findall(required.group(1)))
        return f"min gap {float(gap.group(1)):.3f} mm; required {minimums}"
    return detail[:SUMMARY_MAX_CHARS] + ("..." if len(detail) > SUMMARY_MAX_CHARS else "")


def nets_named(check_name, nets):
    """The added nets a check's name ends with (the longest match), else both legs of the pair it names."""
    short_names = {net: net.rsplit("/", 1)[-1] for net in nets}
    matches = [net for net, short in short_names.items() if check_name.endswith("_" + short)]
    if matches:
        longest = max(len(short_names[net]) for net in matches)
        return sorted(net for net in matches if len(short_names[net]) == longest)
    pair_label = "_" + check_name.rsplit("_", 1)[-1].lower() + "_"     # "skew_rx2" names PCIE0_RX2_P and _N
    return sorted(net for net, short in short_names.items() if pair_label in "_" + short.lower() + "_")


def located_markers(detail):
    """Every place in a check's detail that records a position: {"p", "layer" or None, "other" segment or None}."""
    found = []
    collect_positions(parse_detail(detail), found)
    if not found and isinstance(detail, str):
        found = [{"p": [float(x), float(y)], "layer": None, "other": None}
                 for x, y in TEXT_POSITION_PATTERN.findall(detail)]
    return merge_close_markers(found)


def parse_detail(detail):
    """The detail as JSON; graders cut long details short, so then every complete innermost {...} record in it."""
    if not isinstance(detail, str):
        return detail
    try:
        return json.loads(detail)
    except ValueError:
        pass
    records = []
    for text in INNERMOST_RECORD_PATTERN.findall(detail):
        try:
            records.append(json.loads(text))
        except ValueError:
            continue
    return records


def collect_positions(node, found):
    """Walk the parsed detail; any object with a two-number "p" is a position."""
    if isinstance(node, list):
        for child in node:
            collect_positions(child, found)
    elif isinstance(node, dict):
        point = node.get("p")
        if isinstance(point, list) and len(point) == 2 and all(isinstance(v, (int, float)) for v in point):
            found.append({"p": point, "layer": node.get("layer"), "other": node.get("other")})
        for child in node.values():
            collect_positions(child, found)


def merge_close_markers(markers):
    """Keep one marker per layer within MARKER_MERGE_MM, so a long violation reads as a few circles."""
    kept = []
    for marker in markers:
        if not any(other["layer"] == marker["layer"] and math.dist(other["p"], marker["p"]) < MARKER_MERGE_MM
                   for other in kept):
            kept.append(marker)
    return kept


def failure_halos(layer, added, failures):
    """A cyan halo, drawn under the yellow highlight, around this layer's added copper of each failing net."""
    failing_nets = {net for failure in failures for net in failure["nets"]}
    shapes = [f'<polyline points="{" ".join(f"{x:.4f},{y:.4f}" for x, y in item["points"])}" fill="none" '
              f'stroke-width="{item["width_mm"] + FAILURE_HALO_EXTRA_MM:.4f}"/>'
              for item in added if item["kind"] == "track" and item["layer"] == layer and item["net"] in failing_nets]
    return (f'<g stroke="{FAILURE_COLOUR}" stroke-linecap="round" stroke-linejoin="round">\n'
            + "\n".join(shapes) + "\n</g>\n")


def failure_markers(layer, failures, box):
    """Circles at the located failures on this layer (or with no layer), and the copper they are measured against."""
    radius_mm = max(MIN_MARKER_RADIUS_MM, MARKER_RADIUS_SHARE * (box[2] - box[0]))
    shapes = []
    for failure in failures:
        for marker in failure["markers"]:
            if marker["layer"] not in (None, layer):
                continue
            x, y = marker["p"]
            shapes.append(f'<circle cx="{x:.4f}" cy="{y:.4f}" r="{radius_mm:.3f}"><title>{failure["check"]}</title></circle>')
            if marker["other"]:
                points = " ".join(f"{px:.4f},{py:.4f}" for px, py in marker["other"])
                shapes.append(f'<polyline points="{points}" stroke-width="{NEIGHBOUR_STROKE_MM}" stroke-dasharray="0.15 0.1"/>')
    return (f'<g fill="none" stroke="{FAILURE_COLOUR}" stroke-width="{MARKER_STROKE_SHARE * radius_mm:.3f}">\n'
            + "\n".join(shapes) + "\n</g>\n")


def safe_name(layer):
    """A file name for a layer, e.g. 'In3.Cu' -> 'In3_Cu'."""
    return re.sub(r"[^A-Za-z0-9]+", "_", layer).strip("_")


def mm(nanometres):
    return round(nanometres / NANOMETRES_PER_MM, 4)


def point_mm(vector):
    return [mm(vector.x), mm(vector.y)]


def angle_deg(centre, point):
    return math.degrees(math.atan2(point[1] - centre[1], point[0] - centre[0]))


if __name__ == "__main__":
    main()
