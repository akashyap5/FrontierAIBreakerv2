"""`pcb view`: draw a region of the board (chosen layers, highlighted nets) to a PNG the model can look at."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402
from matplotlib.path import Path  # noqa: E402
from shapely.geometry import box  # noqa: E402

LAYER_COLOURS = {"F.Cu": "#c83434", "In1.Cu": "#7f4bb0", "In2.Cu": "#c27a1d", "In3.Cu": "#2f8f3a",
                 "In4.Cu": "#1d7ec2", "In5.Cu": "#b0466f", "In6.Cu": "#6f7f1d", "B.Cu": "#3450c8"}
HIGHLIGHT_COLOUR = "#ffd400"
HIGHLIGHT_EDGE = "#000000"
ZONE_ALPHA = 0.12
COPPER_ALPHA = 0.55
IMAGE_DPI = 110
IMAGE_INCHES = 10.0               # longer side of the image
PAD_LABEL_MAX_SPAN_MM = 12.0      # pad names are printed only when the view is this small or smaller
PAD_LABEL_SIZE_PT = 5
GRID_STEP_CHOICES_MM = (0.1, 0.25, 0.5, 1, 2, 5, 10)
GRID_LINES_WANTED = 12


def add_view_arguments(parser):
    parser.add_argument("--box", nargs=4, type=float, required=True, metavar=("X0", "Y0", "X1", "Y1"), help="region in mm")
    parser.add_argument("--layers", default="all", help="comma-separated copper layers, or 'all'")
    parser.add_argument("--nets", default="", help="comma-separated nets to highlight")
    parser.add_argument("--zones", action="store_true", help="also shade filled zones (planes and pours)")
    parser.add_argument("--out", default="view.png", help="PNG file to write")


def run_view(board, arguments):
    """Draw the region and say where the image went."""
    layers = board.copper_layers if arguments.layers == "all" else arguments.layers.split(",")
    highlighted = set(filter(None, arguments.nets.split(",")))
    region = box(*arguments.box)
    figure, axes = new_figure(arguments.box)
    if arguments.zones:
        draw_zones(axes, board, layers, region)
    for layer in reversed(layers):   # top layer drawn last, so it sits on top
        draw_layer(axes, board, layer, region, highlighted)
    label_pads(axes, board, region, arguments.box, highlighted, layers)
    finish_axes(axes, arguments.box, layers, highlighted)
    figure.savefig(arguments.out, dpi=IMAGE_DPI)
    print(f"wrote {arguments.out} ({', '.join(layers)}; highlighted: {', '.join(sorted(highlighted)) or 'none'})")


def new_figure(view_box):
    x0, y0, x1, y1 = view_box
    width, height = abs(x1 - x0), abs(y1 - y0)
    scale = IMAGE_INCHES / max(width, height)
    return plt.subplots(figsize=(max(width * scale, 3), max(height * scale, 3)))


def shape_patch(shape, **style):
    """A matplotlib patch for a shapely polygon or multipolygon (holes cut out)."""
    vertices, codes = [], []
    for polygon in getattr(shape, "geoms", [shape]):
        if polygon.geom_type != "Polygon" or polygon.is_empty:
            continue
        for ring in [polygon.exterior, *polygon.interiors]:
            points = list(ring.coords)
            vertices += points
            codes += [Path.MOVETO] + [Path.LINETO] * (len(points) - 2) + [Path.CLOSEPOLY]
    return PathPatch(Path(vertices, codes), **style) if vertices else None


def draw_layer(axes, board, layer, region, highlighted):
    for item in board.nearby(layer, region, 0):
        is_highlighted = item.net in highlighted
        colour = HIGHLIGHT_COLOUR if is_highlighted else LAYER_COLOURS.get(layer, "#888888")
        style = dict(facecolor="none", edgecolor=colour, hatch="///", linewidth=0.6) if item.kind == "keepout" else \
            dict(facecolor=colour, alpha=1.0 if is_highlighted else COPPER_ALPHA,
                 edgecolor=HIGHLIGHT_EDGE if is_highlighted else "none", linewidth=0.3)
        patch = shape_patch(item.shape.intersection(region.buffer(1)), **style)
        if patch is not None:
            axes.add_patch(patch)


def draw_zones(axes, board, layers, region):
    for layer in layers:
        for _net, shape in board.zone_fills.get(layer, []):
            patch = shape_patch(shape.intersection(region), facecolor=LAYER_COLOURS.get(layer, "#888888"),
                                alpha=ZONE_ALPHA, edgecolor="none")
            if patch is not None:
                axes.add_patch(patch)


def label_pads(axes, board, region, view_box, highlighted, layers):
    """Pad names (REF.PIN) on small views, and always on highlighted nets' pads (drawn layers only)."""
    is_small = max(abs(view_box[2] - view_box[0]), abs(view_box[3] - view_box[1])) <= PAD_LABEL_MAX_SPAN_MM
    seen = set()
    for item in board.items:
        if item.kind != "pad" or item.layer not in layers or item.label in seen or not item.shape.intersects(region):
            continue
        if is_small or item.net in highlighted:
            seen.add(item.label)
            centre = item.shape.centroid
            axes.annotate(item.label, (centre.x, centre.y), fontsize=PAD_LABEL_SIZE_PT, ha="center", va="center")


def grid_step(view_box):
    span = max(abs(view_box[2] - view_box[0]), abs(view_box[3] - view_box[1]))
    return next((step for step in GRID_STEP_CHOICES_MM if span / step <= GRID_LINES_WANTED), GRID_STEP_CHOICES_MM[-1])


def finish_axes(axes, view_box, layers, highlighted):
    x0, y0, x1, y1 = view_box
    axes.set_xlim(min(x0, x1), max(x0, x1))
    axes.set_ylim(max(y0, y1), min(y0, y1))          # KiCad's y axis points down
    axes.set_aspect("equal")
    step = grid_step(view_box)
    axes.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(step))
    axes.yaxis.set_major_locator(matplotlib.ticker.MultipleLocator(step))
    axes.grid(True, linewidth=0.3, alpha=0.5)
    axes.tick_params(labelsize=6)
    legend = [matplotlib.patches.Patch(color=LAYER_COLOURS.get(layer, "#888888"), label=layer) for layer in layers]
    if highlighted:
        legend.append(matplotlib.patches.Patch(color=HIGHLIGHT_COLOUR, label="highlighted nets"))
    axes.legend(handles=legend, fontsize=6, loc="upper right", framealpha=0.8)
    axes.set_title(f"x {min(x0, x1)}..{max(x0, x1)} mm, y {min(y0, y1)}..{max(y0, y1)} mm (grid {step} mm)", fontsize=8)
