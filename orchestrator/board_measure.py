"""Where on a board two pieces of copper are too close, overlap, or how far along a net's route a place is.

The graders cut their records short (the first few points of a violation, or the start of the track it is on), so
the board viewer measures the whole place again with the graders' definitions.
"""
import math

from orchestrator.board_copper import ALL_COPPER

SAMPLE_STEP_MM = 0.02               # as the graders sample
SAME_PLACE_MM = 1.5                 # violations closer than this are one problem
STRETCH_JOIN_MM = 0.08              # samples this close belong to one unbroken stretch
SEARCH_MARGIN_MM = 1.5              # other copper farther than this from a sample cannot be too close
TOP_LAYER = "F.Cu"                  # most graders count a via on its first layer only
VIAS_ON_ALL_LAYERS = "foreign[layer_name_i]"                   # source of the graders that count it on every layer
PADS_AS_POINTS = "math.sqrt(max(pad.GetBoundingBox()"          # ...and of those whose pads shrink to their centre
GRID_CELL_MM = 2.0                  # cell size of the lookup grid for nearby tracks
JOINT_MM = 0.01                     # track ends this close are joined
TOUCH_MM = 1e-9
POWER_NET_WORDS = ("GND", "VSS", "VCC", "VDD", "VBUS", "+3V3", "+5V", "+1V8", "3V3", "5V", "1V8", "VIN", "VOUT", "DRAIN", "POE")
PAIR_ENDINGS = {"P": "N", "N": "P", "+": "-", "-": "+"}


def is_signal(net):
    """Whether a net is a signal, as the graders decide (not ground or power)."""
    return bool(net) and not any(word in net.upper() for word in POWER_NET_WORDS)


def pair_partner(net):
    """The other leg of a differential net, or None."""
    return net[:-1] + PAIR_ENDINGS[net[-1]] if net and net[-1] in PAIR_ENDINGS else None


# ---- too close ---------------------------------------------------------------------------------------------
def close_samples(board, net, layer, required_mm, neighbour_rule):
    """Every sample of a net on a layer whose gap to another signal is under required_mm:
    [{gap_mm, place, nearest, other, is_pad, half_widths_mm, length_mm}]."""
    own_nets = (net, pair_partner(net))
    if layer not in board.signal_grids:
        board.signal_grids[layer] = signal_grid(board, layer, neighbour_rule)
    grid = board.signal_grids[layer]
    found = []
    for track in board.tracks_on(layer, {net}):
        for start, end in zip(track["points"], track["points"][1:]):
            nearby = [other for other in pieces_near(grid, start, end) if other[0]["net"] not in own_nets
                      and boxes_touch(start, end, other[1], other[2], SEARCH_MARGIN_MM)]
            found += close_samples_on(track, start, end, nearby, required_mm) if nearby else []
    return found


class NeighbourRule:
    """What a grader counts as neighbouring copper besides tracks, read from its source."""

    def __init__(self, grader_text):
        self.counts_vias_on_all_layers = VIAS_ON_ALL_LAYERS in grader_text
        self.counts_pad_centres = PADS_AS_POINTS in grader_text


def neighbours_on(board, layer, neighbour_rule):
    """Everything on a layer the grader measures to, in the form of tracks (vias and pads as single points)."""
    neighbours = list(board.tracks_on(layer))
    if layer == TOP_LAYER or neighbour_rule.counts_vias_on_all_layers:
        neighbours += [{"net": via["net"], "width_mm": via["diameter_mm"], "points": [via["centre"]] * 2} for via in board.vias]
    if neighbour_rule.counts_pad_centres:
        neighbours += [{"net": pad["net"], "width_mm": 0, "points": [pad["centre"]] * 2, "is_pad": True} for pad in board.pad_shapes
                       if layer in pad["layers"] or ALL_COPPER in pad["layers"]]
    return neighbours


def signal_grid(board, layer, neighbour_rule):
    """{(column, row): the signal pieces [(track, start, end)] that pass within SEARCH_MARGIN_MM of the cell}."""
    grid = {}
    for track in neighbours_on(board, layer, neighbour_rule):
        if is_signal(track["net"]):
            for start, end in zip(track["points"], track["points"][1:]):
                for cell in cells_around(start, end, SEARCH_MARGIN_MM):
                    grid.setdefault(cell, []).append((track, start, end))
    return grid


def pieces_near(grid, start, end):
    """The grid's pieces in the cells a straight piece touches, each once."""
    return {id(piece): piece for cell in cells_around(start, end, 0) for piece in grid.get(cell, [])}.values()


def cells_around(start, end, margin_mm):
    """The grid cells that the box around a straight piece, grown by margin_mm, covers."""
    columns, rows = ((math.floor((min(start[k], end[k]) - margin_mm) / GRID_CELL_MM), math.floor((max(start[k], end[k]) + margin_mm) / GRID_CELL_MM)) for k in (0, 1))
    return [(column, row) for column in range(columns[0], columns[1] + 1) for row in range(rows[0], rows[1] + 1)]


def close_samples_on(track, start, end, nearby, required_mm):
    """close_samples for one straight piece."""
    length_mm = math.dist(start, end)
    steps = max(1, int(length_mm / SAMPLE_STEP_MM))
    found = []
    for i in range(steps + 1):
        place = tuple(start[k] + (end[k] - start[k]) * i / steps for k in (0, 1))
        gap_mm, nearest, other = min(((*gap_to(place, track, other), other[0]) for other in nearby), key=lambda row: row[0])
        if gap_mm + TOUCH_MM < required_mm:
            found.append({"gap_mm": gap_mm, "place": place, "nearest": nearest, "other": other["net"], "is_pad": other.get("is_pad", False),
                          "half_widths_mm": (track["width_mm"] / 2, other["width_mm"] / 2), "length_mm": length_mm / steps})
    return found


def gap_to(place, track, other):
    """(edge-to-edge gap, nearest centreline point) from a place on a track to another track's piece."""
    nearest = nearest_on(place, other[1], other[2])
    return math.dist(place, nearest) - (track["width_mm"] + other[0]["width_mm"]) / 2, nearest


# ---- overlaps on neighbouring layers -----------------------------------------------------------------------
def overlaps(board, net, layer, adjacent, own_nets):
    """Places where another signal's track on the adjacent layer lies over or under this net's track:
    [{other, outline, centre, angle_deg}]. own_nets are left out as `other`."""
    found = []
    for track in board.tracks_on(layer, {net}):
        for other in board.tracks_on(adjacent):
            if other["net"] in own_nets or not is_signal(other["net"]):
                continue
            for start, end in zip(track["points"], track["points"][1:]):
                for other_start, other_end in zip(other["points"], other["points"][1:]):
                    if not boxes_touch(start, end, other_start, other_end, track["width_mm"] + other["width_mm"]):
                        continue
                    outline = shared_copper(strip(start, end, track["width_mm"]), strip(other_start, other_end, other["width_mm"]))
                    if len(outline) > 2:
                        found.append({"other": other["net"], "outline": outline, "centre": middle_of(outline),
                                      "angle_deg": crossing_angle_deg(start, end, other_start, other_end)})
    return found


def strip(start, end, width_mm):
    """The rectangle a straight track piece covers, with its ends extended by half its width."""
    length_mm, half = math.dist(start, end) or TOUCH_MM, width_mm / 2
    along = ((end[0] - start[0]) / length_mm * half, (end[1] - start[1]) / length_mm * half)
    across = (-along[1], along[0])
    return [(start[0] - along[0] + across[0], start[1] - along[1] + across[1]), (end[0] + along[0] + across[0], end[1] + along[1] + across[1]),
            (end[0] + along[0] - across[0], end[1] + along[1] - across[1]), (start[0] - along[0] - across[0], start[1] - along[1] - across[1])]


def shared_copper(outline, by):
    """The outline two strips have in common, or [] when they do not overlap (by is convex)."""
    by = by[::-1] if signed_area(by) < 0 else by
    for i, edge_start in enumerate(by):
        edge_end, kept = by[(i + 1) % len(by)], []
        for j, corner in enumerate(outline):
            following = outline[(j + 1) % len(outline)]
            side, following_side = (side_of(edge_start, edge_end, p) for p in (corner, following))
            if side >= 0:
                kept.append(corner)
            if side * following_side < 0:
                share = side / (side - following_side)
                kept.append(tuple(corner[k] + (following[k] - corner[k]) * share for k in (0, 1)))
        outline = kept
    return outline


# ---- along the route ---------------------------------------------------------------------------------------
def route_from(board, net, near_points):
    """The net's track pieces in order from the end nearest to near_points: [(layer, start, end)], or [] when the
    tracks do not make one chain."""
    pieces = [(track["layer"], track["points"]) for track in board.tracks if track["net"] == net]
    ends = [place for _, points in pieces for place in (points[0], points[-1])]
    loose_ends = [place for place in ends if sum(math.dist(place, other) < JOINT_MM for other in ends) == 1]
    if not loose_ends or not near_points:
        return []
    here = min(loose_ends, key=lambda place: min(math.dist(place, near) for near in near_points))
    ordered = []
    while pieces:
        index = next((i for i, (_, points) in enumerate(pieces) if min(math.dist(here, points[0]), math.dist(here, points[-1])) < JOINT_MM), None)
        if index is None:
            return []
        layer, points = pieces.pop(index)
        points = points if math.dist(here, points[0]) < JOINT_MM else points[::-1]
        ordered += [(layer, start, end) for start, end in zip(points, points[1:])]
        here = points[-1]
    return ordered


def route_stretch(route, start_mm, end_mm):
    """The points of a route between two distances along it."""
    points, travelled_mm = [], 0.0
    for _, start, end in route:
        length_mm = math.dist(start, end)
        if travelled_mm + length_mm >= start_mm and travelled_mm <= end_mm and length_mm > 0:
            shares = [min(1, max(0, (limit - travelled_mm) / length_mm)) for limit in (start_mm, end_mm)]
            points += [tuple(start[k] + (end[k] - start[k]) * share for k in (0, 1)) for share in shares]
        travelled_mm += length_mm
    return points


# ---- plane geometry ----------------------------------------------------------------------------------------
def nearest_on(place, start, end):
    """The point of a straight piece nearest to a place."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    share = 0 if length_squared == 0 else max(0, min(1, ((place[0] - start[0]) * dx + (place[1] - start[1]) * dy) / length_squared))
    return (start[0] + share * dx, start[1] + share * dy)


def boxes_touch(start, end, other_start, other_end, margin_mm):
    """Whether the bounding boxes of two pieces come within margin_mm of each other."""
    return all(min(start[k], end[k]) - margin_mm <= max(other_start[k], other_end[k])
               and max(start[k], end[k]) + margin_mm >= min(other_start[k], other_end[k]) for k in (0, 1))


def side_of(start, end, place):
    """Positive when place is left of the line from start to end."""
    return (end[0] - start[0]) * (place[1] - start[1]) - (end[1] - start[1]) * (place[0] - start[0])


def signed_area(outline):
    """Twice the outline's area, positive when it is counter-clockwise."""
    return sum(outline[i - 1][0] * corner[1] - corner[0] * outline[i - 1][1] for i, corner in enumerate(outline))


def middle_of(points):
    """The average of some points."""
    return tuple(sum(p[k] for p in points) / len(points) for k in (0, 1))


def crossing_angle_deg(start, end, other_start, other_end):
    """The angle between two pieces, 0 (parallel) to 90 (square)."""
    turn = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]) - math.atan2(other_end[1] - other_start[1], other_end[0] - other_start[0])) % 180
    return min(turn, 180 - turn)
