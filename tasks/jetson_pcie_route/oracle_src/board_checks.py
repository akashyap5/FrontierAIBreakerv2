"""Hidden grader checks for JETSON-PCIE-1 (never shipped to the solver).

Adapted from tasks/pkg_substrate_route_v2/oracle_src/substrate_checks.py for a real 8-layer through-via board:
pads anchor by their real shape, through vias are a barrel per copper layer (an unused barrel end is a via stub,
not a routing stub), the integrity snapshot is hashed per net (the board has ~15k tracks), and the reference-plane
check knows split planes (another net's copper under the trace) from small antipad holes.
All lengths in mm unless a name says nm.
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess

import pcbnew

NM_PER_MM = 1e6
GND_NET = "GND"
ENDPOINT_TOLERANCE = 0.001                       # 1 um: endpoints closer than this are the same node
COLLINEAR_TOLERANCE = 0.0005
STRAIGHT_ARC_SAGITTA = 0.0005                    # an "arc" whose mid point is within 0.5 um of its chord is straight
MIN_CHORD_LENGTH = 0.010
MAX_CHORDS_PER_ARC = 256


def mm(value_nm):
    return value_nm / NM_PER_MM


def point_mm(vector):
    return (mm(vector.x), mm(vector.y))


STANDARD_COPPER_NAMES = {getattr(pcbnew, attribute): name for attribute, name in
                         [("F_Cu", "F.Cu"), ("B_Cu", "B.Cu")] + [(f"In{i}_Cu", f"In{i}.Cu") for i in range(1, 31)]}
COPPER_IDS = {name: layer_id for layer_id, name in STANDARD_COPPER_NAMES.items()}


def layer_name(board, layer_id):
    return STANDARD_COPPER_NAMES.get(layer_id) or board.GetStandardLayerName(layer_id)


# --- loading, refill, DRC --------------------------------------------------------------------------------------------

def load_with_project(board_path, project_path, rules_path, work_dir):
    """Copy the board next to the locked project and rules under one name and load it."""
    copied_board = os.path.join(work_dir, "board.kicad_pcb")
    shutil.copy(board_path, copied_board)
    shutil.copy(project_path, os.path.join(work_dir, "board.kicad_pro"))
    shutil.copy(rules_path, os.path.join(work_dir, "board.kicad_dru"))
    return pcbnew.LoadBoard(copied_board), copied_board


def refill_and_drc(board, board_path, timeout_s=400):
    """Refill every zone, save, run kicad-cli DRC with the locked rules. Returns the parsed report, or None when
    the DRC did not finish (an infrastructure problem, not a design result)."""
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(board_path, board)
    report_path = board_path + ".drc.json"
    try:
        subprocess.run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--output",
                        report_path, board_path], capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return None
    if not os.path.isfile(report_path):
        return None
    with open(report_path) as report_file:
        return json.load(report_file)


def violation_key(violation):
    """A violation identified by its type and its items (description + position to 1 um), not by uuid or the
    exclusion flag, so the same fault on an untouched part of the board matches the baseline."""
    items = sorted((item.get("description", ""), round(item.get("pos", {}).get("x", 0), 3),
                    round(item.get("pos", {}).get("y", 0), 3)) for item in violation.get("items", []))
    return json.dumps([violation.get("type"), items])


def new_drc_errors(report, baseline_keys):
    """Error-severity violations not in the starter's baseline, and all unconnected items."""
    errors = [v for v in report.get("violations", []) if v.get("severity") == "error"]
    remaining = dict.fromkeys(baseline_keys, 0)
    for key in baseline_keys:
        remaining[key] += 1
    new = []
    for violation in errors:
        key = violation_key(violation)
        if remaining.get(key, 0) > 0:
            remaining[key] -= 1
        else:
            new.append(violation)
    return new, report.get("unconnected_items", [])


# --- integrity snapshot (hashed per net / per footprint) -------------------------------------------------------------

def digest(records):
    return hashlib.sha1(json.dumps(sorted(records), sort_keys=True).encode()).hexdigest()


def first_copper_layer(pad):
    copper = list(pad.GetLayerSet().CuStack())
    return copper[0] if copper else None


def pad_record(board, pad):
    layer = first_copper_layer(pad)
    size = [pad.GetSize(layer).x, pad.GetSize(layer).y] if layer is not None else None
    offset = [pad.GetOffset(layer).x, pad.GetOffset(layer).y] if layer is not None else None
    shape = int(pad.GetShape(layer)) if layer is not None else None
    return [pad.GetNumber(), [pad.GetPosition().x, pad.GetPosition().y], size, shape, offset,
            round(pad.GetOrientationDegrees(), 4), pad.GetNetname(),
            sorted(layer_name(board, l) for l in pad.GetLayerSet().Seq()),
            [pad.GetDrillSize().x, pad.GetDrillSize().y], int(pad.GetAttribute()), str(pad.GetLocalClearance())]


def via_record(board, via):
    layers = [layer_name(board, l) for l in via.GetLayerSet().CuStack()]
    widths = sorted({via.GetWidth(COPPER_IDS[name]) for name in layers if name in COPPER_IDS})
    return ["via", [via.GetPosition().x, via.GetPosition().y], widths, via.GetDrillValue(),
            layer_name(board, via.TopLayer()), layer_name(board, via.BottomLayer()), int(via.GetViaType())]


def track_record(board, track):
    start, end = sorted([[track.GetStart().x, track.GetStart().y], [track.GetEnd().x, track.GetEnd().y]])
    kind = "arc" if track.GetClass() == "PCB_ARC" else "track"
    middle = [track.GetMid().x, track.GetMid().y] if kind == "arc" else None
    return [kind, start, end, middle, track.GetWidth(), layer_name(board, track.GetLayer())]


def chain_record(chain):
    """Ordered contour starting at its smallest vertex (rotation-invariant, direction kept)."""
    points = [[chain.CPoint(i).x, chain.CPoint(i).y] for i in range(chain.PointCount())]
    if not points:
        return []
    start = points.index(min(points))
    return points[start:] + points[:start]


def zone_record(board, zone):
    outline = zone.Outline()
    contours = []
    for index in range(outline.OutlineCount()):
        holes = [chain_record(outline.CHole(index, h)) for h in range(outline.HoleCount(index))]
        contours.append([chain_record(outline.COutline(index)), sorted(holes)])
    rule_area = zone.GetIsRuleArea()
    flags = ([zone.GetDoNotAllowCopperPour(), zone.GetDoNotAllowTracks(), zone.GetDoNotAllowVias(),
              zone.GetDoNotAllowPads(), zone.GetDoNotAllowFootprints()] if rule_area else None)
    return [sorted(layer_name(board, l) for l in zone.GetLayerSet().Seq()), zone.GetNetname(), rule_area, flags,
            str(zone.GetLocalClearance()), zone.GetMinThickness(), int(zone.GetPadConnection()),
            zone.GetAssignedPriority(), int(zone.GetFillMode()), zone.GetThermalReliefGap(),
            zone.GetThermalReliefSpokeWidth(), int(zone.GetIslandRemovalMode()), str(zone.GetZoneName()),
            sorted(contours)]


def drawing_record(board, drawing):
    record = [drawing.GetClass(), layer_name(board, drawing.GetLayer())]
    for getter in ("GetStart", "GetEnd"):
        if hasattr(drawing, getter):
            point = getattr(drawing, getter)()
            record.append([point.x, point.y])
    if hasattr(drawing, "GetWidth"):
        record.append(drawing.GetWidth())
    if hasattr(drawing, "GetText"):
        record.append(drawing.GetText())
    return record


def footprint_record(board, footprint):
    graphics = sorted(drawing_record(board, item) for item in footprint.GraphicalItems())
    zones = sorted(zone_record(board, zone) for zone in footprint.Zones())
    pads = sorted(pad_record(board, pad) for pad in footprint.Pads())
    return [footprint.GetReference(), footprint.GetValue(), [footprint.GetPosition().x, footprint.GetPosition().y],
            layer_name(board, footprint.GetLayer()), round(footprint.GetOrientationDegrees(), 4),
            int(footprint.GetAttributes()), graphics, zones, pads]


STACKUP_PATTERN = re.compile(r"\(stackup\b")


def stackup_text(board_text):
    """The (stackup ...) block of the board file with whitespace normalised (KiCad 9 has no Python stackup API)."""
    match = STACKUP_PATTERN.search(board_text)
    if not match:
        return ""
    depth, index = 0, match.start()
    for index in range(match.start(), len(board_text)):
        if board_text[index] == "(":
            depth += 1
        elif board_text[index] == ")":
            depth -= 1
            if depth == 0:
                break
    return " ".join(board_text[match.start():index + 1].split())


def snapshot(board, board_text, target_nets):
    """Locked content as hashes: per footprint, per net (tracks and vias of every non-target net), zones as a
    multiset, drawings, nets, stackup. GND vias are kept as a list so added GND vias can be told apart."""
    tracks_by_net, vias_by_net = {}, {}
    for item in board.GetTracks():
        net = item.GetNetname()
        if net in target_nets:
            continue
        if item.GetClass() == "PCB_VIA":
            vias_by_net.setdefault(net, []).append(via_record(board, item))
        else:
            tracks_by_net.setdefault(net, []).append(track_record(board, item))
    gnd_vias = vias_by_net.pop(GND_NET, [])
    return {
        "footprints": {fp.GetReference() + "#" + str(i): digest([footprint_record(board, fp)])
                       for i, fp in enumerate(sorted(board.GetFootprints(), key=lambda f: (f.GetReference(),
                                                                                           f.GetPosition().x,
                                                                                           f.GetPosition().y)))},
        "tracks": {net: digest(records) for net, records in tracks_by_net.items()},
        "vias": {net: digest(records) for net, records in vias_by_net.items()},
        "gnd_vias": sorted(json.dumps(record) for record in gnd_vias),
        "zones": sorted(digest([zone_record(board, zone)]) for zone in board.Zones()),
        "drawings": digest([drawing_record(board, d) for d in board.GetDrawings()]),
        "nets": digest([str(name) for name in board.GetNetsByName().keys()]),
        "stackup": hashlib.sha1(stackup_text(board_text).encode()).hexdigest(),
        "copper_layers": board.GetCopperLayerCount(),
    }


def integrity_problems(starter, submission):
    """What changed that may not change. Allowed: target-net tracks and vias, and added GND vias."""
    problems = []
    for kind in ("drawings", "nets", "stackup", "copper_layers"):
        if starter[kind] != submission[kind]:
            problems.append(f"locked {kind} changed")
    changed_footprints = sorted(k for k in set(starter["footprints"]) | set(submission["footprints"])
                                if starter["footprints"].get(k) != submission["footprints"].get(k))
    if changed_footprints:
        problems.append(f"{len(changed_footprints)} footprints moved or changed, e.g. {changed_footprints[0].split('#')[0]}")
    for kind in ("tracks", "vias"):
        changed = sorted(n for n in set(starter[kind]) | set(submission[kind])
                         if starter[kind].get(n) != submission[kind].get(n))
        if changed:
            problems.append(f"{kind} of {len(changed)} other nets changed, e.g. {changed[0]!r}")
    missing_gnd = set(starter["gnd_vias"]) - set(submission["gnd_vias"])
    if missing_gnd:
        problems.append(f"{len(missing_gnd)} existing GND vias removed or changed")
    if starter["zones"] != submission["zones"]:
        problems.append("zones / rule areas added, removed or changed")
    return problems


# --- plain geometry --------------------------------------------------------------------------------------------------

def point_segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_sq = dx * dx + dy * dy
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_sq))
    return math.hypot(point[0] - start[0] - t * dx, point[1] - start[1] - t * dy)


def segments_cross(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)


def segment_segment_distance(a, b, c, d):
    if segments_cross(a, b, c, d):
        return 0.0
    return min(point_segment_distance(a, c, d), point_segment_distance(b, c, d),
               point_segment_distance(c, a, b), point_segment_distance(d, a, b))


# --- the target nets as copper ---------------------------------------------------------------------------------------

def arc_chords(arc):
    """Chords of an arc track; an arc whose mid point lies on its chord is one straight piece."""
    start, middle, end = point_mm(arc.GetStart()), point_mm(arc.GetMid()), point_mm(arc.GetEnd())
    if point_segment_distance(middle, start, end) <= STRAIGHT_ARC_SAGITTA:
        return [(start, end)]
    centre = point_mm(arc.GetCenter())
    radius = math.dist(centre, start)
    angle_start = math.atan2(start[1] - centre[1], start[0] - centre[0])
    angle_end = math.atan2(end[1] - centre[1], end[0] - centre[0])
    angle_mid = math.atan2(middle[1] - centre[1], middle[0] - centre[0])
    sweep = (angle_end - angle_start) % (2 * math.pi)
    if (angle_mid - angle_start) % (2 * math.pi) > sweep:
        sweep -= 2 * math.pi
    count = max(2, min(MAX_CHORDS_PER_ARC, int(abs(sweep) * radius / MIN_CHORD_LENGTH)))
    points = [(centre[0] + radius * math.cos(angle_start + sweep * k / count),
               centre[1] + radius * math.sin(angle_start + sweep * k / count)) for k in range(count + 1)]
    points[0], points[-1] = start, end
    return list(zip(points, points[1:]))


def net_tracks(board, net):
    """[(layer, start, end, width)] of the net's straight tracks; arcs split into chords."""
    tracks = []
    for track in board.GetTracks():
        if track.GetNetname() != net or track.GetClass() == "PCB_VIA":
            continue
        layer, width = layer_name(board, track.GetLayer()), mm(track.GetWidth())
        if track.GetClass() == "PCB_ARC":
            tracks += [(layer, a, b, width) for a, b in arc_chords(track)]
        else:
            tracks.append((layer, point_mm(track.GetStart()), point_mm(track.GetEnd()), width))
    return tracks


def merge_collinear(tracks):
    """Union of overlapping collinear segments per layer and width (re-cut or doubled copper measures the same)."""
    groups = {}
    for layer, start, end, width in tracks:
        if math.dist(start, end) < 1e-9:
            continue
        angle = math.atan2(end[1] - start[1], end[0] - start[0]) % math.pi
        direction = (math.cos(angle), math.sin(angle))
        normal_offset = -start[0] * direction[1] + start[1] * direction[0]
        key = (layer, round(angle / 1e-4), round(normal_offset / COLLINEAR_TOLERANCE), round(width, 4))
        a = start[0] * direction[0] + start[1] * direction[1]
        b = end[0] * direction[0] + end[1] * direction[1]
        low, high = ((a, start), (b, end)) if a <= b else ((b, end), (a, start))
        groups.setdefault(key, {"width": width, "layer": layer, "intervals": []})["intervals"].append((low, high))
    merged = []
    for group in groups.values():
        intervals = sorted(group["intervals"])
        current = list(intervals[0])
        for low, high in intervals[1:]:
            if low[0] <= current[1][0] + ENDPOINT_TOLERANCE:
                current[1] = max(current[1], high)
            else:
                merged.append((group["layer"], current[0][1], current[1][1], group["width"]))
                current = [low, high]
        merged.append((group["layer"], current[0][1], current[1][1], group["width"]))
    return merged


class NetGraph:
    """Copper of one net as a graph. Nodes: (layer, point, shape, label); shape is None for a plain track point,
    ("circle", r) for a via land, ("rect", half_x, half_y, angle_rad) for a pad (its bounding rectangle in the pad's
    frame). Edges: (a, b, length, kind, extra) with kind "track" or "barrel"."""

    def __init__(self):
        self.nodes = []
        self.edges = []

    def anchor(self, layer, point, shape, label):
        self.nodes.append((layer, point, shape, label))
        return len(self.nodes) - 1

    def covers(self, node_index, layer, point, half_width):
        node_layer, centre, shape, _ = self.nodes[node_index]
        if node_layer != layer or shape is None:
            return False
        if shape[0] == "circle":
            return math.dist(point, centre) <= shape[1] + half_width - ENDPOINT_TOLERANCE
        _, half_x, half_y, angle = shape
        dx, dy = point[0] - centre[0], point[1] - centre[1]
        local_x = dx * math.cos(angle) + dy * math.sin(angle)
        local_y = -dx * math.sin(angle) + dy * math.cos(angle)
        return abs(local_x) <= half_x + ENDPOINT_TOLERANCE and abs(local_y) <= half_y + ENDPOINT_TOLERANCE

    def end_node(self, layer, point, half_width):
        """The anchor whose copper holds this track end (nearest centre first), else a plain point node."""
        candidates = [(math.dist(point, self.nodes[i][1]), i) for i in range(len(self.nodes))
                      if self.covers(i, layer, point, half_width)]
        if candidates:
            return min(candidates)[1]
        for index, (node_layer, node_point, shape, _) in enumerate(self.nodes):
            if shape is None and node_layer == layer and math.dist(point, node_point) <= ENDPOINT_TOLERANCE:
                return index
        self.nodes.append((layer, point, None, ""))
        return len(self.nodes) - 1

    def degrees(self):
        degree = [0] * len(self.nodes)
        for a, b, _, _, _ in self.edges:
            degree[a] += 1
            degree[b] += 1
        return degree


def pad_shape(pad, layer):
    size = pad.GetSize(layer)
    return ("rect", mm(size.x) / 2, mm(size.y) / 2, -math.radians(pad.GetOrientationDegrees()))


def build_net_graph(board, net, layer_heights):
    """Pads and via lands first (anchors), then the track pieces split at junctions. A via contributes a land on
    every copper layer of its span and a barrel edge between consecutive layers."""
    graph = NetGraph()
    terminals = []
    order = sorted(layer_heights, key=layer_heights.get)
    for pad in board.GetPads():
        layer = first_copper_layer(pad)
        if pad.GetNetname() == net and layer is not None:
            terminals.append(graph.anchor(layer_name(board, layer), point_mm(pad.GetPosition()), pad_shape(pad, layer),
                                          f"pad {pad.GetParentAsString()}.{pad.GetNumber()}"))
    for via in board.GetTracks():
        if via.GetClass() != "PCB_VIA" or via.GetNetname() != net:
            continue
        top, bottom = layer_name(board, via.TopLayer()), layer_name(board, via.BottomLayer())
        span = order[order.index(top):order.index(bottom) + 1]
        position, radius = point_mm(via.GetPosition()), mm(via.GetWidth(via.TopLayer())) / 2
        lands = [graph.anchor(layer, position, ("circle", radius), "via") for layer in span]
        for (a, upper), (b, lower) in zip(zip(lands, span), list(zip(lands, span))[1:]):
            graph.edges.append((a, b, abs(layer_heights[lower] - layer_heights[upper]), "barrel",
                                (upper, lower, position)))
    anchor_points = [(n[0], n[1]) for n in graph.nodes]
    pieces = split_at_junctions(merge_collinear(net_tracks(board, net)), anchor_points)
    for layer, start, end, width in pieces:
        a, b = graph.end_node(layer, start, width / 2), graph.end_node(layer, end, width / 2)
        if a != b:
            graph.edges.append((a, b, math.dist(graph.nodes[a][1], graph.nodes[b][1]), "track",
                                (layer, start, end, width)))
    return graph, terminals


def split_at_junctions(pieces, extra_points):
    """Split every piece where another piece's end, or an anchor centre on the same layer, touches its interior."""
    points_by_layer = {}
    for layer, start, end, _ in pieces:
        points_by_layer.setdefault(layer, []).extend([start, end])
    for layer, point in extra_points:
        points_by_layer.setdefault(layer, []).append(point)
    result = []
    for layer, start, end, width in pieces:
        length = math.dist(start, end)
        cuts = sorted({round(((p[0] - start[0]) * (end[0] - start[0]) + (p[1] - start[1]) * (end[1] - start[1])) / length, 6)
                       for p in points_by_layer.get(layer, [])
                       if point_segment_distance(p, start, end) <= ENDPOINT_TOLERANCE})
        cuts = [c for c in cuts if ENDPOINT_TOLERANCE < c < length - ENDPOINT_TOLERANCE]
        stops = [0.0] + cuts + [length]
        for t0, t1 in zip(stops, stops[1:]):
            result.append((layer, _along(start, end, t0 / length), _along(start, end, t1 / length), width))
    return result


def _along(start, end, fraction):
    return (start[0] + (end[0] - start[0]) * fraction, start[1] + (end[1] - start[1]) * fraction)


def prune_via_stubs(graph, terminals):
    """Remove dead-end via barrels (the unused part of a through via) repeatedly. Returns their total length."""
    removed_length = 0.0
    while True:
        degree = graph.degrees()
        dead = [i for i, e in enumerate(graph.edges) if e[3] == "barrel" and
                any(degree[n] == 1 and n not in terminals for n in (e[0], e[1]))]
        if not dead:
            return removed_length
        removed_length += sum(graph.edges[i][2] for i in dead)
        graph.edges = [e for i, e in enumerate(graph.edges) if i not in set(dead)]


def simple_path_report(graph, terminals, expected_labels):
    """Whether the net is one unbranched chain between its two expected pads; if so its length, the ordered track
    pieces in travel direction and the barrels it uses."""
    labels = sorted(graph.nodes[i][3] for i in terminals)
    if labels != sorted(expected_labels):
        return {"ok": False, "detail": f"net pads {labels} differ from {sorted(expected_labels)}", "length": None}
    stub_length = prune_via_stubs(graph, terminals)
    degree = graph.degrees()
    problems = [f"{graph.nodes[i][3] or 'track end'} on {graph.nodes[i][0]} at ({graph.nodes[i][1][0]:.3f},"
                f"{graph.nodes[i][1][1]:.3f}) has {degree[i]} connections"
                for i in range(len(graph.nodes)) if degree[i] != (1 if i in terminals else 2) and degree[i] > 0]
    problems += [f"{graph.nodes[i][3]} is not connected" for i in terminals if degree[i] == 0]
    if problems:
        return {"ok": False, "detail": "open, stub, branch or loop: " + "; ".join(problems[:4]), "length": None}
    length, ordered, barrels, current, previous_edge, visited = 0.0, [], [], terminals[0], None, 0
    if graph.nodes[terminals[0]][3] != expected_labels[0]:
        current = terminals[1]
    end = terminals[1] if current == terminals[0] else terminals[0]
    while current != end:
        edge_index = next(i for i, e in enumerate(graph.edges) if i != previous_edge and current in (e[0], e[1]))
        a, b, edge_length, kind, extra = graph.edges[edge_index]
        length, visited = length + edge_length, visited + 1
        if kind == "track":
            layer, start, finish, width = extra
            forward = math.dist(graph.nodes[current][1], start) <= math.dist(graph.nodes[current][1], finish)
            ordered.append((layer, start, finish, width) if forward else (layer, finish, start, width))
        else:
            barrels.append(extra)
        current, previous_edge = (b if current == a else a), edge_index
    if visited != len(graph.edges):
        return {"ok": False, "detail": "copper of the net not on the pad-to-pad path (extra pieces)", "length": None}
    return {"ok": True, "detail": "", "length": length, "ordered_pieces": ordered, "barrels": barrels,
            "via_stub_length": stub_length}


def sharpest_corner_deg(graph):
    """Largest direction change at any plain node joining two tracks (0 = straight on). Informational."""
    worst, tracks_at = 0.0, {}
    for a, b, _, kind, extra in graph.edges:
        if kind == "track":
            tracks_at.setdefault(a, []).append((extra[1], extra[2]))
            tracks_at.setdefault(b, []).append((extra[1], extra[2]))
    for node_index, pieces in tracks_at.items():
        if len(pieces) != 2 or graph.nodes[node_index][2] is not None:
            continue
        point = graph.nodes[node_index][1]
        directions = []
        for start, end in pieces:
            other = end if math.dist(point, start) < math.dist(point, end) else start
            directions.append(math.atan2(other[1] - point[1], other[0] - point[0]))
        between = abs((directions[0] - directions[1] + math.pi) % (2 * math.pi) - math.pi)
        worst = max(worst, 180.0 - math.degrees(between))
    return worst


# --- sampling, coupling and impedance --------------------------------------------------------------------------------

def route_samples(ordered_pieces, step):
    """(layer, point, direction, width, distance along the net's track length) every `step`, in travel order."""
    samples, travelled = [], 0.0
    for layer, start, end, width in ordered_pieces:
        length = math.dist(start, end)
        if length <= 0:
            continue
        direction = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
        count = max(1, int(round(length / step)))
        for k in range(count):
            t = (k + 0.5) / count
            samples.append((layer, (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t),
                            direction, width, travelled + length * t, length / count))
        travelled += length
    return samples


def nearest_partners(samples, partner_pieces, chunk=400):
    """For each sample: (centre distance, width) of the partner's nearest track piece on the same layer, or None.
    Vectorised over samples x pieces (numpy) in chunks."""
    import numpy as np
    result = [None] * len(samples)
    for layer in {s[0] for s in samples}:
        pieces = [p for p in partner_pieces if p[0] == layer]
        indices = [i for i, s in enumerate(samples) if s[0] == layer]
        if not pieces or not indices:
            continue
        a = np.array([p[1] for p in pieces])
        b = np.array([p[2] for p in pieces])
        widths = np.array([p[3] for p in pieces])
        d = b - a
        length_sq = np.maximum((d ** 2).sum(axis=1), 1e-18)
        for start in range(0, len(indices), chunk):
            block = indices[start:start + chunk]
            points = np.array([samples[i][1] for i in block])
            rel = points[:, None, :] - a[None, :, :]
            t = np.clip((rel * d[None, :, :]).sum(axis=2) / length_sq[None, :], 0.0, 1.0)
            closest = a[None, :, :] + t[:, :, None] * d[None, :, :]
            distance = np.sqrt(((points[:, None, :] - closest) ** 2).sum(axis=2))
            best = distance.argmin(axis=1)
            for row, i in enumerate(block):
                result[i] = (float(distance[row, best[row]]), float(widths[best[row]]))
    return result


class ImpedanceTable:
    """Band test of the 2D differential impedance (zdiff2d) per stack and trace width. Z_diff rises monotonically
    with the edge gap, so for each width the band is a gap interval [gap_low, gap_high]; it is found from a coarse
    gap ladder and refined by bisection, which keeps the number of field solves per width small (~12)."""

    GAP_LADDER_MM = (0.02, 0.05, 0.08, 0.12, 0.17, 0.25, 0.4, 0.65, 1.0)
    BISECTIONS = 5
    WIDTH_ROUNDING_MM = 0.001

    def __init__(self, stack_by_layer, band):
        self.stack_by_layer = stack_by_layer
        self.band = band
        self.cache = {}
        self.intervals = {}

    def solve(self, layer, width, gap):
        import zdiff2d
        stack = self.stack_by_layer[layer]
        key = (json.dumps(stack, sort_keys=True), round(width, 4), round(gap, 5))
        if key not in self.cache:
            self.cache[key] = zdiff2d.differential_impedance(
                key[1], key[2], stack["copper_thickness"], stack["dielectric_below"], stack["dielectric_above"],
                stack["dk"], structure=stack["structure"], coating_thickness_mm=stack.get("coating_thickness", 0.0),
                coating_dk=stack.get("coating_dk", 1.0))["z_diff_ohm"]
        return self.cache[key]

    def gap_interval(self, layer, width):
        """(gap_low, gap_high) in mm where the pair is inside the band (gap_low > gap_high: never)."""
        width = round(width / self.WIDTH_ROUNDING_MM) * self.WIDTH_ROUNDING_MM
        key = (json.dumps(self.stack_by_layer[layer], sort_keys=True), round(width, 4))
        if key not in self.intervals:
            ladder = [(gap, self.solve(layer, width, gap)) for gap in self.GAP_LADDER_MM]
            self.intervals[key] = (self._crossing(layer, width, ladder, self.band[0], 0.0),
                                   self._crossing(layer, width, ladder, self.band[1], math.inf))
        return self.intervals[key]

    def _crossing(self, layer, width, ladder, level, beyond):
        """Gap where Z_diff crosses `level` (bisection inside the ladder bracket); `beyond` when it never does
        inside the ladder (0 below the ladder for the low level, inf above it for the high level)."""
        if ladder[0][1] >= level:
            return 0.0 if beyond == 0.0 else ladder[0][0]
        if ladder[-1][1] < level:
            return beyond if beyond != 0.0 else math.inf
        index = next(i for i, (_, z) in enumerate(ladder) if z >= level)
        low, high = ladder[index - 1][0], ladder[index][0]
        for _ in range(self.BISECTIONS):
            middle = (low + high) / 2
            if self.solve(layer, width, middle) >= level:
                high = middle
            else:
                low = middle
        z_low, z_high = self.solve(layer, width, low), self.solve(layer, width, high)
        return low + (level - z_low) * (high - low) / (z_high - z_low) if z_high != z_low else low


def impedance_report(samples, partner_pieces, table, max_coupled_gap):
    """Per sample: coupled (partner on the same layer within max_coupled_gap edge to edge) with equal widths and a
    gap inside the band's gap interval for that layer and width, or not. Returns the length not in band (uncoupled
    included), the coupled length and a few places."""
    out_of_band, coupled, worst, gaps = 0.0, 0.0, [], []
    partners = nearest_partners(samples, partner_pieces)
    for (layer, point, _, width, distance_along, step), partner in zip(samples, partners):
        gap = partner[0] - (width + partner[1]) / 2 if partner else math.inf
        if gap > max_coupled_gap:
            out_of_band += step
            if len(worst) < 3:
                worst.append(("uncoupled", layer, round(point[0], 3), round(point[1], 3)))
            continue
        coupled += step
        gap_low, gap_high = table.gap_interval(layer, (width + partner[1]) / 2)
        gaps.append((layer, round(width, 4), round(gap, 4)))
        if not (gap_low <= gap <= gap_high and abs(width - partner[1]) <= 0.001):
            out_of_band += step
            if len(worst) < 3:
                worst.append((f"gap {gap:.3f} (band {gap_low:.3f}-{gap_high:.3f})", layer, round(point[0], 3),
                              round(point[1], 3)))
    return {"out_of_band_length": out_of_band, "coupled_length": coupled, "worst": worst,
            "route_length": sum(sample[5] for sample in samples), "gaps": gaps}


# --- reference planes ------------------------------------------------------------------------------------------------

class PlaneMap:
    """Filled zone copper of the reference layers for fast point queries (numpy even-odd ray casting on the fill
    polygons' edges, bucketed in horizontal bands). Per layer: a list of (net, edge arrays, band index)."""

    BAND_MM = 0.25

    def __init__(self, board, layers, region):
        import numpy
        self.np = numpy
        self.layers = {layer: [] for layer in layers}
        left, top, right, bottom = region
        for zone in board.Zones():
            if zone.GetIsRuleArea():
                continue
            for layer_id in zone.GetLayerSet().Seq():
                layer = layer_name(board, layer_id)
                if layer not in self.layers:
                    continue
                box = zone.GetBoundingBox()
                if mm(box.GetRight()) < left or mm(box.GetLeft()) > right or mm(box.GetBottom()) < top or \
                        mm(box.GetTop()) > bottom:
                    continue
                edges = self._fill_edges(zone.GetFilledPolysList(layer_id), region)
                if len(edges):
                    self.layers[layer].append((zone.GetNetname(), edges, self._bands(edges)))

    def _fill_edges(self, polygons, region):
        """Edges (x0, y0, x1, y1) of every outline and hole whose y-range meets the region's rows; mm."""
        np = self.np
        rows = []
        for index in range(polygons.OutlineCount()):
            chains = [polygons.COutline(index)] + [polygons.CHole(index, h) for h in range(polygons.HoleCount(index))]
            for chain in chains:
                count = chain.PointCount()
                if count < 3:
                    continue
                points = np.array([(chain.CPoint(i).x, chain.CPoint(i).y) for i in range(count)], dtype=float) / NM_PER_MM
                rows.append(np.hstack([points, np.roll(points, -1, axis=0)]))
        if not rows:
            return np.zeros((0, 4))
        edges = np.vstack(rows)
        low, high = np.minimum(edges[:, 1], edges[:, 3]), np.maximum(edges[:, 1], edges[:, 3])
        keep = (high >= region[1]) & (low <= region[3]) & (high > low)
        return edges[keep]

    def _bands(self, edges):
        np = self.np
        low = np.floor(np.minimum(edges[:, 1], edges[:, 3]) / self.BAND_MM).astype(int)
        high = np.floor(np.maximum(edges[:, 1], edges[:, 3]) / self.BAND_MM).astype(int)
        bands = {}
        for index, (first, last) in enumerate(zip(low, high)):
            for band in range(first, last + 1):
                bands.setdefault(band, []).append(index)
        return {band: np.array(indices) for band, indices in bands.items()}

    def _inside(self, edges, bands, points):
        """Even-odd inside test of points (n x 2) against one zone's fill edges."""
        np = self.np
        result = np.zeros(len(points), dtype=bool)
        band_of = np.floor(points[:, 1] / self.BAND_MM).astype(int)
        for band in np.unique(band_of):
            selected = band_of == band
            indices = bands.get(int(band))
            if indices is None:
                continue
            e = edges[indices]
            px, py = points[selected, 0][:, None], points[selected, 1][:, None]
            spans = (e[None, :, 1] > py) != (e[None, :, 3] > py)
            with np.errstate(divide="ignore", invalid="ignore"):
                x_cross = e[None, :, 0] + (py - e[None, :, 1]) * (e[None, :, 2] - e[None, :, 0]) / (e[None, :, 3] - e[None, :, 1])
            crossings = np.sum(spans & (px < x_cross), axis=1)
            result[selected] = crossings % 2 == 1
        return result

    def copper_nets(self, layer, points):
        """For each point: 'GND', another net's name (when no GND fill is there), or None (no fill)."""
        np = self.np
        points = np.asarray(points, dtype=float).reshape(-1, 2)
        found = np.array([None] * len(points), dtype=object)
        for net, edges, bands in sorted(self.layers[layer], key=lambda item: item[0] == GND_NET):
            inside = self._inside(edges, bands, points)
            found[inside] = net
        return list(found)


CIRCLE_DIRECTIONS = 8


def _near_any(point, centres, radius):
    return any(abs(point[0] - c[0]) <= radius and abs(point[1] - c[1]) <= radius and math.dist(point, c) <= radius
               for c in centres)


def box_distance(point, box):
    """Distance from a point to an axis-aligned pad box (centre x, centre y, half x, half y); 0 inside."""
    dx = max(abs(point[0] - box[0]) - box[2], 0.0)
    dy = max(abs(point[1] - box[1]) - box[3], 0.0)
    return math.hypot(dx, dy)


def is_near_own_feature(point, own_vias, via_radius, own_pads, pad_margin):
    return (any(math.dist(point, via) <= via_radius for via in own_vias) or
            any(box_distance(point, box) <= pad_margin for box in own_pads))


def reference_report(samples, reference_layers, plane_map, own_vias, via_radius, own_pads, pad_margin,
                     enclosure_radius, other_vias=(), antipad_radius=0.0):
    """Along one net: per sample, the state of each reference plane under the trace metal (centre and both edges):
    'gnd', 'antipad' (a small void enclosed by GND within enclosure_radius: another via's antipad), 'other' (another
    net's copper: split plane / power island) or 'void' (plane edge, slot, split gap). A sample is unreferenced when
    every reference plane of its layer is 'other' or 'void' (a microstrip has one; a stripline keeps its line
    referenced while one of its two planes is intact, and that one-plane gap is reported). Samples within via_radius
    of the net's own vias, or within pad_margin of its terminal pads' copper (the pads' own cutouts), are skipped."""
    kept = [s for s in samples if not is_near_own_feature(s[1], own_vias, via_radius, own_pads, pad_margin)]
    states = [{} for _ in kept]
    for reference in sorted({r for refs in reference_layers.values() for r in refs}):
        members = [i for i, s in enumerate(kept) if reference in reference_layers[s[0]]]
        if members:
            for i, state in zip(members, _plane_states(reference, [kept[i] for i in members], plane_map,
                                                       enclosure_radius, other_vias, antipad_radius)):
                states[i][reference] = state
    totals = {"unreferenced": 0.0, "one_plane_gap": 0.0, "over_antipad": 0.0, "places": [], "gap_places": []}
    for sample, state in zip(kept, states):
        bad = [layer for layer, value in state.items() if value in ("other", "void")]
        if bad and len(bad) == len(state):
            totals["unreferenced"] += sample[5]
            if len(totals["places"]) < 4:
                totals["places"].append((sample[0], [f"{state[b]} on {b}" for b in bad], round(sample[1][0], 3),
                                         round(sample[1][1], 3)))
        elif bad:
            totals["one_plane_gap"] += sample[5]
            if len(totals["gap_places"]) < 2:
                totals["gap_places"].append((sample[0], bad, round(sample[1][0], 3), round(sample[1][1], 3)))
        elif "antipad" in state.values():
            totals["over_antipad"] += sample[5]
    return totals


def _plane_states(reference, group, plane_map, enclosure_radius, other_vias, antipad_radius):
    """State of one reference plane under each sample of `group` (worst of its three probes). A void counts as an
    antipad when GND encloses it within enclosure_radius or when it lies within antipad_radius of another net's via
    (clustered antipads are not enclosed one by one)."""
    probes = []
    for layer, point, direction, width, _, _ in group:
        normal = (-direction[1], direction[0])
        probes += [(point[0] + normal[0] * offset, point[1] + normal[1] * offset) for offset in (-width / 2, 0.0, width / 2)]
    nets = plane_map.copper_nets(reference, probes)
    void_probes = [probes[i] for i, net in enumerate(nets) if net is None]
    circle = [(enclosure_radius * math.cos(2 * math.pi * k / CIRCLE_DIRECTIONS),
               enclosure_radius * math.sin(2 * math.pi * k / CIRCLE_DIRECTIONS)) for k in range(CIRCLE_DIRECTIONS)]
    ring = [(p[0] + dx, p[1] + dy) for p in void_probes for dx, dy in circle]
    ring_nets = plane_map.copper_nets(reference, ring) if ring else []
    enclosed = {void_probes[i]: all(n == GND_NET for n in ring_nets[i * CIRCLE_DIRECTIONS:(i + 1) * CIRCLE_DIRECTIONS])
                or _near_any(void_probes[i], other_vias, antipad_radius) for i in range(len(void_probes))}
    rank = {"gnd": 0, "antipad": 1, "void": 2, "other": 3}
    states = []
    for index in range(len(group)):
        worst = "gnd"
        for k in range(3):
            net, probe = nets[3 * index + k], probes[3 * index + k]
            state = "gnd" if net == GND_NET else ("other" if net is not None else
                                                   ("antipad" if enclosed[probe] else "void"))
            worst = max(worst, state, key=rank.get)
        states.append(worst)
    return states


# --- vias, spacing ---------------------------------------------------------------------------------------------------

def other_net_via_points(board, region, own_nets):
    """Centres of vias of nets other than GND and own_nets inside the region (their antipads void the GND planes)."""
    left, top, right, bottom = region
    points = []
    for via in board.GetTracks():
        if via.GetClass() != "PCB_VIA" or via.GetNetname() in own_nets or via.GetNetname() == GND_NET:
            continue
        point = point_mm(via.GetPosition())
        if left <= point[0] <= right and top <= point[1] <= bottom:
            points.append(point)
    return points


def gnd_via_points(board):
    return [point_mm(v.GetPosition()) for v in board.GetTracks()
            if v.GetClass() == "PCB_VIA" and v.GetNetname() == GND_NET]


def transition_vias(report):
    """Positions of the vias where the route changes layer (barrels used by the chain), one per via."""
    points = []
    for _, _, position in report["barrels"]:
        if not any(math.dist(position, p) < ENDPOINT_TOLERANCE for p in points):
            points.append(position)
    return points


def _point_segments_distance(np, points, a, b):
    """Distance from each point (n x 2) to each segment a-b (m x 2): n x m."""
    d = b - a
    length_sq = np.maximum((d ** 2).sum(axis=1), 1e-18)
    rel = points[:, None, :] - a[None, :, :]
    t = np.clip((rel * d[None, :, :]).sum(axis=2) / length_sq[None, :], 0.0, 1.0)
    closest = a[None, :, :] + t[:, :, None] * d[None, :, :]
    return np.sqrt(((points[:, None, :] - closest) ** 2).sum(axis=2))


def track_spacing(board, ordered_pieces, own_nets, min_report=3, reach=1.0):
    """Smallest edge-to-edge distances from the route's tracks to tracks of other nets on the same layer (the pair
    partner excluded): [(gap, layer, other net, x, y)]."""
    import numpy as np
    others = {}
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA" or t.GetNetname() in own_nets:
            continue
        layer, width = layer_name(board, t.GetLayer()), mm(t.GetWidth())
        pieces = arc_chords(t) if t.GetClass() == "PCB_ARC" else [(point_mm(t.GetStart()), point_mm(t.GetEnd()))]
        for a, b in pieces:
            others.setdefault(layer, []).append((a[0], a[1], b[0], b[1], width, t.GetNetname()))
    arrays = {layer: (np.array([r[:5] for r in rows]), [r[5] for r in rows]) for layer, rows in others.items()}
    found = []
    for layer, start, end, width in ordered_pieces:
        if layer not in arrays:
            continue
        data, names = arrays[layer]
        low_x, high_x = min(start[0], end[0]) - reach, max(start[0], end[0]) + reach
        low_y, high_y = min(start[1], end[1]) - reach, max(start[1], end[1]) + reach
        near = ((np.maximum(data[:, 0], data[:, 2]) >= low_x) & (np.minimum(data[:, 0], data[:, 2]) <= high_x) &
                (np.maximum(data[:, 1], data[:, 3]) >= low_y) & (np.minimum(data[:, 1], data[:, 3]) <= high_y))
        if not near.any():
            continue
        rows = data[near]
        own_a, own_b = np.array([start]), np.array([end])
        distance = np.minimum.reduce([
            _point_segments_distance(np, own_a, rows[:, 0:2], rows[:, 2:4])[0],
            _point_segments_distance(np, own_b, rows[:, 0:2], rows[:, 2:4])[0],
            _point_segments_distance(np, rows[:, 0:2], own_a, own_b)[:, 0],
            _point_segments_distance(np, rows[:, 2:4], own_a, own_b)[:, 0]])
        gaps = distance - (width + rows[:, 4]) / 2
        best = int(gaps.argmin())
        found.append((round(float(gaps[best]), 4), layer, [n for n, k in zip(names, near) if k][best],
                      round(start[0], 3), round(start[1], 3)))
    return sorted(found)[:min_report]
