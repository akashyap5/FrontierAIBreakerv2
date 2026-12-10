"""Signal-integrity checks for a single-board routing task cut from a real open board (open-boards family).

The target nets (one differential pair, or a pair split by AC-coupling capacitors into sections) were blacked out of
the published board; the original routing is the gold answer.  Everything board-specific (nets, sections,
endpoints, copper layer order, plane nets, escapes, limits) is read from ``oracle/task_nets.json``; the measuring
code is the fixed JETSON-PCIE-X4 v2 grader:

  * connectivity: each net is one unbranched copper chain between its two endpoints;
  * differential-pair geometry: coupled fraction and minimum edge gap, measured from both legs;
  * length and intra-pair skew: total copper length of each net (segments + true arc length);
  * impedance: a 2-D field solve (zdiff2d) of the local cross-section at every sample of the route, averaged
    over a moving window; only named connector escapes are exempt;
  * reference-plane support on the refilled board, against the planes the field solve assumes;
  * return vias: each layer-transition via has a nearby ground via on the same layer span.

Every route is measured by physical distance: samples every SAMPLE_STEP_MM of true path length (arcs are true
arcs, never chords), so how the copper is split into pieces cannot change a result.  Nothing is compared to the
original coordinates, so any valid route can pass.  Lengths are in mm.
"""
import json
import math
import os

MM = 1e6
_HERE = os.path.dirname(os.path.abspath(__file__))
TASK_CONFIG_CANDIDATES = [
    os.environ.get("OPEN_BOARD_TASK_CONFIG"),
    os.path.join(_HERE, "..", "..", "task_nets.json"),     # oracle/task_nets.json
    os.path.join(_HERE, "..", "task_nets.json"),
]
TASK_CONFIG_PATH = next(os.path.abspath(path) for path in TASK_CONFIG_CANDIDATES if path and os.path.exists(path))
with open(TASK_CONFIG_PATH, encoding="utf-8") as _handle:
    CONFIG = json.load(_handle)

COPPER_ORDER = CONFIG["copper_order"]
STEM = CONFIG["stem"]


def _endpoint(entry):
    """'J202.16 (F.Cu)' -> ('J202', '16')."""
    reference, number = entry.split()[0].split(".", 1)
    return reference, number


PAIRS = [{"name": section["name"], "kind": section["kind"], "nets": tuple(section["nets"]),
          "endpoints": {net: tuple(_endpoint(entry) for entry in section["endpoints"][net])
                        for net in section["nets"]}}
         for section in CONFIG["sections"]]
TARGET_NETS = tuple(net for pair in PAIRS for net in pair["nets"])
ENDPOINTS = {net: ends for pair in PAIRS for net, ends in pair["endpoints"].items()}


def _limit(name):
    return CONFIG["limits"][name]["value"]


# --- Limits (values and sources in task_nets.json; see REVIEW_RULES.md) ------------------------------------------
POINT_SNAP = 0.002          # numerical coincidence for endpoint merging
COUPLING_CENTRE_SPACING = 0.50   # a sample is coupled when the mate's centreline is within this distance
MIN_COUPLED_FRACTION = _limit("min_coupled_fraction")       # per section kind
MIN_EDGE_GAP = _limit("min_edge_gap_mm")
MAX_SKEW = _limit("max_skew_mm")
MAX_LENGTH = _limit("max_length_mm")                        # per section kind
REFERENCE_MAX_GAP = _limit("reference_max_gap_mm")          # per section kind
RETURN_VIA_MAX_DISTANCE = _limit("return_via_max_distance_mm")
ZDIFF_NOMINAL = _limit("zdiff_nominal_ohm")
ZDIFF_TOLERANCE = _limit("zdiff_tolerance_fraction")
ZDIFF_TOLERANCE_OHM = ZDIFF_NOMINAL * ZDIFF_TOLERANCE   # max |Zdiff - nominal| in ohm

# --- Measurement conventions -----------------------------------------------------------------------------------------
SAMPLE_STEP_MM = 0.05          # every route is sampled at this fixed step of true path length
# Named connector escapes are exempt from the impedance check: from a pad of an ESCAPE_REFERENCES part along the
# route to its first layer change, at most ESCAPE_CAP_MM; a section whose kind is in WHOLLY_ESCAPE_KINDS is
# exempt as a whole (it is itself capped by MAX_LENGTH).
ESCAPE_CAP_MM = _limit("escape_cap_mm")
ESCAPE_REFERENCES = tuple(CONFIG["escape_references"])
WHOLLY_ESCAPE_KINDS = tuple(CONFIG.get("wholly_escape_kinds", []))
# Impedance is the field-solved Zdiff of the local cross-section at every sample, averaged over a moving window of
# this route length (what a TDR with a 35 ps edge resolves: 35 ps x ~0.15 mm/ps / 2 ~ 2.6 mm).
IMPEDANCE_WINDOW_MM = 2.50
MATE_SEARCH_RADIUS_MM = 2.0    # beyond this centre spacing the legs are treated as uncoupled
GAP_GRID_MIN_MM = 0.04         # field-solve gap table: geometric grid between these edge gaps
GAP_GRID_MAX_MM = 2.00         # wider gaps are solved at this value (coupling is negligible there)
GAP_GRID_RATIO = 1.15
WIDTH_DECIMALS = 3             # widths are solved to 1 um
PLANE_NETS = tuple(CONFIG["plane_nets"])   # ground nets whose fill counts as reference plane / return via
PLANE_PROBES_ACROSS = 5        # probes across the conductor width: both edges, centre and quarter points
ANTIPAD_TOLERANCE_MM = 0.005   # the board's max_error: arc approximation of the fill around a via
ARC_SEGMENTS = 24              # chords per arc in the connectivity graph (topology only; never for measurement)
TWO_PI = 2.0 * math.pi


def mm(value):
    return value / MM


def point(vector):
    return (vector.x / MM, vector.y / MM)


def layer_name(board, layer_id):
    return board.GetLayerName(layer_id)


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def point_segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def point_in_polygon(p, polygon):
    inside = False
    x, y = p
    for i, (x0, y0) in enumerate(polygon):
        x1, y1 = polygon[(i + 1) % len(polygon)]
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def first_copper_layer(pad, board=None):
    board = board or pad.GetBoard()
    for layer_id in pad.GetLayerSet().Seq():
        if board.GetLayerName(layer_id) in COPPER_ORDER:
            return layer_id
    return None


# --- Arcs as true arcs ---------------------------------------------------------------------------------------------

def arc_geometry(start, mid, end):
    """(centre, radius, start_angle, signed sweep) of the circle through an arc's three stored points, or None."""
    d = 2.0 * (start[0] * (mid[1] - end[1]) + mid[0] * (end[1] - start[1]) + end[0] * (start[1] - mid[1]))
    if abs(d) < 1e-12:
        return None
    s2 = start[0] ** 2 + start[1] ** 2
    m2 = mid[0] ** 2 + mid[1] ** 2
    e2 = end[0] ** 2 + end[1] ** 2
    centre = ((s2 * (mid[1] - end[1]) + m2 * (end[1] - start[1]) + e2 * (start[1] - mid[1])) / d,
              (s2 * (end[0] - mid[0]) + m2 * (start[0] - end[0]) + e2 * (mid[0] - start[0])) / d)
    radius = dist(centre, start)
    start_angle = math.atan2(start[1] - centre[1], start[0] - centre[0])
    mid_angle = math.atan2(mid[1] - centre[1], mid[0] - centre[0])
    end_angle = math.atan2(end[1] - centre[1], end[0] - centre[0])
    sweep = (end_angle - start_angle) % TWO_PI
    if (mid_angle - start_angle) % TWO_PI > sweep:
        sweep -= TWO_PI
    return centre, radius, start_angle, sweep


def arc_point(centre, radius, angle):
    return (centre[0] + radius * math.cos(angle), centre[1] + radius * math.sin(angle))


def angle_within_sweep(angle, start_angle, sweep):
    """True when a polar angle lies on the arc from start_angle over the signed sweep."""
    if sweep >= 0:
        return (angle - start_angle) % TWO_PI <= sweep
    return (start_angle - angle) % TWO_PI <= -sweep


def primitive_distance(q, primitive):
    """Exact distance from a point to a primitive's centreline (segment or true arc)."""
    if primitive["kind"] == "segment":
        return point_segment_distance(q, primitive["start"], primitive["end"])
    centre = primitive["centre"]
    angle = math.atan2(q[1] - centre[1], q[0] - centre[0])
    if angle_within_sweep(angle, primitive["start_angle"], primitive["sweep"]):
        return abs(dist(q, centre) - primitive["radius"])
    return min(dist(q, primitive["start"]), dist(q, primitive["end"]))


def net_primitives(board, net_name):
    """Every track segment and arc of a net as true geometry; arcs keep centre, radius and sweep."""
    primitives = []
    for item in board.GetTracks():
        if item.GetNetname() != net_name or item.GetClass() == "PCB_VIA":
            continue
        base = {"layer": layer_name(board, item.GetLayer()), "width": mm(item.GetWidth()),
                "start": point(item.GetStart()), "end": point(item.GetEnd())}
        geometry = arc_geometry(base["start"], point(item.GetMid()), base["end"]) \
            if item.GetClass() == "PCB_ARC" else None
        if geometry is None:
            base.update(kind="segment", length=dist(base["start"], base["end"]))
        else:
            centre, radius, start_angle, sweep = geometry
            base.update(kind="arc", centre=centre, radius=radius, start_angle=start_angle, sweep=sweep,
                        length=radius * abs(sweep))
        if base["length"] > 1e-7:
            primitives.append(base)
    return primitives


def copper_length(primitives):
    """Total copper length of a net: straight segments plus true arc length (vias are not counted)."""
    return sum(primitive["length"] for primitive in primitives)


# --- Stack-up and reference layers -----------------------------------------------------------------------------------

def read_stackup_block(board_path):
    """The (stackup ...) s-expression of a board, parsed without parsing the whole 36 MB file."""
    import eelib
    with open(board_path, encoding="utf-8") as handle:
        text = handle.read()
    start = text.index("(stackup")
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return eelib.sexpr(text[start:index + 1])
    raise ValueError("unbalanced stack-up block")


def stackup_heights(board_path):
    """Top-of-copper heights from the board's own stack-up, dielectric epsilon_r, copper thickness."""
    stackup = read_stackup_block(board_path)
    heights, dielectric, copper_thickness = {}, {}, {}
    z = 0.0
    for entry in stackup[1:]:
        if not isinstance(entry, list) or not entry:
            continue
        if entry[0] == "layer" and len(entry) > 1 and entry[1] in COPPER_ORDER:
            heights[entry[1]] = z
            copper_thickness[entry[1]] = 0.035
            for child in entry[2:]:
                if isinstance(child, list) and len(child) > 1 and child[0] == "thickness":
                    copper_thickness[entry[1]] = float(child[1])
                    z += float(child[1])
        elif entry[0] == "layer" and len(entry) > 1 and str(entry[1]).startswith("dielectric"):
            # One dielectric entry may hold several sublayers (two prepreg plies): their thicknesses add up
            # and the effective permittivity is the thickness-weighted mean.
            thickness = weighted = ply = 0.0
            for child in entry[2:]:
                if not isinstance(child, list) or len(child) < 2:
                    continue
                if child[0] == "thickness":
                    ply = float(child[1])
                    thickness += ply
                elif child[0] == "epsilon_r":
                    weighted += ply * float(child[1])
            if thickness > 0:
                dielectric[(round(z, 6), round(z + thickness, 6))] = weighted / thickness if weighted else 4.3
            z += thickness
    return heights, dielectric, copper_thickness


def reference_layers(layer):
    """The planes the impedance solve assumes for a routing layer: its adjacent copper layers in the stack.

    An outer layer is a microstrip over its one neighbour; an inner layer is a stripline between both
    neighbours. The reference-plane check requires GND fill on exactly these layers.
    """
    index = COPPER_ORDER.index(layer)
    return tuple(COPPER_ORDER[i] for i in (index - 1, index + 1) if 0 <= i < len(COPPER_ORDER))


# --- Connectivity graph (topology; arcs are chords here but carry their true arc for measurement) ------------------

class NetGraph:
    """Electrical graph of one net, with vias as single multi-layer nodes."""

    def __init__(self):
        self.nodes = []     # dict(layers:set, p:(x,y), label, terminal, poly, radius)
        self.edges = []     # (a, b, length_mm, kind, payload)

    def add_node(self, layers, p, label="", terminal=False, poly=None, radius=0.0):
        self.nodes.append({"layers": set(layers), "p": p, "label": label,
                           "terminal": terminal, "poly": poly, "radius": radius})
        return len(self.nodes) - 1

    def degrees(self):
        degree = [0] * len(self.nodes)
        for a, b, _, _, _ in self.edges:
            degree[a] += 1
            degree[b] += 1
        return degree

    def normalise(self):
        """Merge coincident plain points, drop zero-length and isolated non-terminal nodes."""
        parent = list(range(len(self.nodes)))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        plain = [i for i, n in enumerate(self.nodes) if not n["terminal"] and n["radius"] == 0]
        grid = {}
        for i in plain:
            n = self.nodes[i]
            key = (round(n["p"][0] / POINT_SNAP), round(n["p"][1] / POINT_SNAP))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j in grid.get((key[0] + dx, key[1] + dy), []):
                        if self.nodes[j]["layers"] & n["layers"] and dist(self.nodes[j]["p"], n["p"]) <= POINT_SNAP:
                            union(i, j)
            grid.setdefault(key, []).append(i)
        if any(find(i) != i for i in range(len(self.nodes))):
            mapping = {}
            new_nodes = []
            for i, n in enumerate(self.nodes):
                root = find(i)
                if root not in mapping:
                    mapping[root] = len(new_nodes)
                    new_nodes.append({"layers": set(n["layers"]), "p": n["p"], "label": n["label"],
                                      "terminal": n["terminal"], "poly": n["poly"], "radius": n["radius"]})
                else:
                    target = new_nodes[mapping[root]]
                    target["layers"] |= n["layers"]
                    if n["terminal"]:
                        target["terminal"] = True
                        target["label"] = n["label"]
                        target["poly"] = n["poly"]
                        target["p"] = n["p"]
                    target["radius"] = max(target["radius"], n["radius"])
            new_edges = []
            for a, b, length, kind, payload in self.edges:
                a, b = mapping[find(a)], mapping[find(b)]
                if a != b:
                    new_edges.append((a, b, length, kind, payload))
            self.nodes, self.edges = new_nodes, new_edges
        self.edges = [e for e in self.edges if e[0] != e[1]]
        used = set()
        for a, b, _, _, _ in self.edges:
            used.add(a)
            used.add(b)
        keep = [i for i, n in enumerate(self.nodes) if i in used or n["terminal"]]
        if len(keep) != len(self.nodes):
            remap = {old: new for new, old in enumerate(keep)}
            self.nodes = [self.nodes[i] for i in keep]
            self.edges = [(remap[a], remap[b], l, k, p) for a, b, l, k, p in self.edges]


def pad_polygon(pad, layer_id):
    poly = pad.GetEffectivePolygon(layer_id)
    if poly.OutlineCount() < 1:
        return None
    outline = poly.Outline(0)
    return [(outline.CPoint(i).x / MM, outline.CPoint(i).y / MM) for i in range(outline.PointCount())]


def find_pad(board, reference, number):
    for footprint in board.GetFootprints():
        if footprint.GetReference() == reference:
            for pad in footprint.Pads():
                if pad.GetNumber() == number:
                    return pad
    return None


def graph_pieces(primitives):
    """(layer, start, end, width, arc) pieces for the graph; an arc becomes chords that keep its true sub-arc."""
    pieces = []
    for primitive in primitives:
        if primitive["kind"] == "segment":
            pieces.append((primitive["layer"], primitive["start"], primitive["end"], primitive["width"], None))
            continue
        centre, radius = primitive["centre"], primitive["radius"]
        angles = [primitive["start_angle"] + primitive["sweep"] * i / ARC_SEGMENTS for i in range(ARC_SEGMENTS + 1)]
        points = [arc_point(centre, radius, angle) for angle in angles]
        points[0], points[-1] = primitive["start"], primitive["end"]
        for i in range(ARC_SEGMENTS):
            pieces.append((primitive["layer"], points[i], points[i + 1], primitive["width"],
                           (centre, radius, angles[i], angles[i + 1])))
    return pieces


def net_vias(board, net_name):
    vias = []
    for item in board.GetTracks():
        if item.GetClass() == "PCB_VIA" and item.GetNetname() == net_name:
            top = layer_name(board, item.TopLayer())
            bottom = layer_name(board, item.BottomLayer())
            width = item.GetWidth(item.TopLayer()) / MM
            if width <= 0:
                width = 0.45
            vias.append({"p": point(item.GetPosition()), "top": top, "bottom": bottom,
                         "radius": width / 2, "drill": item.GetDrillValue() / MM})
    return vias


def via_span(via):
    if via["top"] not in COPPER_ORDER or via["bottom"] not in COPPER_ORDER:
        return []
    lo, hi = sorted((COPPER_ORDER.index(via["top"]), COPPER_ORDER.index(via["bottom"])))
    return COPPER_ORDER[lo:hi + 1]


def connect_vias_to_pads(graph, terminals):
    """A via whose copper overlaps an endpoint pad on a shared layer touches it (via-in-pad, or a via on the pad
    edge): join them with a zero-length contact edge, so a route that leaves a BGA ball through a via in its pad
    is connected without any track."""
    for via_index, via in enumerate(graph.nodes):
        if via["terminal"] or via["radius"] <= 0:
            continue
        for pad_index in terminals:
            pad = graph.nodes[pad_index]
            if not via["layers"] & pad["layers"] or pad["poly"] is None:
                continue
            polygon = pad["poly"]
            edge_distance = min(point_segment_distance(via["p"], polygon[k], polygon[(k + 1) % len(polygon)])
                                for k in range(len(polygon)))
            if point_in_polygon(via["p"], polygon) or edge_distance <= via["radius"]:
                graph.edges.append((pad_index, via_index, 0.0, "pad_contact", None))


def build_graph(board, net_name, primitives):
    graph = NetGraph()
    terminals = []
    for reference, number in ENDPOINTS[net_name]:
        pad = find_pad(board, reference, number)
        if pad is None:
            continue
        layer_id = first_copper_layer(pad, board)
        if layer_id is None:
            continue
        terminals.append(graph.add_node([layer_name(board, layer_id)], point(pad.GetPosition()),
                                        "pad %s.%s" % (reference, number), terminal=True,
                                        poly=pad_polygon(pad, layer_id)))
    for via in net_vias(board, net_name):
        graph.add_node(via_span(via), via["p"], "via", radius=via["radius"])
    connect_vias_to_pads(graph, terminals)
    pieces = graph_pieces(primitives)

    split_points = {}
    for layer, start, end, width, _ in pieces:
        split_points.setdefault(layer, set()).update((start, end))
    for node in graph.nodes:
        for layer in node["layers"]:
            split_points.setdefault(layer, set()).add(node["p"])

    def endpoint_node(layer, p, width):
        best, best_distance = None, None
        for i, node in enumerate(graph.nodes):
            if layer not in node["layers"]:
                continue
            d = dist(p, node["p"])
            if node["poly"] is not None:
                reach = width / 2 + 0.02
                if point_in_polygon(p, node["poly"]) or min(
                        point_segment_distance(p, node["poly"][k], node["poly"][(k + 1) % len(node["poly"])])
                        for k in range(len(node["poly"]))) <= reach:
                    if best is None or d < best_distance:
                        best, best_distance = i, d
            elif node["radius"] > 0:
                if d <= node["radius"] + width / 2 - 0.002:
                    if best is None or d < best_distance:
                        best, best_distance = i, d
        if best is not None:
            return best
        key = (round(p[0], 3), round(p[1], 3))
        for i, node in enumerate(graph.nodes):
            if layer in node["layers"] and not node["terminal"] and node["radius"] == 0 \
                    and (round(node["p"][0], 3), round(node["p"][1], 3)) == key:
                return i
        return graph.add_node([layer], p)

    for layer, start, end, width, arc in pieces:
        length = dist(start, end)
        cuts = [0.0, length]
        for q in split_points.get(layer, ()):
            if point_segment_distance(q, start, end) <= POINT_SNAP:
                t = ((q[0] - start[0]) * (end[0] - start[0]) + (q[1] - start[1]) * (end[1] - start[1])) / length
                if POINT_SNAP < t < length - POINT_SNAP:
                    cuts.append(t)
        cuts = sorted(set(round(c, 6) for c in cuts))
        for a, b in zip(cuts, cuts[1:]):
            f0, f1 = a / length, b / length
            p0 = (start[0] + (end[0] - start[0]) * f0, start[1] + (end[1] - start[1]) * f0)
            p1 = (start[0] + (end[0] - start[0]) * f1, start[1] + (end[1] - start[1]) * f1)
            sub_arc = None
            if arc is not None:
                centre, radius, angle0, angle1 = arc
                sub_arc = (centre, radius, angle0 + (angle1 - angle0) * f0, angle0 + (angle1 - angle0) * f1)
            na, nb = endpoint_node(layer, p0, width), endpoint_node(layer, p1, width)
            if na != nb:
                graph.edges.append((na, nb, dist(p0, p1), "track", (layer, p0, p1, width, sub_arc)))
    graph.normalise()
    return graph, terminals


def longest_path_report(graph, terminals):
    """Check for one unbranched chain between the two required terminals; return its ordered pieces."""
    if len(terminals) != 2:
        return {"ok": False, "detail": "expected 2 endpoint pads, found %d" % len(terminals)}
    degree = graph.degrees()
    problems = []
    for i in terminals:
        if degree[i] == 0:
            problems.append("%s unconnected" % graph.nodes[i]["label"])
        elif degree[i] != 1:
            problems.append("%s has %d copper connections" % (graph.nodes[i]["label"], degree[i]))
    for i, node in enumerate(graph.nodes):
        if i in terminals or degree[i] == 0:
            continue
        if degree[i] != 2:
            problems.append("%s at (%.4f, %.4f) has degree %d (branch or stub)"
                            % (node["label"] or "junction", node["p"][0], node["p"][1], degree[i]))
    if problems:
        return {"ok": False, "detail": "; ".join(problems[:6])}
    seen = set()
    current, previous = terminals[0], None
    ordered = []
    while current != terminals[1]:
        nxt = None
        for edge_index, (a, b, edge_len, kind, payload) in enumerate(graph.edges):
            if edge_index == previous or current not in (a, b):
                continue
            if edge_index in seen:
                return {"ok": False, "detail": "loop in copper"}
            nxt = (edge_index, b if current == a else a)
            break
        if nxt is None:
            return {"ok": False, "detail": "broken chain at %s" % (graph.nodes[current]["label"] or "junction")}
        edge_index, following = nxt
        a, b, edge_len, kind, payload = graph.edges[edge_index]
        seen.add(edge_index)
        if kind == "track":
            layer, start, end, width, arc = payload
            here = graph.nodes[current]["p"]
            if dist(here, start) <= dist(here, end):
                ordered.append((layer, start, end, width, arc))
            else:
                reverse_arc = None if arc is None else (arc[0], arc[1], arc[3], arc[2])
                ordered.append((layer, end, start, width, reverse_arc))
        current = following
        previous = edge_index
    if len(seen) != len(graph.edges):
        return {"ok": False, "detail": "extra disconnected copper on the net"}
    return {"ok": True, "ordered": ordered, "detail": ""}


def route_pieces(board, net_name):
    """Ordered route of one net (pad to pad) plus its connectivity report and total copper length.

    The reported length is the net's total copper length (segments + true arc length), which is what KiCad
    reports for a point-to-point net; fan-out pieces that sit inside a pad still count.
    """
    primitives = net_primitives(board, net_name)
    graph, terminals = build_graph(board, net_name, primitives)
    report = longest_path_report(graph, terminals)
    report["length"] = copper_length(primitives)
    report["primitives"] = primitives
    return (report["ordered"] if report["ok"] else []), report


# --- Sampling by physical distance --------------------------------------------------------------------------------

def piece_length(piece):
    layer, start, end, width, arc = piece
    if arc is None:
        return dist(start, end)
    return arc[1] * abs(arc[3] - arc[2])


def piece_point(piece, offset):
    """Position and unit tangent at a path offset along an ordered piece (true arc for arc pieces)."""
    layer, start, end, width, arc = piece
    length = piece_length(piece)
    fraction = 0.0 if length <= 0 else offset / length
    if arc is None:
        dx, dy = end[0] - start[0], end[1] - start[1]
        norm = math.hypot(dx, dy) or 1.0
        return (start[0] + dx * fraction, start[1] + dy * fraction), (dx / norm, dy / norm)
    centre, radius, angle0, angle1 = arc
    angle = angle0 + (angle1 - angle0) * fraction
    sign = 1.0 if angle1 >= angle0 else -1.0
    return arc_point(centre, radius, angle), (-sign * math.sin(angle), sign * math.cos(angle))


def route_samples(ordered_pieces, step=SAMPLE_STEP_MM):
    """Samples every `step` mm of true path length along an ordered route, however the copper is split.

    Each sample carries its route offset `d` from the first terminal, layer, position, tangent, width and the
    length it stands for (`weight`, = step except for the last one).
    """
    samples = []
    travelled = 0.0
    next_offset = step / 2.0
    for piece in ordered_pieces:
        length = piece_length(piece)
        while next_offset < travelled + length:
            position, tangent = piece_point(piece, next_offset - travelled)
            samples.append({"d": next_offset, "layer": piece[0], "p": position, "dir": tangent,
                            "width": piece[3], "weight": step})
            next_offset += step
        travelled += length
    if samples:
        samples[-1]["weight"] = travelled - (samples[-1]["d"] - step / 2.0)
    return samples, travelled


# --- Pair geometry: coupling and gap, both directions -----------------------------------------------------------

class MateIndex:
    """Nearest-centreline lookup into one net's copper (true segments and arcs), per layer."""

    CELL_MM = 0.5

    def __init__(self, primitives):
        self.primitives = primitives
        self.grid = {}
        for index, primitive in enumerate(primitives):
            xs, ys = self._extent(primitive)
            for x in range(int(math.floor(xs[0] / self.CELL_MM)), int(math.floor(xs[1] / self.CELL_MM)) + 1):
                for y in range(int(math.floor(ys[0] / self.CELL_MM)), int(math.floor(ys[1] / self.CELL_MM)) + 1):
                    self.grid.setdefault((primitive["layer"], x, y), []).append(index)

    @staticmethod
    def _extent(primitive):
        if primitive["kind"] == "segment":
            points = [primitive["start"], primitive["end"]]
        else:
            points = [arc_point(primitive["centre"], primitive["radius"],
                                primitive["start_angle"] + primitive["sweep"] * i / 16) for i in range(17)]
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return (min(xs), max(xs)), (min(ys), max(ys))

    def nearest(self, layer, q, radius=MATE_SEARCH_RADIUS_MM):
        """(centre spacing, mate width) to the closest mate copper on the layer within radius, or None."""
        reach = int(math.ceil(radius / self.CELL_MM))
        cx, cy = int(math.floor(q[0] / self.CELL_MM)), int(math.floor(q[1] / self.CELL_MM))
        candidates = set()
        for x in range(cx - reach, cx + reach + 1):
            for y in range(cy - reach, cy + reach + 1):
                candidates.update(self.grid.get((layer, x, y), ()))
        best = None
        for index in candidates:
            primitive = self.primitives[index]
            spacing = primitive_distance(q, primitive)
            if spacing <= radius and (best is None or spacing < best[0]):
                best = (spacing, primitive["width"])
        return best


def leg_profile(samples, mate_index):
    """Per-sample centre spacing to the mate (None when the mate is not within reach on the same layer)."""
    profile = []
    for sample in samples:
        nearest = mate_index.nearest(sample["layer"], sample["p"])
        row = dict(sample)
        row["centre"] = None if nearest is None else nearest[0]
        row["mate_width"] = None if nearest is None else nearest[1]
        row["edge_gap"] = None if nearest is None else nearest[0] - (sample["width"] + nearest[1]) / 2.0
        profile.append(row)
    return profile


def coupled_fraction(profile):
    total = sum(row["weight"] for row in profile)
    coupled = sum(row["weight"] for row in profile
                  if row["centre"] is not None and row["centre"] <= COUPLING_CENTRE_SPACING)
    return coupled / total if total else 0.0


def pair_geometry(profiles):
    """Coupled fraction (worse leg) and minimum coupled edge gap, measured from both legs."""
    fractions = {net: coupled_fraction(profile) for net, profile in profiles.items()}
    gaps = [row["edge_gap"] for profile in profiles.values() for row in profile
            if row["centre"] is not None and row["centre"] <= COUPLING_CENTRE_SPACING]
    worst_net = min(fractions, key=fractions.get)
    return {"coupled_fraction": fractions[worst_net], "coupled_fraction_by_leg": fractions,
            "worst_leg": worst_net, "min_edge_gap_coupled": min(gaps) if gaps else None}


# --- Impedance: field solve of every sample's cross-section -------------------------------------------------------

class FieldSolver:
    """Zdiff of an edge-coupled pair on a routing layer, from a 2-D field solve of the board's own stack-up.

    The pair sits between the planes on its adjacent copper layers (see reference_layers). Solves are tabulated
    on a geometric gap grid per (layer, width) and interpolated in log(gap); grid points are solved on demand.
    """

    def __init__(self, board_path, zdiff2d_path=None):
        import importlib.util
        if zdiff2d_path is None:
            zdiff2d_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zdiff2d.py")
        spec = importlib.util.spec_from_file_location("zdiff2d_solver", zdiff2d_path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.heights, self.dielectric, self.copper_thickness = stackup_heights(board_path)
        self.grid = [GAP_GRID_MIN_MM]
        while self.grid[-1] < GAP_GRID_MAX_MM:
            self.grid.append(min(GAP_GRID_MAX_MM, self.grid[-1] * GAP_GRID_RATIO))
        self.cache = {}
        self.layer_setup = {}

    def setup(self, layer):
        """(structure, thickness, below, above, epsilon_r) for a routing layer (None if no plane below/above)."""
        if layer in self.layer_setup:
            return self.layer_setup[layer]
        order = [name for name in COPPER_ORDER if name in self.heights]
        index = order.index(layer)
        own_t = self.copper_thickness.get(layer, 0.035)
        below = (self.heights[order[index + 1]] - (self.heights[layer] + own_t)) if index + 1 < len(order) else 0.0
        above = (self.heights[layer] - (self.heights[order[index - 1]]
                                        + self.copper_thickness.get(order[index - 1], 0.035))) if index > 0 else 0.0
        z_layer = self.heights[layer]
        below_materials = [(z0, value) for (z0, z1), value in self.dielectric.items() if z0 >= z_layer - 1e-6]
        above_materials = [(z1, value) for (z0, z1), value in self.dielectric.items() if z1 <= z_layer + 1e-6]
        epsilon = 4.3
        if below_materials:
            epsilon = min(below_materials)[1]
        elif above_materials:
            epsilon = max(above_materials)[1]
        if below <= 0 < above:
            below, above = above, 0.0          # bottom microstrip, mirrored
        if below <= 0:
            result = None
        else:
            structure = self.module.STRUCTURE_MICROSTRIP if above <= 1e-9 else self.module.STRUCTURE_STRIPLINE
            result = (structure, own_t, below, above, epsilon)
        self.layer_setup[layer] = result
        return result

    def grid_zdiff(self, layer, width, grid_index):
        key = (layer, width, grid_index)
        if key not in self.cache:
            structure, thickness, below, above, epsilon = self.setup(layer)
            section = self.module.build_cross_section(width, self.grid[grid_index] / 2.0, thickness, below,
                                                      above, structure)
            odd = self.module.solve_mode(section, epsilon, structure, is_odd_mode=True, grid_refinement=1.0)
            self.cache[key] = 2.0 * odd["z_ohm"]
        return self.cache[key]

    def zdiff(self, layer, width, gap):
        """Differential impedance (ohm) of the local cross-section; None on a layer without a reference."""
        if self.setup(layer) is None:
            return None
        width = round(width, WIDTH_DECIMALS)
        gap = min(max(gap, self.grid[0]), self.grid[-1])
        upper = next(i for i, value in enumerate(self.grid) if value >= gap)
        if upper == 0 or self.grid[upper] == gap:
            return self.grid_zdiff(layer, width, upper)
        lower = upper - 1
        fraction = (math.log(gap) - math.log(self.grid[lower])) / (math.log(self.grid[upper]) - math.log(self.grid[lower]))
        z_lower = self.grid_zdiff(layer, width, lower)
        z_upper = self.grid_zdiff(layer, width, upper)
        return z_lower + (z_upper - z_lower) * fraction

    def describe(self, layer):
        setup = self.setup(layer)
        if setup is None:
            return None
        structure, thickness, below, above, epsilon = setup
        return {"structure": structure, "copper_mm": thickness, "dielectric_below_mm": round(below, 4),
                "dielectric_above_mm": round(above, 4), "epsilon_r": round(epsilon, 4),
                "reference_layers": list(reference_layers(layer))}


def is_escape_terminal(reference, kind):
    """A pad of a named connector starts an escape; on a wholly-escape section every terminal does."""
    return reference in ESCAPE_REFERENCES or kind in WHOLLY_ESCAPE_KINDS


def escape_mask(profile, total_length, kind, terminal_references):
    """True for samples inside a named connector escape.

    From an escape pad the escape runs along the route to the first layer change, at most ESCAPE_CAP_MM.
    """
    mask = [False] * len(profile)
    if not profile:
        return mask
    if is_escape_terminal(terminal_references[0], kind):
        for i, row in enumerate(profile):
            if row["d"] > ESCAPE_CAP_MM or row["layer"] != profile[0]["layer"]:
                break
            mask[i] = True
    if is_escape_terminal(terminal_references[1], kind):
        for i in range(len(profile) - 1, -1, -1):
            row = profile[i]
            if total_length - row["d"] > ESCAPE_CAP_MM or row["layer"] != profile[-1]["layer"]:
                break
            mask[i] = True
    return mask


def sample_impedance(solver, row):
    """Zdiff at one sample: coupled cross-section with the mate, or the uncoupled limit (widest gap)."""
    if row["centre"] is None:
        return solver.zdiff(row["layer"], row["width"], GAP_GRID_MAX_MM)
    width = (row["width"] + row["mate_width"]) / 2.0
    return solver.zdiff(row["layer"], width, row["edge_gap"])


def windowed_deviation(offsets, impedances, window_mm=IMPEDANCE_WINDOW_MM, step=SAMPLE_STEP_MM):
    """Worst |mean Zdiff - nominal| over moving windows of window_mm of contiguous graded route.

    Runs of graded samples are split wherever an escape (or a missing solve) interrupts them; a run shorter than
    the window is averaged as a whole. Returns (worst deviation, offset of its window centre, window mean).
    """
    runs, current = [], []
    for offset, impedance in zip(offsets, impedances):
        if current and offset - current[-1][0] > 1.5 * step:
            runs.append(current)
            current = []
        current.append((offset, impedance))
    if current:
        runs.append(current)
    count = max(1, int(round(window_mm / step)))
    worst = (None, None, None)
    for run in runs:
        values = [impedance for _, impedance in run]
        size = min(count, len(values))
        running = sum(values[:size])
        for start in range(0, len(values) - size + 1):
            if start:
                running += values[start + size - 1] - values[start - 1]
            mean = running / size
            deviation = abs(mean - ZDIFF_NOMINAL)
            if worst[0] is None or deviation > worst[0]:
                worst = (deviation, run[start + size // 2][0], mean)
    return worst


def impedance_report(solver, pair, profiles, total_lengths):
    """Sustained Zdiff deviation of a section, from both legs, escapes excluded."""
    legs = {}
    for net, profile in profiles.items():
        references = [reference for reference, _ in ENDPOINTS[net]]
        mask = escape_mask(profile, total_lengths[net], pair["kind"], references)
        offsets, impedances, raw = [], [], []
        for row, is_escape in zip(profile, mask):
            if is_escape:
                continue
            impedance = sample_impedance(solver, row)
            if impedance is None:
                continue
            offsets.append(row["d"])
            impedances.append(impedance)
            raw.append(impedance)
        deviation, at, mean = windowed_deviation(offsets, impedances)
        legs[net] = {"graded_mm": round(len(offsets) * SAMPLE_STEP_MM, 3),
                     "exempt_escape_mm": round(sum(mask) * SAMPLE_STEP_MM, 3),
                     "worst_window_deviation_ohm": None if deviation is None else round(deviation, 4),
                     "worst_window_mean_zdiff_ohm": None if mean is None else round(mean, 3),
                     "worst_window_centre_d_mm": None if at is None else round(at, 3),
                     "worst_sample_zdiff_ohm": None if not raw else round(
                         max(raw, key=lambda value: abs(value - ZDIFF_NOMINAL)), 3)}
    graded = [leg for leg in legs.values() if leg["worst_window_deviation_ohm"] is not None]
    worst = max(graded, key=lambda leg: leg["worst_window_deviation_ohm"]) if graded else None
    return {"legs": legs, "worst": worst}


# --- Reference planes on the refilled board ------------------------------------------------------------------------

class PlaneIndex:
    """Filled ground-plane polygons per layer of the refilled board, with vectorised coverage tests."""

    def __init__(self, board, net_names=PLANE_NETS):
        import numpy as np
        from matplotlib.path import Path
        self.polygons = {}
        for zone in board.Zones():
            if zone.GetIsRuleArea() or zone.GetNetname() not in net_names:
                continue
            for layer_id in zone.GetLayerSet().Seq():
                filled = zone.GetFilledPolysList(layer_id)
                name = board.GetLayerName(layer_id)
                for i in range(filled.OutlineCount()):
                    outline = filled.Outline(i)
                    if outline.PointCount() < 3:
                        continue
                    vertices = np.array([(outline.CPoint(j).x / MM, outline.CPoint(j).y / MM)
                                         for j in range(outline.PointCount())])
                    holes = []
                    for h in range(filled.HoleCount(i)):
                        hole = filled.Hole(i, h)
                        holes.append(Path(np.array([(hole.CPoint(j).x / MM, hole.CPoint(j).y / MM)
                                                    for j in range(hole.PointCount())])))
                    self.polygons.setdefault(name, []).append((vertices, Path(vertices), holes))

    def covered(self, layer, points):
        """Boolean coverage of each point by GND fill on one layer."""
        import numpy as np
        points = np.asarray(points, dtype=float)
        covered = np.zeros(len(points), dtype=bool)
        for vertices, path, holes in self.polygons.get(layer, []):
            inside = path.contains_points(points)
            for hole in holes:
                inside &= ~hole.contains_points(points)
            covered |= inside
        return covered

    def clear_radius(self, layer, centre):
        """Radius of the largest fill-free disk around a point on one layer (0 if the point is on fill)."""
        import numpy as np
        if self.covered(layer, [centre])[0]:
            return 0.0
        best = float("inf")
        for vertices, _, holes in self.polygons.get(layer, []):
            rings = [vertices] + [hole.vertices for hole in holes]
            for ring in rings:
                start = ring
                end = np.roll(ring, -1, axis=0)
                delta = end - start
                length2 = (delta ** 2).sum(axis=1)
                length2[length2 == 0] = 1e-12
                t = np.clip(((centre[0] - start[:, 0]) * delta[:, 0] + (centre[1] - start[:, 1]) * delta[:, 1])
                            / length2, 0.0, 1.0)
                distance = np.hypot(start[:, 0] + t * delta[:, 0] - centre[0], start[:, 1] + t * delta[:, 1] - centre[1])
                best = min(best, float(distance.min()))
        return best


def zone_clearance_cap(board, net_names=PLANE_NETS):
    """Largest copper clearance any GND zone or net class on the board applies (bounds an antipad)."""
    clearances = [board.GetDesignSettings().m_MinClearance / MM]
    for zone in board.Zones():
        if zone.GetIsRuleArea() or zone.GetNetname() not in net_names:
            continue
        clearance = zone.GetLocalClearance()
        value = clearance.value() if hasattr(clearance, "value") else clearance
        if value:
            clearances.append(value / MM)
    for netclass in board.GetDesignSettings().m_NetSettings.GetNetclasses().values():
        clearances.append(netclass.GetClearance() / MM)
    return max(clearances)


def antipads(plane_index, vias, clearance_cap):
    """Antipad of each signal via on each plane layer: the fill-free disk around it, at most pad + clearance."""
    result = []
    for via in vias:
        cap = via["radius"] + clearance_cap + ANTIPAD_TOLERANCE_MM
        for layer in via_span(via):
            radius = plane_index.clear_radius(layer, via["p"]) if layer in plane_index.polygons else 0.0
            result.append({"layer": layer, "p": via["p"], "radius": min(radius, cap)})
    return result


def reference_support(plane_index, samples, via_antipads, step=SAMPLE_STEP_MM):
    """Longest along-route interval whose conductor is not fully over GND fill on every reference layer.

    Probes sit at both edges, the centre and the quarter points of the conductor at every sample. A probe
    inside the antipad of one of the section's own signal vias, on that plane layer, is exempt; real plane
    holes are not.
    """
    import numpy as np
    probes = {}
    for sample_index, sample in enumerate(samples):
        normal = (-sample["dir"][1], sample["dir"][0])
        half = sample["width"] / 2.0
        nearby = [pad for pad in via_antipads if dist(sample["p"], pad["p"]) <= pad["radius"] + half]
        for k in range(PLANE_PROBES_ACROSS):
            offset = -half + 2.0 * half * k / (PLANE_PROBES_ACROSS - 1)
            q = (sample["p"][0] + normal[0] * offset, sample["p"][1] + normal[1] * offset)
            for reference in reference_layers(sample["layer"]):
                if any(pad["layer"] == reference and dist(q, pad["p"]) <= pad["radius"] for pad in nearby):
                    continue
                probes.setdefault(reference, []).append((sample_index, q))
    unsupported = set()
    for reference, rows in probes.items():
        covered = plane_index.covered(reference, np.array([q for _, q in rows]))
        unsupported.update(sample_index for (sample_index, _), ok in zip(rows, covered) if not ok)
    intervals = []
    for sample_index in sorted(unsupported):
        sample = samples[sample_index]
        missing = list(reference_layers(sample["layer"]))
        if intervals and sample["layer"] == intervals[-1]["layer"] \
                and sample["d"] - intervals[-1]["end"] <= 1.5 * step:
            intervals[-1]["end"] = sample["d"]
            intervals[-1]["samples"] += 1
        else:
            intervals.append({"start": sample["d"], "end": sample["d"], "layer": sample["layer"],
                              "references": missing, "samples": 1})
    for interval in intervals:
        interval["length"] = interval["end"] - interval["start"] + step
    max_gap = max((interval["length"] for interval in intervals), default=0.0)
    return {"max_gap": max_gap,
            "bad_intervals": [{"start": round(i["start"], 3), "end": round(i["end"], 3), "layer": i["layer"],
                               "references": i["references"], "length": round(i["length"], 3)}
                              for i in sorted(intervals, key=lambda i: -i["length"])]}


# --- Return vias (unchanged) ----------------------------------------------------------------------------------------

def return_vias(board, net_name):
    own = net_vias(board, net_name)
    rows = []
    for via in own:
        nearest = None
        span = set(via_span(via))
        for other in board.GetTracks():
            if other.GetClass() != "PCB_VIA" or other.GetNetname() not in PLANE_NETS:
                continue
            other_span = set(via_span({"top": layer_name(board, other.TopLayer()),
                                       "bottom": layer_name(board, other.BottomLayer())}))
            if other_span != span:
                continue
            d = dist(via["p"], point(other.GetPosition()))
            if nearest is None or d < nearest:
                nearest = d
        rows.append({"p": via["p"], "span": sorted(span), "nearest_gnd": nearest,
                     "ok": nearest is not None and nearest <= RETURN_VIA_MAX_DISTANCE})
    return {"vias": rows, "count": len(rows),
            "worst": max((r["nearest_gnd"] for r in rows if r["nearest_gnd"] is not None), default=None),
            "ok": all(r["ok"] for r in rows)}
