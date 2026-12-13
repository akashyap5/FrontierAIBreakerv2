"""A KiCad board as shapely geometry: copper per layer tagged with its net, clearance rules, and saving edits."""

import glob
import json
import math
import os

import pcbnew
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

NM_PER_MM = 1e6
ARC_PIECE_DEG = 5.0              # arcs become chords of at most this sweep (sagitta < 0.1 % of the radius)
DEFAULT_VIA_DIAMETER_MM = 0.45   # used when a via reports no pad size on a layer
CIRCLE_SEGMENTS = 16             # quarter-circle resolution when buffering round copper
DEFAULT_CLASS = "Default"
BOARD_ENV = "PCB_BOARD"          # board path when --board is not given


def mm(value_nm):
    return value_nm / NM_PER_MM


def nm(value_mm):
    return int(round(value_mm * NM_PER_MM))


def xy(vector):
    return (mm(vector.x), mm(vector.y))


def find_board_path(board_argument):
    """The board to work on: --board, else $PCB_BOARD, else the only .kicad_pcb in the current folder."""
    if board_argument:
        return board_argument
    if os.environ.get(BOARD_ENV):
        return os.environ[BOARD_ENV]
    candidates = glob.glob("*.kicad_pcb")
    if len(candidates) != 1:
        raise SystemExit(f"give --board (found {len(candidates)} .kicad_pcb files here)")
    return candidates[0]


class CopperItem:
    """One piece of copper on one layer: a track, arc, via land, pad or keep-out, with its true outline."""

    def __init__(self, kind, net, layer, shape, label, item=None):
        self.kind, self.net, self.layer, self.shape, self.label, self.item = kind, net, layer, shape, label, item


class Board:
    """The loaded board, its copper as geometry per layer, and the project's clearance rules."""

    def __init__(self, path, should_load_zones=False):
        self.path = os.path.abspath(path)
        self.pcb = pcbnew.LoadBoard(self.path)
        self.copper_layers = [self.pcb.GetLayerName(layer) for layer in self.pcb.GetEnabledLayers().CuStack()]
        self.layer_ids = {name: self.pcb.GetLayerID(name) for name in self.copper_layers}
        self.rules = ClearanceRules(self.path, self.pcb)
        self.items = collect_tracks(self) + collect_vias(self) + collect_pads(self) + collect_keepouts(self)
        self.zone_fills = collect_zone_fills(self) if should_load_zones else {}
        self.outline = board_outline(self.pcb)
        self.index_by_layer = {}

    def items_on(self, layer):
        return [item for item in self.items if item.layer == layer]

    def index(self, layer):
        """A spatial index of the layer's copper (built once per layer)."""
        if layer not in self.index_by_layer:
            layer_items = self.items_on(layer)
            self.index_by_layer[layer] = (STRtree([item.shape for item in layer_items]), layer_items)
        return self.index_by_layer[layer]

    def nearby(self, layer, shape, distance_mm):
        """Copper on the layer within distance_mm of the shape."""
        tree, layer_items = self.index(layer)
        return [layer_items[i] for i in tree.query(shape, predicate="dwithin", distance=distance_mm)]

    def net_pads(self, net_name):
        return [item for item in self.items if item.kind == "pad" and item.net == net_name]

    def save(self):
        pcbnew.SaveBoard(self.path, self.pcb)


def chord_points(start, mid, end):
    """Points along the circle through start, mid and end (a KiCad arc), start and end included."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    determinant = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(determinant) < 1e-12:
        return [start, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / determinant
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / determinant
    radius = math.hypot(ax - ux, ay - uy)
    angle_start, angle_mid, angle_end = (math.atan2(y - uy, x - ux) for x, y in (start, mid, end))
    sweep = (angle_end - angle_start) % (2 * math.pi)
    if (angle_mid - angle_start) % (2 * math.pi) > sweep:
        sweep -= 2 * math.pi
    count = max(1, int(math.ceil(abs(math.degrees(sweep)) / ARC_PIECE_DEG)))
    points = [(ux + radius * math.cos(angle_start + sweep * k / count), uy + radius * math.sin(angle_start + sweep * k / count))
              for k in range(count + 1)]
    points[0], points[-1] = start, end
    return points


def track_centerline(track):
    """The track's centre line as points (arcs as chords)."""
    if track.GetClass() == "PCB_ARC":
        return chord_points(xy(track.GetStart()), xy(track.GetMid()), xy(track.GetEnd()))
    return [xy(track.GetStart()), xy(track.GetEnd())]


def collect_tracks(board):
    items = []
    for track in board.pcb.GetTracks():
        if track.GetClass() == "PCB_VIA":
            continue
        layer = board.pcb.GetLayerName(track.GetLayer())
        points = track_centerline(track)
        line = LineString(points) if points[0] != points[-1] or len(points) > 2 else Point(points[0])
        shape = line.buffer(mm(track.GetWidth()) / 2, quad_segs=CIRCLE_SEGMENTS)
        items.append(CopperItem("track", track.GetNetname(), layer, shape, "track", track))
    return items


def via_layers(board, via):
    """Copper layers a via spans, top to bottom."""
    top, bottom = board.pcb.GetLayerName(via.TopLayer()), board.pcb.GetLayerName(via.BottomLayer())
    names = board.copper_layers
    return names[names.index(top):names.index(bottom) + 1]


def collect_vias(board):
    items = []
    for via in board.pcb.GetTracks():
        if via.GetClass() != "PCB_VIA":
            continue
        for layer in via_layers(board, via):
            diameter = mm(via.GetWidth(board.layer_ids[layer])) or DEFAULT_VIA_DIAMETER_MM
            shape = Point(xy(via.GetPosition())).buffer(diameter / 2, quad_segs=CIRCLE_SEGMENTS)
            items.append(CopperItem("via", via.GetNetname(), layer, shape, f"via d{diameter:.3f}", via))
    return items


def poly_set_to_shapely(poly_set):
    """A KiCad SHAPE_POLY_SET as one shapely geometry (outlines with their holes)."""
    polygons = []
    for outline_index in range(poly_set.OutlineCount()):
        outline = poly_set.Outline(outline_index)
        shell = [xy(outline.CPoint(i)) for i in range(outline.PointCount())]
        holes = []
        for hole_index in range(poly_set.HoleCount(outline_index)):
            hole = poly_set.Hole(outline_index, hole_index)
            holes.append([xy(hole.CPoint(i)) for i in range(hole.PointCount())])
        if len(shell) >= 3:
            polygons.append(Polygon(shell, holes).buffer(0))
    return unary_union(polygons) if polygons else Polygon()


def collect_pads(board):
    items = []
    for footprint in board.pcb.GetFootprints():
        reference = footprint.GetReference()
        for pad in footprint.Pads():
            for layer_id in pad.GetLayerSet().CuStack():
                layer = board.pcb.GetLayerName(layer_id)
                shape = poly_set_to_shapely(pad.GetEffectivePolygon(layer_id, pcbnew.ERROR_INSIDE))
                if not shape.is_empty:
                    items.append(CopperItem("pad", pad.GetNetname(), layer, shape, f"{reference}.{pad.GetNumber()}", pad))
    return items


def collect_keepouts(board):
    """Rule areas that forbid tracks or vias, as 'keepout' items on each of their copper layers."""
    items = []
    for zone in board.pcb.Zones():
        if not zone.GetIsRuleArea() or not (zone.GetDoNotAllowTracks() or zone.GetDoNotAllowVias()):
            continue
        shape = poly_set_to_shapely(zone.Outline())
        for layer_id in zone.GetLayerSet().CuStack():
            items.append(CopperItem("keepout", "", board.pcb.GetLayerName(layer_id), shape, zone.GetZoneName() or "keepout"))
    return items


def collect_zone_fills(board):
    """{layer: [(net, filled geometry)]} for copper zones (planes and pours), as last filled."""
    fills = {}
    for zone in board.pcb.Zones():
        if zone.GetIsRuleArea():
            continue
        for layer_id in zone.GetLayerSet().CuStack():
            shape = poly_set_to_shapely(zone.GetFilledPolysList(layer_id))
            if not shape.is_empty:
                fills.setdefault(board.pcb.GetLayerName(layer_id), []).append((zone.GetNetname(), shape))
    return fills


def board_outline(pcb):
    outline = pcbnew.SHAPE_POLY_SET()
    pcb.GetBoardPolygonOutlines(outline)
    return poly_set_to_shapely(outline)


class ClearanceRules:
    """Net-to-net clearance from the project's net classes (KiCad DRC with the .kicad_dru rules has the last word)."""

    def __init__(self, board_path, pcb):
        self.board_minimum_mm = mm(pcb.GetDesignSettings().m_MinClearance)
        self.class_clearance_mm, self.net_class = {}, {}
        project_path = os.path.splitext(board_path)[0] + ".kicad_pro"
        if os.path.exists(project_path):
            self.read_project(json.load(open(project_path)))

    def read_project(self, project):
        settings = project.get("net_settings", {})
        for net_class in settings.get("classes", []):
            self.class_clearance_mm[net_class["name"]] = net_class.get("clearance", 0)
        self.net_class.update(settings.get("netclass_assignments") or {})
        self.patterns = [(entry["pattern"], entry["netclass"]) for entry in settings.get("netclass_patterns") or []]

    def class_of(self, net):
        if net in self.net_class:
            assigned = self.net_class[net]
            return assigned[0] if isinstance(assigned, list) else assigned
        for pattern, net_class in getattr(self, "patterns", []):
            if glob_match(pattern, net):
                return net_class
        return DEFAULT_CLASS

    def clearance(self, net_a, net_b):
        """Required copper-to-copper gap between two nets (mm)."""
        values = [self.board_minimum_mm] + [self.class_clearance_mm.get(self.class_of(net), 0) for net in (net_a, net_b) if net]
        return max(values)


def glob_match(pattern, name):
    import fnmatch
    return fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(name.lstrip("/"), pattern.lstrip("/"))
