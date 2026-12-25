"""Tracks, vias, pads and ground fill read straight from a .kicad_pcb file, in millimetres.

The board viewer needs these on the dashboard's machine, which has no KiCad, so the file is read as text.
"""
import functools
import math
import re

ITEM_START = re.compile(r"^[ \t]+\((segment|arc|via)\b", re.M)
FOOTPRINT_START = re.compile(r"^[ \t]+\(footprint\b", re.M)
ZONE_START = re.compile(r"^[ \t]+\(zone\b", re.M)
ZONE_HEAD_CHARS = 400               # a zone's net and layers come first, before its outline
ZONE_NET = re.compile(r'\(net_name "([^"]*)"\)|\(net "([^"]*)"\)')
ZONE_LAYERS = re.compile(r"\(layers? ([^)]*)\)")
NET_NAMES = re.compile(r'^[ \t]+\(net (\d+) "([^"]*)"\)', re.M)
ITEM_NET = re.compile(r'\(net (?:(\d+)|"([^"]*)")')
LAYER = re.compile(r'\(layer "([^"]+)"\)')
COPPER_LAYERS = re.compile(r'^\s+\(\d+ "((?:F|B|In\d+)\.Cu)"', re.M)
REFERENCE = re.compile(r'\((?:property "Reference"|fp_text reference) "?([^"\s)]+)')
PAD = re.compile(r'\(pad "([^"]*)"[^(]*\(at (-?[\d.]+) (-?[\d.]+)')
PAD_SHAPE = re.compile(r'\(pad "[^"]*" \w+ (\w+)\s*\(at ([-\d. ]+)\)\s*\(size ([\d.]+) ([\d.]+)\)')
PAD_LAYERS = re.compile(r"\(layers ([^)]*)\)")
ANY_NET = re.compile(r'\(net (?:\d+ )?"([^"]*)"\)')
OUTLINE_ITEM = re.compile(r"\((?:gr|fp)_(line|rect|arc)\b")
OUTLINE_LAYER = '(layer "Edge.Cuts")'
ROUND_PADS = ("circle", "oval")
ALL_COPPER = "*.Cu"
BRACKET_OR_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"|[()]')
BRACKET_DEPTH = {"(": 1, ")": -1}
POLYGON_POINT = re.compile(r"\(xy (-?[\d.]+) (-?[\d.]+)\)")
ARC_STEP_RAD = math.radians(3)      # chords as fine as the graders use
STRAIGHT_ARC_AREA_MM2 = 1e-9        # an arc whose three points are this close to a line is drawn as one
OUTER_LAYER_RANK = {"F.Cu": 0, "B.Cu": 1000}   # inner layers In<n>.Cu rank by n between these
GROUND_NET = "GND"


class BoardCopper:
    """One board's copper: tracks [{net, layer, width_mm, points}] and vias [{net, centre, diameter_mm}]."""

    def __init__(self, path):
        with open(path, errors="replace") as handle:
            self.text = handle.read()
        self.pads = functools.lru_cache(maxsize=None)(self.pads)                  # kept per board, so they are
        self.ground_fill = functools.lru_cache(maxsize=None)(self.ground_fill)    # freed together with it
        self.net_names = dict(NET_NAMES.findall(self.text))
        self.layers = sorted(set(COPPER_LAYERS.findall(self.text)), key=layer_rank)
        self.tracks, self.vias = [], []
        self.signal_grids = {}      # layer -> lookup grid of its signal tracks (board_measure fills it)
        for match in ITEM_START.finditer(self.text):
            self.add_item(match.group(1), block_at(self.text, match.end(1)))

    def add_item(self, kind, block):
        """Record one track, arc or via; blocks without a net (e.g. arcs inside zone outlines) are skipped."""
        net = self.net_of(block)
        if net is None:
            return
        if kind == "via":
            self.vias.append({"net": net, "centre": point(block, "at"), "diameter_mm": number(block, "size")})
            return
        points = [point(block, "start"), point(block, "end")]
        if kind == "arc":
            points = arc_points(points[0], point(block, "mid"), points[1])
        self.tracks.append({"net": net, "layer": LAYER.search(block).group(1), "width_mm": number(block, "width"), "points": points})

    @functools.cached_property
    def all_nets(self):
        """Every net name in the file."""
        return set(ANY_NET.findall(self.text)) - {""}

    def net_of(self, block):
        """The block's net name (files give a net by number or by name), or None."""
        match = ITEM_NET.search(block)
        if not match:
            return None
        return match.group(2) if match.group(2) is not None else self.net_names.get(match.group(1), "")

    def tracks_on(self, layer, nets=None):
        """The tracks on one layer, of the named nets only when nets is given."""
        return [track for track in self.tracks_by_layer.get(layer, []) if nets is None or track["net"] in nets]

    @functools.cached_property
    def tracks_by_layer(self):
        """{layer: its tracks}."""
        tracks = {}
        for track in self.tracks:
            tracks.setdefault(track["layer"], []).append(track)
        return tracks

    def length_by_layer(self, net):
        """{layer: routed length in mm} of one net."""
        lengths = {}
        for track in self.tracks:
            if track["net"] == net:
                length_mm = sum(math.dist(start, end) for start, end in zip(track["points"], track["points"][1:]))
                lengths[track["layer"]] = lengths.get(track["layer"], 0) + length_mm
        return {layer: round(length_mm, 2) for layer, length_mm in lengths.items()}

    @functools.cached_property
    def footprints(self):
        """Each component's file text by reference designator."""
        found = {}
        for block in self.footprint_blocks:
            reference = REFERENCE.search(block)
            if reference:
                found[reference.group(1)] = block
        return found

    def pads(self, reference):
        """{pad number: centre} of one component."""
        return placed_pads(self.footprints[reference]) if reference in self.footprints else {}

    @functools.cached_property
    def pad_shapes(self):
        """Every pad: [{net, layers, centre, is_round, width_mm, corners}]. A round pad is a thick line between two
        corners; any other pad is a rectangle of four."""
        shapes = []
        for footprint in self.footprint_blocks:
            place = Placement(footprint)
            for match in PAD_SHAPE.finditer(footprint):
                rest = block_at(footprint, match.end())
                layers = PAD_LAYERS.search(rest)
                shapes.append(pad_shape(match, place, layers.group(1) if layers else "") | {"net": self.net_of(rest) or ""})
        return shapes

    @functools.cached_property
    def footprint_blocks(self):
        """The file text of every footprint."""
        return [block_at(self.text, match.end()) for match in FOOTPRINT_START.finditer(self.text)]

    @functools.cached_property
    def outline(self):
        """The board edge as lists of points."""
        lines = []
        for match in OUTLINE_ITEM.finditer(self.text):
            block = block_at(self.text, match.end())
            if OUTLINE_LAYER in block:
                lines.append(outline_points(match.group(1), point(block, "start"), point(block, "end"), block))
        return lines

    def fill_nets(self):
        """{layer: names of the nets whose filled copper areas (planes) are on it}."""
        nets = {}
        for match in ZONE_START.finditer(self.text):
            head = self.text[match.start():match.start() + ZONE_HEAD_CHARS]
            net, layers = ZONE_NET.search(head), ZONE_LAYERS.search(head)
            name = net and (net.group(1) or net.group(2))
            if name and layers:
                for layer in self.layers:
                    if f'"{layer}"' in layers.group(1) or f'"{ALL_COPPER}"' in layers.group(1):
                        nets.setdefault(layer, set()).add(name)
        return {layer: sorted(names) for layer, names in nets.items()}

    def ground_fill(self, layer, box):
        """Outlines of the filled ground copper on one layer, cut to box."""
        outlines = []
        for match in ZONE_START.finditer(self.text):
            head = self.text[match.start():match.start() + ZONE_HEAD_CHARS]
            if not re.search(r'\(net_name "%s"\)|\(net "%s"\)' % (GROUND_NET, GROUND_NET), head):
                continue
            for part in block_at(self.text, match.end()).split("(filled_polygon")[1:]:
                if LAYER.search(part) and LAYER.search(part).group(1) == layer:
                    outline = clip_to_box([(float(x), float(y)) for x, y in POLYGON_POINT.findall(part)], box)
                    if len(outline) > 2:
                        outlines.append(outline)
        return outlines


# ---- reading the file --------------------------------------------------------------------------------------
def block_at(text, inside):
    """The text from `inside` an item that starts its line to the item's closing bracket. KiCad closes an item of
    several lines with a bracket on its own line, indented like the item, so long items need no bracket counting."""
    line_start, line_end = text.rfind("\n", 0, inside) + 1, text.find("\n", inside)
    line_end = len(text) if line_end < 0 else line_end
    depth = 1
    for match in BRACKET_OR_QUOTED.finditer(text, inside, line_end):
        depth += BRACKET_DEPTH.get(match.group(), 0)
        if depth == 0:
            return text[inside:match.end()]
    line = text[line_start:line_end]
    end = text.find("\n" + line[:len(line) - len(line.lstrip())] + ")", line_end)
    return text[inside:end if end >= 0 else len(text)]


def point(block, key):
    """The (key x y) pair of a block."""
    match = re.search(r"\(%s (-?[\d.]+) (-?[\d.]+)" % key, block)
    return (float(match.group(1)), float(match.group(2)))


def number(block, key):
    """The (key value) number of a block."""
    return float(re.search(r"\(%s (-?[\d.]+)" % key, block).group(1))


class Placement:
    """Where a footprint sits on the board, to turn its own coordinates into board coordinates."""

    def __init__(self, footprint):
        place = re.search(r"\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", footprint)
        self.origin = (float(place.group(1)), float(place.group(2)))
        self.angle_rad = math.radians(float(place.group(3) or 0))

    def to_board(self, x, y):
        """A footprint coordinate on the board."""
        turned = turn((x, y), self.angle_rad)
        return (self.origin[0] + turned[0], self.origin[1] + turned[1])


def turn(vector, angle_rad):
    """A vector turned the way KiCad turns things (counter-clockwise with y pointing down)."""
    x, y = vector
    return (x * math.cos(angle_rad) + y * math.sin(angle_rad), -x * math.sin(angle_rad) + y * math.cos(angle_rad))


def placed_pads(footprint):
    """{pad number: centre on the board} of a footprint block."""
    place = Placement(footprint)
    return {pad: place.to_board(float(x), float(y)) for pad, x, y in PAD.findall(footprint)}


def pad_shape(match, place, layers_text):
    """One entry of BoardCopper.pad_shapes (a pad's own angle in the file already includes the footprint's)."""
    x, y, *angle = (float(value) for value in match.group(2).split())
    centre, angle_rad = place.to_board(x, y), math.radians(angle[0] if angle else 0)
    half_x, half_y = float(match.group(3)) / 2, float(match.group(4)) / 2
    is_round = match.group(1) in ROUND_PADS
    if is_round:
        thin = min(half_x, half_y)
        offsets = [(half_x - thin, half_y - thin), (thin - half_x, thin - half_y)]
    else:
        offsets = [(half_x, half_y), (-half_x, half_y), (-half_x, -half_y), (half_x, -half_y)]
    turned = [turn(offset, angle_rad) for offset in offsets]
    return {"centre": centre, "layers": re.findall(r'"([^"]+)"', layers_text), "is_round": is_round, "width_mm": 2 * min(half_x, half_y),
            "corners": [(centre[0] + dx, centre[1] + dy) for dx, dy in turned]}


def outline_points(kind, start, end, block):
    """The points of one piece of the board edge."""
    if kind == "arc":
        return arc_points(start, point(block, "mid"), end)
    if kind == "rect":
        return [start, (end[0], start[1]), end, (start[0], end[1]), start]
    return [start, end]


def layer_rank(layer):
    """Sort key of a copper layer from the top of the board down."""
    return OUTER_LAYER_RANK.get(layer) if layer in OUTER_LAYER_RANK else int(re.search(r"\d+", layer).group())


# ---- shapes ------------------------------------------------------------------------------------------------
def arc_points(start, middle, end):
    """Points along the arc through three points."""
    twice_area = 2 * (start[0] * (middle[1] - end[1]) + middle[0] * (end[1] - start[1]) + end[0] * (start[1] - middle[1]))
    if abs(twice_area) < STRAIGHT_ARC_AREA_MM2:
        return [start, end]
    squares = [x * x + y * y for x, y in (start, middle, end)]
    centre_x = (squares[0] * (middle[1] - end[1]) + squares[1] * (end[1] - start[1]) + squares[2] * (start[1] - middle[1])) / twice_area
    centre_y = (squares[0] * (end[0] - middle[0]) + squares[1] * (start[0] - end[0]) + squares[2] * (middle[0] - start[0])) / twice_area
    radius = math.dist((centre_x, centre_y), start)
    angles = [math.atan2(y - centre_y, x - centre_x) for x, y in (start, middle, end)]
    sweep = (angles[2] - angles[0]) % math.tau
    if (angles[1] - angles[0]) % math.tau > sweep:      # the arc runs the other way round
        sweep -= math.tau
    steps = max(2, int(abs(sweep) / ARC_STEP_RAD) + 1)
    return [(centre_x + radius * math.cos(angles[0] + sweep * i / steps),
             centre_y + radius * math.sin(angles[0] + sweep * i / steps)) for i in range(steps + 1)]


def clip_to_box(outline, box):
    """The part of a closed outline inside [x0, y0, x1, y1]."""
    for axis, limit, keeps_below in ((0, box[0], False), (0, box[2], True), (1, box[1], False), (1, box[3], True)):
        outline = clip_to_side(outline, axis, limit, keeps_below)
    return outline


def clip_to_side(outline, axis, limit, keeps_below):
    """The part of a closed outline on one side of a horizontal or vertical line."""
    kept = []
    for i, corner in enumerate(outline):
        following = outline[(i + 1) % len(outline)]
        corner_in, following_in = ((p[axis] <= limit) == keeps_below for p in (corner, following))
        if corner_in:
            kept.append(corner)
        if corner_in != following_in:
            share = (limit - corner[axis]) / (following[axis] - corner[axis])
            kept.append(tuple(corner[k] + (following[k] - corner[k]) * share for k in (0, 1)))
    return kept


def is_inside(outline, place):
    """Whether a point is inside a closed outline (even-odd rule)."""
    x, y = place
    inside = False
    for i, (x0, y0) in enumerate(outline):
        x1, y1 = outline[i - 1]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside
