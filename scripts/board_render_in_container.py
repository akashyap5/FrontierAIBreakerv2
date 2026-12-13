"""Render the copper a solver added to a KiCad board, one SVG per copper layer, inside the worker image.

  python3 board_render_in_container.py SUBMITTED.kicad_pcb STARTER.kicad_pcb OUT_DIR

Each layer is plotted by KiCad itself (kicad-cli pcb export svg), cropped to the added copper plus a margin, and the
added tracks and vias are drawn over it in a highlight colour. Output is deterministic for a given pair of boards:
KiCad's date stamp is removed and items are written in sorted order. Writes OUT_DIR/render.json describing the
images (or saying that no copper was added).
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


def main():
    """Find the added copper, then plot and highlight each layer it is on."""
    submitted_path, starter_path, out_dir = sys.argv[1:4]
    os.makedirs(out_dir, exist_ok=True)
    submitted = pcbnew.LoadBoard(submitted_path)
    added = added_copper(submitted, pcbnew.LoadBoard(starter_path))
    images = []
    if added:
        box = bounding_box(added)
        for layer in layers_with_tracks(submitted, added):
            images.append(render_layer(submitted_path, submitted, layer, added, box, out_dir))
    info = {"added_tracks": sum(item["kind"] != "via" for item in added),
            "added_vias": sum(item["kind"] == "via" for item in added),
            "nets": sorted({item["net"] for item in added}), "images": images}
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


def render_layer(board_path, board, layer, added, box, out_dir):
    """One layer plotted by KiCad, cropped to box, with the added copper highlighted; returns its record."""
    plotted = plot_layer(board_path, layer)
    svg = crop(KICAD_TITLE_PATTERN.sub("", plotted), box)
    overlay = highlight(layer, added) + label(layer, box)
    svg = svg.replace("</svg>", overlay + "</svg>")
    file_name = f"{safe_name(layer)}.svg"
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


def label(layer, box):
    """Layer name in the top-left corner."""
    return (f'<text x="{box[0] + LABEL_SIZE_MM:.3f}" y="{box[1] + 2 * LABEL_SIZE_MM:.3f}" fill="#FFFFFF" '
            f'font-family="sans-serif" font-size="{LABEL_SIZE_MM}">{layer} (added copper highlighted)</text>\n')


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
