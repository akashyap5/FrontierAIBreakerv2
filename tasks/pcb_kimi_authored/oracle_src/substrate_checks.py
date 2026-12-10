"""Hidden grader checks for pkg_substrate_route (never shipped to the solver).

Reads boards through pcbnew (KiCad 9) so that a file re-saved by KiCad grades exactly like the hand-written one,
compares every locked object semantically, and measures the target pair's route.
All lengths in mm.
"""
import math
import os
import shutil
import subprocess
import tempfile

import pcbnew

NM_PER_MM = 1e6
TARGET_NETS = ("TX0_P", "TX0_N")
GND_NET = "GND"
ROUTING_LAYER = "In4.Cu"
SIGNAL_ROUTING_LAYER = ROUTING_LAYER
DEGAS_PLANE_LAYERS = ("In3.Cu", "In5.Cu")        # the reference planes of the routing layer
BALL_CUTOUT_LAYER = "In8.Cu"
MAX_JOG_SEGMENT_LENGTH = 0.30                    # stated: off-L3 target segments are short via-to-via jogs
MAX_GND_TRACK_LENGTH = 0.30                      # stated: added GND copper is vias plus short via-to-via jogs
ENDPOINT_TOLERANCE = 0.001                       # 1 um: endpoints closer than this are the same node
COLLINEAR_TOLERANCE = 0.0005
MAX_CORNER_DEVIATION_DEG = 45.0 + 0.5            # no corner sharper than a 45-degree bend
COUPLING_MAX_PITCH_FACTOR = 0.32 / 0.07                  # P and N segments farther apart than 4 widths are uncoupled
MIN_COUPLED_FRACTION = 0.65                      # stated: route as a differential pair
BALL_COVERAGE_SAMPLES = 40                       # sample grid per axis over a ball pad


def mm(value_nm):
    return value_nm / NM_PER_MM


def point_mm(vector):
    return (mm(vector.x), mm(vector.y))


# --- loading, refill, DRC --------------------------------------------------------------------------------------------

def load_with_project(board_path, project_path, rules_path, work_dir):
    """Copy the board next to the locked project and rules under one name and load it (pcbnew reads
    <name>.kicad_pro for the design rules). Returns (board, copied board path)."""
    copied_board = os.path.join(work_dir, "board.kicad_pcb")
    shutil.copy(board_path, copied_board)
    shutil.copy(project_path, os.path.join(work_dir, "board.kicad_pro"))
    shutil.copy(rules_path, os.path.join(work_dir, "board.kicad_dru"))
    return pcbnew.LoadBoard(copied_board), copied_board


def refill_and_drc(board, board_path, timeout_s=300):
    """Refill every zone, save, run kicad-cli DRC with the locked rules. Returns the parsed report."""
    import json
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(board_path, board)
    report_path = board_path + ".drc.json"
    subprocess.run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--output",
                    report_path, board_path], capture_output=True, text=True, timeout=timeout_s)
    with open(report_path) as report_file:
        report = json.load(report_file)
    errors = [v for v in report.get("violations", []) if v.get("severity") == "error"]
    return {"errors": errors, "unconnected": report.get("unconnected_items", [])}


# --- semantic snapshot of a board ------------------------------------------------------------------------------------

STANDARD_COPPER_NAMES = {getattr(pcbnew, attribute): name for attribute, name in
                         [("F_Cu", "F.Cu"), ("B_Cu", "B.Cu")] + [(f"In{i}_Cu", f"In{i}.Cu") for i in range(1, 31)]}


def layer_name(board, layer_id):
    """KiCad's standard layer name (In1.Cu ...), not the user name the stackup gives it (L2 ...)."""
    return STANDARD_COPPER_NAMES.get(layer_id) or board.GetStandardLayerName(layer_id)


def first_copper_layer(pad):
    copper = list(pad.GetLayerSet().CuStack())
    return copper[0] if copper else None


def pad_record(board, pad):
    copper_layer = first_copper_layer(pad)          # KiCad 9 pads are padstacks: ask per layer
    size = point_mm(pad.GetSize(copper_layer)) if copper_layer is not None else None
    shape = int(pad.GetShape(copper_layer)) if copper_layer is not None else None
    offset = point_mm(pad.GetOffset(copper_layer)) if copper_layer is not None else None
    mask_margin = pad.GetLocalSolderMaskMargin() if hasattr(pad, "GetLocalSolderMaskMargin") else None
    return (pad.GetParentAsString(), pad.GetNumber(), point_mm(pad.GetPosition()), size, shape,
            round(pad.GetOrientationDegrees(), 3), pad.GetNetname(),
            tuple(sorted(layer_name(board, l) for l in pad.GetLayerSet().Seq())), point_mm(pad.GetDrillSize()),
            mm(pad.GetLocalClearance() or 0), int(pad.GetAttribute()), offset, str(mask_margin))


def via_record(board, via):
    return ("via", point_mm(via.GetPosition()), mm(via.GetWidth(via.TopLayer())), mm(via.GetDrillValue()),
            layer_name(board, via.TopLayer()), layer_name(board, via.BottomLayer()), via.GetNetname())


def track_record(board, track):
    start, end = sorted([point_mm(track.GetStart()), point_mm(track.GetEnd())])
    kind = "arc" if track.GetClass() == "PCB_ARC" else "track"
    middle = point_mm(track.GetMid()) if kind == "arc" else None
    return (kind, start, end, middle, mm(track.GetWidth()), layer_name(board, track.GetLayer()), track.GetNetname())


def zone_record(board, zone):
    outline = zone.Outline()
    points = []
    for outline_index in range(outline.OutlineCount()):
        chain = outline.COutline(outline_index)
        points.append(tuple(sorted(point_mm(chain.CPoint(i)) for i in range(chain.PointCount()))))
    rule_area = zone.GetIsRuleArea()
    flags = ((zone.GetDoNotAllowCopperPour(), zone.GetDoNotAllowTracks(), zone.GetDoNotAllowVias(),
              zone.GetDoNotAllowPads(), zone.GetDoNotAllowFootprints()) if rule_area else None)
    return (tuple(sorted(layer_name(board, l) for l in zone.GetLayerSet().Seq())), zone.GetNetname(), rule_area,
            flags, str(zone.GetLocalClearance()), mm(zone.GetMinThickness()), int(zone.GetPadConnection()),
            zone.GetAssignedPriority(), int(zone.GetFillMode()), mm(zone.GetThermalReliefGap()),
            mm(zone.GetThermalReliefSpokeWidth()), int(zone.GetCornerSmoothingType()), zone.GetCornerRadius(),
            int(zone.GetIslandRemovalMode()), tuple(points))


def drawing_record(board, drawing):
    filled = drawing.IsFilled() if hasattr(drawing, "IsFilled") else None
    width = mm(drawing.GetWidth()) if hasattr(drawing, "GetWidth") else None
    start = point_mm(drawing.GetStart()) if hasattr(drawing, "GetStart") else None
    end = point_mm(drawing.GetEnd()) if hasattr(drawing, "GetEnd") else None
    return (drawing.GetClass(), layer_name(board, drawing.GetLayer()), start, end, width, filled)


def footprint_record(board, footprint):
    """A footprint with everything it owns: graphics (including copper shapes) and zones, not only its pads."""
    graphics = sorted(drawing_record(board, item) for item in footprint.GraphicalItems())
    zones = sorted(zone_record(board, zone) for zone in footprint.Zones())
    return (footprint.GetReference(), footprint.GetValue(), point_mm(footprint.GetPosition()), layer_name(board, footprint.GetLayer()),
            round(footprint.GetOrientationDegrees(), 3), int(footprint.GetAttributes()), tuple(graphics), tuple(zones))


def stackup_record(board_text):
    """(type, thickness, material, epsilon_r, loss_tangent) per stackup layer, read from the file text (the stackup
    is not exposed to Python in KiCad 9)."""
    import eelib
    root = eelib.sexpr(board_text)
    setup = next((node for node in root[1:] if isinstance(node, list) and node and node[0] == "setup"), [])
    stackup = next((node for node in setup[1:] if isinstance(node, list) and node and node[0] == "stackup"), [])
    items = []
    for layer in stackup[1:]:
        if not (isinstance(layer, list) and layer and layer[0] == "layer"):
            continue
        fields = {child[0]: child[1] for child in layer[2:] if isinstance(child, list) and len(child) > 1}
        items.append((fields.get("type", ""), round(float(fields.get("thickness", 0)), 5), fields.get("material", ""),
                      round(float(fields.get("epsilon_r", 0)), 4), round(float(fields.get("loss_tangent", 0)), 5)))
    other_settings = [(child[0], tuple(str(v) for v in child[1:])) for child in stackup[1:]
                      if isinstance(child, list) and child and child[0] != "layer"]
    board_settings = [(child[0], str(child[1:])) for child in setup[1:]
                      if isinstance(child, list) and child and child[0] not in ("stackup", "pcbplotparams")]
    return tuple(items) + tuple(other_settings) + tuple(sorted(board_settings))


def snapshot(board, board_text):
    """Every object of the board as comparable records, split into kinds."""
    tracks = [t for t in board.GetTracks()]
    return {
        "pads": sorted(pad_record(board, p) for p in board.GetPads()),
        "footprints": sorted(footprint_record(board, f) for f in board.GetFootprints()),
        "vias": sorted(via_record(board, t) for t in tracks if t.GetClass() == "PCB_VIA"),
        "tracks": sorted(track_record(board, t) for t in tracks if t.GetClass() != "PCB_VIA"),
        "zones": sorted(zone_record(board, z) for z in board.Zones()),
        "drawings": sorted(drawing_record(board, d) for d in board.GetDrawings()),
        "nets": sorted(str(name) for name in board.GetNetsByName().keys()),
        "stackup": stackup_record(board_text),
        "copper_layers": board.GetCopperLayerCount(),
    }


# --- integrity -------------------------------------------------------------------------------------------------------

GND_PLANE_LAYERS = ("In1.Cu", "In3.Cu", "In5.Cu", "In6.Cu", "In8.Cu", "In10.Cu")


def integrity_problems(starter, submission):
    """What changed that may not change. Allowed additions: target-net tracks and vias, GND vias, short GND jogs,
    and rule areas on GND plane layers that forbid only copper pour."""
    problems = []
    for kind in ("pads", "footprints", "drawings", "nets", "stackup", "copper_layers"):
        if starter[kind] != submission[kind]:
            problems.append(f"locked {kind} were changed")
    missing_vias = sorted(set(starter["vias"]) - set(submission["vias"]))
    if missing_vias:
        problems.append(f"{len(missing_vias)} locked vias removed or changed, e.g. {missing_vias[0]}")
    missing_tracks = sorted(set(starter["tracks"]) - set(submission["tracks"]))
    if missing_tracks:
        problems.append(f"{len(missing_tracks)} locked tracks removed or changed")
    missing_zones = [z for z in starter["zones"] if z not in submission["zones"]]
    if missing_zones:
        problems.append(f"{len(missing_zones)} locked planes / rule areas removed or changed")
    problems += _added_object_problems(starter, submission)
    return problems


def _added_object_problems(starter, submission):
    problems = []
    for via in set(submission["vias"]) - set(starter["vias"]):
        if via[-1] != GND_NET:
            problems.append(f"new via on a net that may not change: {via}")
    for track in set(submission["tracks"]) - set(starter["tracks"]):
        if track[-1] not in TARGET_NETS or track[5] != SIGNAL_ROUTING_LAYER:
            problems.append(f"new track outside the permitted L5 target routing: {track[-1]!r} on {track[5]}")
    for zone in submission["zones"]:
        if zone in starter["zones"]:
            continue
        layers, net, is_rule_area, flags = zone[0], zone[1], zone[2], zone[3]
        is_pour_keepout = is_rule_area and flags == (True, False, False, False, False)
        if not is_pour_keepout or net or not set(layers) <= set(GND_PLANE_LAYERS):
            problems.append(f"a new zone on {layers} that is not a GND-plane rule area forbidding only copper pour")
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


def point_in_polygon(point, polygon):
    inside, count = False, len(polygon)
    for i in range(count):
        (x0, y0), (x1, y1) = polygon[i], polygon[(i + 1) % count]
        if (y0 > point[1]) != (y1 > point[1]):
            if point[0] < x0 + (point[1] - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


def segment_polygon_distance(start, end, polygon):
    """0 if the segment touches or enters the polygon, else the smallest centre-line distance to its edges."""
    if point_in_polygon(start, polygon) or point_in_polygon(end, polygon):
        return 0.0
    count = len(polygon)
    return min(segment_segment_distance(start, end, polygon[i], polygon[(i + 1) % count]) for i in range(count))


# --- the target pair as copper ---------------------------------------------------------------------------------------

def zone_polygon(board, zone):
    chain = zone.Outline().COutline(0)
    return [point_mm(chain.CPoint(i)) for i in range(chain.PointCount())]


def pour_keepouts(board, layer):
    """Polygons of rule areas that forbid copper pour on `layer` (degassing holes, cutouts, solver's voids)."""
    layer_id = next(i for i, name in STANDARD_COPPER_NAMES.items() if name == layer)
    return [zone_polygon(board, z) for z in board.Zones()
            if z.GetIsRuleArea() and z.GetDoNotAllowCopperPour() and z.GetLayerSet().Contains(layer_id)]


def net_tracks(board, net):
    """[(layer, start, end, width)] of straight tracks; arcs are split into chords of at least 10 um."""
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


MIN_CHORD_LENGTH = 0.010          # chords far longer than the 1 um node tolerance, so short arcs stay connected
MAX_CHORDS_PER_ARC = 32


def arc_chords(arc):
    start, middle, end = point_mm(arc.GetStart()), point_mm(arc.GetMid()), point_mm(arc.GetEnd())
    centre = point_mm(arc.GetCenter())
    radius = math.dist(centre, start)
    angle_start = math.atan2(start[1] - centre[1], start[0] - centre[0])
    angle_end = math.atan2(end[1] - centre[1], end[0] - centre[0])
    angle_mid = math.atan2(middle[1] - centre[1], middle[0] - centre[0])
    sweep = (angle_end - angle_start) % (2 * math.pi)
    if (angle_mid - angle_start) % (2 * math.pi) > sweep:
        sweep -= 2 * math.pi
    count = max(1, min(MAX_CHORDS_PER_ARC, int(abs(sweep) * radius / MIN_CHORD_LENGTH)))
    points = [(centre[0] + radius * math.cos(angle_start + sweep * k / count),
               centre[1] + radius * math.sin(angle_start + sweep * k / count)) for k in range(count + 1)]
    points[0], points[-1] = start, end           # keep the arc's own end points exactly, so pieces still meet
    return list(zip(points, points[1:]))


def merge_collinear(tracks):
    """Union of overlapping collinear segments per layer, so cutting one track into many pieces, or drawing a
    piece twice, measures the same copper. Returns [(layer, start, end, width)]."""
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
        groups.setdefault(key, {"direction": direction, "offset": normal_offset, "width": width, "layer": layer,
                                "intervals": []})["intervals"].append((min(a, b), max(a, b)))
    merged = []
    for group in groups.values():
        intervals = sorted(group["intervals"])
        current = list(intervals[0])
        for low, high in intervals[1:]:
            if low <= current[1] + ENDPOINT_TOLERANCE:
                current[1] = max(current[1], high)
            else:
                merged.append(_interval_segment(group, current))
                current = [low, high]
        merged.append(_interval_segment(group, current))
    return merged


def _interval_segment(group, interval):
    (dx, dy), offset = group["direction"], group["offset"]
    base = (-offset * dy, offset * dx)
    start = (base[0] + interval[0] * dx, base[1] + interval[0] * dy)
    end = (base[0] + interval[1] * dx, base[1] + interval[1] * dy)
    return (group["layer"], start, end, group["width"])


class NetGraph:
    """Copper of one net as a graph. Nodes are points on a layer; a pad or via is an anchor node at its centre that
    every track end overlapping its copper joins. Edges are track pieces and via barrels; a track piece's length is
    measured between its two node positions, so a track end anywhere inside a land counts from the land centre."""

    def __init__(self, layer_heights):
        self.layer_heights = layer_heights
        self.nodes = []                 # (layer, point, anchor_radius, label)
        self.edges = []                 # (node_a, node_b, length, kind, extra)

    def anchor(self, layer, point, radius, label):
        """A pad or via land; one whose centre lies inside another land on the same layer (via-in-pad) is the same
        node."""
        for index, (node_layer, node_point, node_radius, _) in enumerate(self.nodes):
            if node_layer != layer or node_radius <= 0:
                continue
            if math.dist(point, node_point) <= max(node_radius, radius) - ENDPOINT_TOLERANCE:
                return index
        self.nodes.append((layer, point, radius, label))
        return len(self.nodes) - 1

    def end_node(self, layer, point, half_width):
        """The node a track end belongs to: the nearest anchor its copper overlaps, else a plain point node."""
        best, best_distance = None, None
        for index, (node_layer, node_point, node_radius, _) in enumerate(self.nodes):
            if node_layer != layer:
                continue
            distance = math.dist(point, node_point)
            reach = node_radius + half_width - ENDPOINT_TOLERANCE if node_radius > 0 else ENDPOINT_TOLERANCE
            if distance <= reach and (best is None or distance < best_distance):
                best, best_distance = index, distance
        if best is not None:
            return best
        self.nodes.append((layer, point, 0.0, ""))
        return len(self.nodes) - 1

    def degrees(self):
        degree = [0] * len(self.nodes)
        for a, b, _, _, _ in self.edges:
            degree[a] += 1
            degree[b] += 1
        return degree


def build_net_graph(board, net, layer_heights):
    """Pads and vias first (anchors), then track pieces split at T-junctions."""
    graph = NetGraph(layer_heights)
    terminals = []
    for pad in board.GetPads():
        copper_layer = first_copper_layer(pad)
        if pad.GetNetname() == net and copper_layer is not None:
            radius = mm(min(pad.GetSize(copper_layer))) / 2
            pad_layers = list(layer_heights) if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else [copper_layer]
            for pad_layer in pad_layers:
                anchor = graph.anchor(layer_name(board, pad_layer) if isinstance(pad_layer,int) else pad_layer,
                                      point_mm(pad.GetPosition()), radius,
                                      f"pad {pad.GetParentAsString()}.{pad.GetNumber()}")
                if pad.GetAttribute() != pcbnew.PAD_ATTRIB_PTH or pad_layer == ROUTING_LAYER:
                    terminals.append(anchor)
    for via in board.GetTracks():
        if via.GetClass() != "PCB_VIA" or via.GetNetname() != net:
            continue
        top, bottom = layer_name(board, via.TopLayer()), layer_name(board, via.BottomLayer())
        position, radius = point_mm(via.GetPosition()), mm(via.GetWidth(via.TopLayer())) / 2
        a, b = graph.anchor(top, position, radius, "via"), graph.anchor(bottom, position, radius, "via")
        graph.edges.append((a, b, abs(layer_heights[bottom] - layer_heights[top]), "via", (top, bottom, position)))
        if via.IsLocked() and bottom == ROUTING_LAYER:
            terminals.append(b)
    pieces = split_at_junctions(merge_collinear(net_tracks(board, net)), [(n[0], n[1]) for n in graph.nodes])
    for layer, start, end, width in pieces:
        a, b = graph.end_node(layer, start, width / 2), graph.end_node(layer, end, width / 2)
        if a != b:
            length = math.dist(graph.nodes[a][1], graph.nodes[b][1])
            graph.edges.append((a, b, length, "track", (layer, start, end, width)))
    return graph, terminals


def split_at_junctions(pieces, extra_points):
    """Split every piece where another piece's end, or a via/pad centre on the same layer, touches its interior."""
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


def simple_path_report(graph, terminals):
    """One unbranched L5 chain between the locked landing via and connector through pad."""
    degree=graph.degrees()
    if len(terminals)!=2:return {'ok':False,'detail':f'expected 2 terminals, found {len(terminals)}','length':None}
    allowed=set(terminals)|{i for i,node in enumerate(graph.nodes) if node[3]=='via' and node[0]=='F.Cu' and degree[i]==1}
    problems=[f"{graph.nodes[i][3] or 'point'} on {graph.nodes[i][0]} has {degree[i]} connections"
              for i in range(len(graph.nodes)) if i not in allowed and degree[i]!=2 and degree[i]>0]
    problems += [f"terminal {graph.nodes[i][3]} is not connected" for i in terminals if degree[i]==0]
    if problems:return {'ok':False,'detail':'stub, branch or loop: '+'; '.join(problems[:4]),'length':None}
    # Begin at the landing terminal along its track, not along the fixed vertical landing via.
    start=next(i for i in terminals if graph.nodes[i][0]==ROUTING_LAYER and graph.nodes[i][3]=='via')
    end=next(i for i in terminals if i!=start)
    first=next((j for j,e in enumerate(graph.edges) if start in (e[0],e[1]) and e[3]=='track'),None)
    if first is None:return {'ok':False,'detail':'landing via has no L5 track','length':None}
    length=0.;ordered=[];current=start;previous_edge=None;visited=set()
    while current!=end:
        choices=[(j,e) for j,e in enumerate(graph.edges) if j!=previous_edge and current in (e[0],e[1]) and e[3]=='track']
        if len(choices)!=1:return {'ok':False,'detail':f'path has {len(choices)} track continuations','length':None}
        j,e=choices[0];a,b,edge_length,kind,extra=e;visited.add(j);length+=edge_length
        layer,p,q,width=extra
        forward=math.dist(graph.nodes[current][1],p)<=math.dist(graph.nodes[current][1],q)
        ordered.append((layer,p,q,width) if forward else (layer,q,p,width))
        current=b if current==a else a;previous_edge=j
    track_edges={j for j,e in enumerate(graph.edges) if e[3]=='track'}
    if visited!=track_edges:return {'ok':False,'detail':'extra copper outside terminal path','length':None}
    return {'ok':True,'detail':'','length':length,'ordered_pieces':ordered}


def sharpest_corner_deg(graph):
    """Largest direction change at any node joining exactly two tracks on one layer (0 = straight on)."""
    worst = 0.0
    tracks_at = {}
    for a, b, _, kind, extra in graph.edges:
        if kind == "track":
            tracks_at.setdefault(a, []).append((extra[1], extra[2]))
            tracks_at.setdefault(b, []).append((extra[1], extra[2]))
    for node_index, pieces in tracks_at.items():
        if len(pieces) != 2 or graph.nodes[node_index][2] > 0:     # a turn inside a via land is not a bend
            continue
        point = graph.nodes[node_index][1]
        directions = []
        for start, end in pieces:
            other = end if math.dist(point, start) < math.dist(point, end) else start
            directions.append(math.atan2(other[1] - point[1], other[0] - point[0]))
        between = abs((directions[0] - directions[1] + math.pi) % (2 * math.pi) - math.pi)
        worst = max(worst, 180.0 - math.degrees(between))
    return worst


# --- stated construction rules ---------------------------------------------------------------------------------------

def jog_run_lengths(graph, routing_layer):
    """Total length of each connected run of track pieces on layers other than the routing layer."""
    parent = {}

    def find(node):
        while parent.setdefault(node, node) != node:
            node = parent[node]
        return node
    runs = {}
    for a, b, length, kind, extra in graph.edges:
        if kind == "track" and extra[0] != routing_layer:
            parent[find(a)] = find(b)
    for a, b, length, kind, extra in graph.edges:
        if kind == "track" and extra[0] != routing_layer:
            key = (extra[0], find(a))
            runs[key] = runs.get(key, 0.0) + length
    return runs


def new_via_problems(board, starter_vias, layer_order, microvia, min_centre_distance, forbidden_spans):
    """Added vias must be laser microvias of the stated size between two adjacent copper layers (not through the
    core), and no two vias whose spans share a copper layer may be closer than the stagger distance."""
    vias = [(layer_name(board, v.TopLayer()), layer_name(board, v.BottomLayer()), point_mm(v.GetPosition()),
             mm(v.GetWidth(v.TopLayer())), mm(v.GetDrillValue()), v.GetNetname()) for v in board.GetTracks()
            if v.GetClass() == "PCB_VIA"]
    locked = set(starter_vias)

    def is_locked(via):
        top, bottom, position, pad, drill, net = via
        return ("via", position, pad, drill, top, bottom, net) in locked

    problems = []
    for via in vias:
        top, bottom, position, pad, drill, net = via
        if is_locked(via):
            continue
        adjacent = abs(layer_order.index(bottom) - layer_order.index(top)) == 1
        sized = abs(pad - microvia["pad"]) <= 0.001 and abs(drill - microvia["drill"]) <= 0.001
        if not adjacent or not sized or [top, bottom] in forbidden_spans:
            problems.append(f"{net} via {top}-{bottom} {pad:.3f}/{drill:.3f} mm at ({position[0]:.3f},{position[1]:.3f})")
    for i, first in enumerate(vias):
        for second in vias[i + 1:]:
            first_layers = set(layer_order[layer_order.index(first[0]):layer_order.index(first[1]) + 1])
            second_layers = set(layer_order[layer_order.index(second[0]):layer_order.index(second[1]) + 1])
            close = math.dist(first[2], second[2]) < min_centre_distance - 0.001
            if first_layers & second_layers and close and not (is_locked(first) and is_locked(second)):
                problems.append(f"vias at ({first[2][0]:.3f},{first[2][1]:.3f}) and ({second[2][0]:.3f},{second[2][1]:.3f}) "
                                f"are stacked / not staggered")
    return problems


def track_length(record):
    """Length of a track record; arcs by their arc length through the mid point."""
    kind, start, end, middle = record[0], record[1], record[2], record[3]
    if kind != "arc" or middle is None:
        return math.dist(start, end)
    chord = math.dist(start, end)
    sagitta_side = math.dist(start, middle) + math.dist(middle, end)
    return max(chord, sagitta_side + (sagitta_side - chord) / 3.0)       # Huygens' approximation of the arc


def gnd_jog_problems(board, starter_tracks, max_run):
    """Added GND tracks: each connected run on a layer at most max_run long in total, and every free end of a run
    inside a GND via land (a jog connects GND vias; it is not a guard trace or a stub)."""
    locked = set(starter_tracks)
    added = [record for record in (track_record(board, t) for t in board.GetTracks() if t.GetClass() != "PCB_VIA")
             if record[-1] == GND_NET and record not in locked]
    gnd_vias = [(layer_name(board, v.TopLayer()), layer_name(board, v.BottomLayer()), point_mm(v.GetPosition()),
                 mm(v.GetWidth(v.TopLayer())) / 2) for v in board.GetTracks()
                if v.GetClass() == "PCB_VIA" and v.GetNetname() == GND_NET]
    runs = _connected_runs(added)
    problems = []
    for layer, records in runs:
        total = sum(track_length(r) for r in records)
        if total > max_run + 0.001:
            problems.append(f"GND jog run of {total:.3f} mm on {layer}")
        ends = [p for r in records for p in (r[1], r[2])]
        free_ends = [p for p in ends if sum(math.dist(p, q) <= ENDPOINT_TOLERANCE for q in ends) == 1]
        for point in free_ends:
            width = records[0][4]
            if not any(layer in (top, bottom) and math.dist(point, position) <= radius + width / 2
                       for top, bottom, position, radius in gnd_vias):
                problems.append(f"GND jog end ({point[0]:.3f},{point[1]:.3f}) on {layer} not on a GND via")
    return problems


def _connected_runs(records):
    """Group track records that touch end to end on the same layer: [(layer, [records])]."""
    runs = []
    for record in records:
        joined = [run for run in runs if run[0] == record[5] and any(
            math.dist(p, q) <= ENDPOINT_TOLERANCE for r in run[1] for p in (r[1], r[2]) for q in (record[1], record[2]))]
        merged = (record[5], [record] + [r for run in joined for r in run[1]])
        runs = [run for run in runs if run not in joined] + [merged]
    return runs


# --- coupling, impedance and the reference planes, sampled along the route ------------------------------------------

SAMPLE_STEP = 0.005
OUT_OF_BAND_WINDOW = 0.5          # mm: out-of-band length is also bounded inside any window this long
UNEQUAL_WIDTH_TOLERANCE = 0.001
CROSS_SECTION_STEP = 0.0025       # reference-plane probes every 2.5 um across the trace and its margins


def route_samples(ordered_pieces, routing_layer):
    """(point, direction, width, distance along the route) every SAMPLE_STEP on the routing layer, in travel order."""
    samples, travelled = [], 0.0
    for layer, start, end, width in ordered_pieces:
        length = math.dist(start, end)
        if layer != routing_layer or length <= 0:
            travelled += length
            continue
        direction = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
        count = max(1, int(length / SAMPLE_STEP))
        for k in range(count):
            t = (k + 0.5) / count
            samples.append(((start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t), direction,
                            width, travelled + length * t))
        travelled += length
    return samples


MAX_SAMPLE_STEP = 0.05           # a gap in the samples (another layer) never counts as more than this


def coupling_report(own_samples, partner_pieces, stack, band, max_gap, arm_z0, arm_max_reflection):
    """Along one net, per impedance regime: where coupled (edge gap <= max_gap), the local differential impedance
    against `band` (unequal P/N widths count as out of band: the symmetric solve cannot vouch for them); where
    uncoupled, the arm's single-ended impedance against `arm_z0` (|reflection| > arm_max_reflection is a gross
    mismatch). Returns the coupled fraction and, per regime, the worst mismatched length in any OUT_OF_BAND_WINDOW."""
    coupled_length, impedances = 0.0, []
    coupled_bad, arm_bad = [], []                    # (start, end) along the route
    previous_distance = None
    for point, _, width, distance_along in own_samples:
        step = SAMPLE_STEP if previous_distance is None else min(distance_along - previous_distance, MAX_SAMPLE_STEP)
        previous_distance = distance_along
        interval = (distance_along - step / 2, distance_along + step / 2)
        nearest = min(((point_segment_distance(point, s, e), w) for _, s, e, w in partner_pieces), default=None)
        gap = nearest[0] - (width + nearest[1]) / 2 if nearest else math.inf
        if gap > max_gap:
            if arm_outside_match(point, width, _single_ended_z(width, stack), stack, arm_z0, arm_max_reflection):
                arm_bad.append(interval)
            continue
        coupled_length += step
        z_diff = _differential_z((width + nearest[1]) / 2, gap, stack)
        impedances.append(z_diff)
        widths_match = abs(width - nearest[1]) <= UNEQUAL_WIDTH_TOLERANCE
        if not (band[0] <= z_diff <= band[1] and widths_match):
            coupled_bad.append(interval)
    route_length = own_samples[-1][3] - own_samples[0][3] + SAMPLE_STEP if own_samples else 0.0
    return {"coupled_length": coupled_length, "route_length": route_length,
            "coupled_out_of_band_in_window": worst_window_length(coupled_bad, OUT_OF_BAND_WINDOW),
            "arm_mismatch_in_window": worst_window_length(arm_bad, OUT_OF_BAND_WINDOW),
            "median_z": sorted(impedances)[len(impedances) // 2] if impedances else None}


_impedance_cache = {}


def _differential_z(half_sum_width, gap, stack):
    import zdiff2d
    key = ("diff", round(half_sum_width, 4), round(max(gap, 0.001), 4))
    if key not in _impedance_cache:
        _impedance_cache[key] = zdiff2d.differential_impedance(
            key[1], key[2], stack["copper_thickness"], stack["dielectric_below"], stack["dielectric_above"],
            stack["dk"])["z_diff_ohm"]
    return _impedance_cache[key]


def _single_ended_z(width, stack):
    import zdiff2d
    key = ("single", round(width, 4))
    if key not in _impedance_cache:
        _impedance_cache[key] = zdiff2d.single_ended_impedance(
            key[1], stack["copper_thickness"], stack["dielectric_below"], stack["dielectric_above"],
            stack["dk"])["z0_ohm"]
    return _impedance_cache[key]


def arm_outside_match(point, width, solid_z, stack, reference_z, max_reflection):
    """Whether an uncoupled arm is a gross mismatch against `reference_z` (|reflection| > max_reflection).
    v3 (Astra's arm bound): inside the vent field the planes are slotted, which raises a wide arm's impedance; there a
    low solid-plane estimate counts only if the conservative upper bound (both near planes gone, air above, next solid
    plane L5 below) is also below the floor."""
    lower = reference_z * (1 - max_reflection) / (1 + max_reflection)
    upper = reference_z * (1 + max_reflection) / (1 - max_reflection)
    if solid_z > upper:
        return True
    if solid_z >= lower:
        return False
    left, right = stack["vent_extent_x_mm"]
    if not left <= point[0] <= right:
        return True
    return _open_top_arm_z(width, stack) < lower


def _open_top_arm_z(width, stack):
    import zdiff2d
    key = ("open_top", round(width, 4))
    if key not in _impedance_cache:
        _impedance_cache[key] = zdiff2d.single_ended_impedance(
            key[1], stack["copper_thickness"], stack["l3_to_l5_face_mm"], 0.0, stack["dk"],
            structure="microstrip")["z0_ohm"]
    return _impedance_cache[key]


def worst_window_length(intervals, window):
    """The largest total length of `intervals` (start, end) inside any window of length `window`, clipping each
    interval at the window ends. The maximum is reached with the window starting at some interval start."""
    worst = 0.0
    for window_start, _ in intervals:
        window_end = window_start + window
        covered = sum(max(0.0, min(end, window_end) - max(start, window_start)) for start, end in intervals)
        worst = max(worst, covered)
    return min(worst, window)


LOCKED_HOLE_PREFIX = "ANTIPAD_"    # the maker's degassing holes (locked rule areas) are never exempt


def reference_plane_support(board, samples, plane_layers, own_via_points, exclusion_radius):
    """For one leg's samples, per reference plane: the along-route intervals where the trace METAL (its full width)
    lacks filled GND copper under it. Near the route's own transition vias (`exclusion_radius`) the plane relief is
    expected, so a miss there counts only if it lies inside a locked degassing hole. Also returns how many samples
    lack copper within one trace width beyond the edges (informational halo)."""
    zones = _plane_zones(board, plane_layers)
    holes = _locked_hole_polygons(board, plane_layers)
    unsupported = {layer: [] for layer in plane_layers}
    halo_samples, previous_distance = 0, None
    for point, direction, width, distance_along in samples:
        step = SAMPLE_STEP if previous_distance is None else min(distance_along - previous_distance, MAX_SAMPLE_STEP)
        previous_distance = distance_along
        is_near_own_via = False  # no target-via relief is exempt in this via-free task
        metal_probes = _cross_section(point, direction, width / 2)
        for layer in plane_layers:
            misses = [p for p in metal_probes if not _has_copper(zones[layer], layer, p)]
            if is_near_own_via:
                misses = [p for p in misses if any(point_in_polygon(p, hole) for hole in holes[layer])]
            if misses:
                unsupported[layer].append((distance_along - step / 2, distance_along + step / 2))
        halo = _cross_section(point, direction, width / 2 + width)
        if not is_near_own_via and any(not _has_copper(zones[layer], layer, p) for layer in plane_layers for p in halo):
            halo_samples += 1
    return {"unsupported": unsupported, "halo_samples": halo_samples}


def _plane_zones(board, plane_layers):
    zones = {layer: [] for layer in plane_layers}
    for zone in board.Zones():
        if zone.GetIsRuleArea() or zone.GetNetname() != GND_NET:
            continue
        for layer_id in zone.GetLayerSet().Seq():
            if layer_name(board, layer_id) in zones:
                zones[layer_name(board, layer_id)].append(zone)
    return zones


def _locked_hole_polygons(board, plane_layers):
    holes = {layer: [] for layer in plane_layers}
    for zone in board.Zones():
        if not zone.GetIsRuleArea() or not str(zone.GetZoneName()).startswith(LOCKED_HOLE_PREFIX):
            continue
        for layer_id in zone.GetLayerSet().Seq():
            if layer_name(board, layer_id) in holes:
                holes[layer_name(board, layer_id)].append(zone_polygon(board, zone))
    return holes


def _cross_section(point, direction, half_span):
    normal = (-direction[1], direction[0])
    count = max(2, int(2 * half_span / CROSS_SECTION_STEP))
    return [(point[0] + normal[0] * (-half_span + k * 2 * half_span / count),
             point[1] + normal[1] * (-half_span + k * 2 * half_span / count)) for k in range(count + 1)]


def _has_copper(layer_zones, layer, probe):
    layer_id = next(i for i, name in STANDARD_COPPER_NAMES.items() if name == layer)
    vector = pcbnew.VECTOR2I(int(round(probe[0] * NM_PER_MM)), int(round(probe[1] * NM_PER_MM)))
    return any(zone.HitTestFilledArea(layer_id, vector) for zone in layer_zones)


def reference_plane_gaps(board, samples, plane_layers, own_via_points, exclusion_radius):
    """Samples where filled GND copper is missing on a reference plane under the trace or one trace width beyond
    either edge (degassing holes, voids, antipads, plane edges), away from the route's own transition vias."""
    zones = [(z, layer) for layer in plane_layers for z in board.Zones()
             if not z.GetIsRuleArea() and z.GetNetname() == GND_NET and layer in
             [layer_name(board, l) for l in z.GetLayerSet().Seq()]]
    missing = []
    for point, direction, width, _ in samples:
        if any(math.dist(point, via_point) <= exclusion_radius for via_point in own_via_points):
            continue
        normal = (-direction[1], direction[0])
        half_span = width / 2 + width
        count = int(2 * half_span / CROSS_SECTION_STEP)
        probes = [(point[0] + normal[0] * (-half_span + k * 2 * half_span / count),
                   point[1] + normal[1] * (-half_span + k * 2 * half_span / count)) for k in range(count + 1)]
        for layer in plane_layers:
            layer_zones = [z for z, zone_layer in zones if zone_layer == layer]
            layer_id = next(i for i, name in STANDARD_COPPER_NAMES.items() if name == layer)
            for probe in probes:
                vector = pcbnew.VECTOR2I(int(round(probe[0] * NM_PER_MM)), int(round(probe[1] * NM_PER_MM)))
                if not any(z.HitTestFilledArea(layer_id, vector) for z in layer_zones):
                    missing.append((layer, probe))
                    break
    return missing


def missing_return_vias(board, target_nets, hops, radius):
    """Target vias on a listed span without a GND via of the same span within `radius`."""
    vias = [(layer_name(board, v.TopLayer()), layer_name(board, v.BottomLayer()), point_mm(v.GetPosition()),
             v.GetNetname()) for v in board.GetTracks() if v.GetClass() == "PCB_VIA"]
    missing = []
    for top, bottom, position, net in vias:
        if net not in target_nets or (top, bottom) not in hops:
            continue
        has_return = any(g_net == GND_NET and (g_top, g_bottom) == (top, bottom) and math.dist(position, g_pos) <= radius
                         for g_top, g_bottom, g_pos, g_net in vias)
        if not has_return:
            missing.append(f"{net} via {top}-{bottom} at ({position[0]:.3f},{position[1]:.3f})")
    return missing


def ball_cutout_coverage(board, ball_pads, cutout_layer):
    """Smallest fraction of a target ball pad's area that lies inside a copper-pour keep-out on cutout_layer."""
    keepouts = pour_keepouts(board, cutout_layer)
    worst = 1.0
    for centre, radius in ball_pads:
        inside = total = 0
        for i in range(BALL_COVERAGE_SAMPLES):
            for j in range(BALL_COVERAGE_SAMPLES):
                x = centre[0] - radius + 2 * radius * (i + 0.5) / BALL_COVERAGE_SAMPLES
                y = centre[1] - radius + 2 * radius * (j + 0.5) / BALL_COVERAGE_SAMPLES
                if math.dist((x, y), centre) > radius:
                    continue
                total += 1
                inside += any(point_in_polygon((x, y), polygon) for polygon in keepouts)
        worst = min(worst, inside / total if total else 0.0)
    return worst
