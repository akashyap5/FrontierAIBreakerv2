"""Generate the substrate board of the pkg_substrate_route task as KiCad text (s-expression, KiCad 7 format, which
KiCad 9 reads). One function builds the full copper path of a differential pair (bump -> staggered microvias ->
L3 stripline in the degassing-hole channels -> microvias -> core PTH -> staggered microvias -> ball pad) together
with its GND return vias, so the finished aggressor pair and the golden route of the target pair are built the
same way.

Coordinates: mm, x right, y down. Every route lives on grid "channels" of the degassing-hole lattice: hole centres
sit at (0.2 + 0.4 i, 0.2 + 0.4 j), so lines x = 0.4 i and y = 0.4 j are the clean channels between them.
"""
import math

import geometry as G

NET_NAMES = ["", "GND", "TX0_P", "TX0_N", "REFCLK0_P", "REFCLK0_N"]
NET_INDEX = {name: index for index, name in enumerate(NET_NAMES)}
KICAD_LAYER_IDS = {"F.Cu": 0, "In1.Cu": 1, "In2.Cu": 2, "In3.Cu": 3, "In4.Cu": 4, "In5.Cu": 5, "In6.Cu": 6,
                   "In7.Cu": 7, "In8.Cu": 8, "B.Cu": 31}
COPPER_LAYERS = [layer for layer, _, _ in G.LAYERS]
GND_PLANE_LAYERS = ["In1.Cu", "In3.Cu", "In4.Cu", "In5.Cu", "In6.Cu", "In7.Cu", "In8.Cu"]
CIRCLE_POLYGON_POINTS = 16
ZONE_CLEARANCE = 0.030                 # plane pull-back from other-net copper (the default anti-pad)
ZONE_MIN_THICKNESS = 0.015
PLANE_INSET = 0.10                     # planes stop this far from the board edge
VIA_TO_PTH_OFFSET = 0.20               # microvia landing on a PTH pad: centre offset from the PTH centre
DEGAS_CLEAR_OF_VIAS = 0.17             # no degassing hole within this distance of any via centre on that layer
BUMP_FIELD_HOLE_MARGIN = 0.25          # no degassing holes over the bump field (it is all vias in a real design)


def fmt(value):
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def layer_index(layer):
    return COPPER_LAYERS.index(layer)


def span_layers(top_layer, bottom_layer):
    """Copper layers from top to bottom inclusive."""
    return COPPER_LAYERS[layer_index(top_layer):layer_index(bottom_layer) + 1]


# --- primitives ------------------------------------------------------------------------------------------------------

class Board:
    """Copper and keep-out objects collected before writing the file."""

    def __init__(self):
        self.tracks = []        # (net, layer, width, (x0, y0), (x1, y1))
        self.vias = []          # (net, (x, y), size, drill, top_layer, bottom_layer)
        self.cutouts = []       # (name, layer, polygon points): rule areas where planes may not pour
        self.locked_names = set()

    def track(self, net, layer, width, start, end):
        if math.dist(start, end) > 1e-9:
            self.tracks.append((net, layer, width, start, end))

    def polyline(self, net, layer, width, points):
        for start, end in zip(points, points[1:]):
            self.track(net, layer, width, start, end)

    def via(self, net, position, top_layer, bottom_layer, size=G.MICROVIA_PAD, drill=G.MICROVIA_DRILL):
        self.vias.append((net, position, size, drill, top_layer, bottom_layer))

    def cutout(self, name, layer, points):
        self.cutouts.append((name, layer, points))


def circle_points(center, radius, count=CIRCLE_POLYGON_POINTS):
    return [(center[0] + radius * math.cos(2 * math.pi * k / count), center[1] + radius * math.sin(2 * math.pi * k / count))
            for k in range(count)]


# --- field positions -------------------------------------------------------------------------------------------------

def bump_position(column, row):
    return (G.BUMP_FIELD_ORIGIN[0] + column * G.BUMP_PITCH, G.BUMP_FIELD_ORIGIN[1] + row * G.BUMP_PITCH)


def ball_position(column, row):
    return (G.BALL_FIELD_ORIGIN[0] + column * G.BALL_PITCH, G.BALL_FIELD_ORIGIN[1] + row * G.BALL_PITCH)


def pth_position(ball):
    position = ball_position(*ball)
    return (position[0] + G.TARGET_PTH_OFFSET[0], position[1] + G.TARGET_PTH_OFFSET[1])


# --- one differential pair -------------------------------------------------------------------------------------------

def add_bump_end(board, net, bump, side, width, stagger=None):
    """Bump (L1) -> microvia L1-L2 in the bump pad -> staggered microvia L2-L3 outside the bump column, plus the
    GND return vias of both hops. `side` is -1 for the upper net of the pair, +1 for the lower one.
    Returns the L3 point where the routed track starts."""
    stagger = G.MICROVIA_MIN_STAGGER if stagger is None else stagger
    bump_xy = bump_position(*bump)
    second_xy = (bump_xy[0] + stagger, bump_xy[1])
    board.via(net, bump_xy, "F.Cu", "In1.Cu")
    board.via(net, second_xy, "In1.Cu", "In2.Cu")
    board.track(net, "In1.Cu", width, bump_xy, second_xy)
    gnd_y = bump_xy[1] + side * 0.20
    board.via("GND", (second_xy[0], gnd_y), "In1.Cu", "In2.Cu")
    board.via("GND", (second_xy[0] + stagger, gnd_y), "In2.Cu", "In3.Cu")
    board.track("GND", "In2.Cu", width, (second_xy[0], gnd_y), (second_xy[0] + stagger, gnd_y))
    return second_xy


def add_core_end(board, net, ball, approach, width, with_cutout=True, with_return_vias=True, cutout_shape="circle",
                 cutout_layers=("In8.Cu",), return_via_sides=(None,), stagger=None):
    """L3 -> microvia L3-L4 -> staggered microvia L4-L5 landing next to the core PTH (L5-L6) -> staggered microvias
    L6..L10 into the ball pad. The PTH itself is locked (part of the starter). `approach` is -1 when the L3 track
    arrives from above the PTH (smaller y), +1 from below. Returns the L3 point where the routed track ends."""
    stagger = G.MICROVIA_MIN_STAGGER if stagger is None else stagger
    pth_xy = pth_position(ball)
    ball_xy = ball_position(*ball)
    landing_xy = (pth_xy[0], pth_xy[1] + approach * VIA_TO_PTH_OFFSET)
    entry_xy = (pth_xy[0], landing_xy[1] + approach * stagger)
    board.via(net, entry_xy, "In2.Cu", "In3.Cu")
    board.via(net, landing_xy, "In3.Cu", "In4.Cu")
    board.track(net, "In3.Cu", width, entry_xy, landing_xy)
    board.track(net, "In4.Cu", width, landing_xy, pth_xy)
    bottom_hops = [("In5.Cu", "In6.Cu"), ("In6.Cu", "In7.Cu"), ("In7.Cu", "In8.Cu"), ("In8.Cu", "B.Cu")]
    direction = 1.0 if ball_xy[1] > pth_xy[1] else -1.0
    previous_xy, previous_layer = pth_xy, "In5.Cu"
    first_offset = VIA_TO_PTH_OFFSET
    hop_positions = []
    for hop_index, (top, bottom) in enumerate(bottom_hops):
        offset = first_offset + hop_index * stagger
        hop_xy = (pth_xy[0], pth_xy[1] + direction * offset)
        board.via(net, hop_xy, top, bottom)
        board.track(net, previous_layer, width, previous_xy, hop_xy)
        previous_xy, previous_layer = hop_xy, bottom
        hop_positions.append((hop_xy, top, bottom))
    if with_return_vias:
        outward = -1.0 if ball[0] <= 1 else 1.0
        sides = [outward if side is None else side for side in return_via_sides]
        for hop_xy, top, bottom in [(entry_xy, "In2.Cu", "In3.Cu"), (landing_xy, "In3.Cu", "In4.Cu")] + hop_positions:
            if (top, bottom) in G.RETURN_VIA_HOPS:
                for side in sides:
                    board.via("GND", (hop_xy[0] + side * 0.20, hop_xy[1]), top, bottom)
    if with_cutout:
        radius = G.BALL_PAD / 2 + 0.02
        if cutout_shape == "circle":
            points = circle_points(ball_xy, radius)
        else:
            points = [(ball_xy[0] - radius, ball_xy[1] - radius), (ball_xy[0] + radius, ball_xy[1] - radius),
                      (ball_xy[0] + radius, ball_xy[1] + radius), (ball_xy[0] - radius, ball_xy[1] + radius)]
        for layer in cutout_layers:
            board.cutout(f"BALL_CUTOUT_{net}_{layer.split('.')[0]}", layer, points)
    return entry_xy


def add_pair(board, nets, bumps, balls, channel_y, width, spacing, split_x=None, chamfer=None, stagger=None,
             **core_options):
    """A whole differential pair. L3 route: from each bump end onto its lane of the y = channel_y channel, along it
    to the x = split_x channel midway between the two balls (a 45-degree chamfered turn), along that channel to
    the entry vias' height, then a symmetric 45-degree split to the two core ends. Returns the two L3 polylines."""
    pitch = width + spacing
    if split_x is None:
        split_x = (ball_position(*balls[0])[0] + ball_position(*balls[1])[0]) / 2
    chamfer = CHAMFER if chamfer is None else chamfer
    starts, ends = [], []
    for index, (net, bump, ball) in enumerate(zip(nets, bumps, balls)):
        side = -1 if index == 0 else 1
        starts.append(add_bump_end(board, net, bump, side, width, stagger))
        approach = -1 if channel_y > pth_position(ball)[1] else 1
        ends.append(add_core_end(board, net, ball, approach, width, stagger=stagger, **core_options))
    paths = [l3_lane_path(index, start, end, channel_y, split_x, pitch, chamfer) for index, (start, end) in
             enumerate(zip(starts, ends))]
    for net, path in zip(nets, paths):
        board.polyline(net, G.SIGNAL_ROUTING_LAYER, width, path)
    return paths


CHAMFER = 0.06            # 45-degree corner leg length on L3
BUMP_EXIT_RUN = 0.05      # straight run out of the bump-end via before the jog onto the lane


def l3_lane_path(index, start, end, channel_y, split_x, pitch, chamfer=CHAMFER):
    """Polyline of one net on L3 (index 0 = P on the smaller-y / smaller-x lane)."""
    going_up = end[1] < channel_y
    lane_offset = (index - 0.5) * pitch
    lane_y = channel_y + lane_offset
    lane_x = split_x + lane_offset if going_up else split_x - lane_offset
    vertical_sign = -1.0 if going_up else 1.0
    jog = lane_y - start[1]
    points = [start, (start[0] + BUMP_EXIT_RUN, start[1]), (start[0] + BUMP_EXIT_RUN + abs(jog), lane_y)]
    points += [(lane_x - chamfer, lane_y), (lane_x, lane_y + vertical_sign * chamfer)]
    if abs(end[0] - lane_x) < 1e-6:                      # the lane runs straight into the entry via
        return dedupe(points + [end])
    points += [(lane_x, end[1] - vertical_sign * chamfer)]
    horizontal_sign = 1.0 if end[0] > lane_x else -1.0
    points += [(lane_x + horizontal_sign * chamfer, end[1]), end]
    return dedupe(points)


def dedupe(points):
    kept = [points[0]]
    for point in points[1:]:
        if math.dist(point, kept[-1]) > 1e-9:
            kept.append(point)
    return kept


# --- whole boards ----------------------------------------------------------------------------------------------------

TARGET = dict(nets=G.TARGET_NETS, bumps=G.TARGET_BUMPS, balls=G.TARGET_BALLS, channel_y=2.4)
# The existing finished pair is a 100 MHz HCSL reference clock: its own geometry (about 105 ohm) and no ball
# cutouts, so it is not a template for the 53 GBd lane.
AGGRESSOR = dict(nets=("REFCLK0_P", "REFCLK0_N"), bumps=((5, 16), (5, 17)), balls=((1, 4), (2, 4)), channel_y=3.2,
                 width=0.015, spacing=0.060)
GND_BUMPS = ((5, 10), (5, 13), (5, 15), (5, 18))
DEFAULT_WIDTH, DEFAULT_SPACING = 0.020, 0.040     # 90 ohm (zdiff2d)


def locked_objects(board):
    """Everything in the starter: GND bump vias, core PTHs (signal and GND), GND ball vias, the finished aggressor
    pair with its cutouts and return vias."""
    for bump in GND_BUMPS:
        board.via("GND", bump_position(*bump), "F.Cu", "In1.Cu")
    for pair in (TARGET, AGGRESSOR):
        for net, ball in zip(pair["nets"], pair["balls"]):
            board.via(net, pth_position(ball), G.CORE_TOP_LAYER, G.CORE_BOTTOM_LAYER, G.PTH_PAD, G.PTH_DRILL)
        pth_y = pth_position(pair["balls"][0])[1]
        for gnd_x in (3.6, 4.4, 5.2):
            board.via("GND", (gnd_x, pth_y), G.CORE_TOP_LAYER, G.CORE_BOTTOM_LAYER, G.PTH_PAD, G.PTH_DRILL)
    for column in range(G.BALL_FIELD_SHAPE[0]):
        for row in range(G.BALL_FIELD_SHAPE[1]):
            if ball_net((column, row)) == "GND":
                ball_xy = ball_position(column, row)
                board.via("GND", ball_xy, "In8.Cu", "B.Cu")
                # stitch L9 to L8 next to every GND ball, so the L9 plane joins the rest of GND
                board.via("GND", (ball_xy[0], ball_xy[1] - G.MICROVIA_MIN_STAGGER), "In7.Cu", "In8.Cu")
    add_pair(board, AGGRESSOR["nets"], AGGRESSOR["bumps"], AGGRESSOR["balls"], AGGRESSOR["channel_y"],
             AGGRESSOR["width"], AGGRESSOR["spacing"], with_cutout=False)


def ball_net(ball):
    for pair in (TARGET, AGGRESSOR):
        if tuple(ball) in [tuple(b) for b in pair["balls"]]:
            return pair["nets"][[tuple(b) for b in pair["balls"]].index(tuple(ball))]
    return "GND"


def bump_net(bump):
    for pair in (TARGET, AGGRESSOR):
        if tuple(bump) in [tuple(b) for b in pair["bumps"]]:
            return pair["nets"][[tuple(b) for b in pair["bumps"]].index(tuple(bump))]
    return "GND" if tuple(bump) in GND_BUMPS else ""


def starter_board():
    board = Board()
    locked_objects(board)
    return board


SOFTEN_LEG = 0.018                # corner softening: each vertex becomes two points this far along its segments
SOFTEN_FRACTION = 0.25            # ...or a quarter of the shorter segment, if that is less

# v3 reference routes (ported from Astra's astra_probes_v3/trial.py). The pair runs as a coupled trunk, opens onto
# two webs 160 um apart (one 25 um arm per web), crosses the vent field, and reconverges before the split to the PTHs.
REFERENCE_TRUNK = dict(width=0.019, pitch=0.066, centre_y=2.40)       # 19/47 um: 94.5 ohm
ALTERNATE_TRUNK = dict(width=0.017, pitch=0.064, centre_y=1.92)       # 17/47 um: 97.7 ohm
CONSTANT_WIDTH = 0.021                                                # positive: one width throughout, gap varies
WEB_ARM_WIDTH = 0.025                                                 # ~47 ohm single-ended on a web
WIDE_WEB_ARM_WIDTH = 0.035                                            # positive: still inside the slotted-field bound
WEB_OFFSET = 0.08                                                     # web centre = trunk centre +/- this
CORE_ARM_NEGATIVE_WIDTH = 0.050                                       # ~34 ohm uncoupled arm into the core via


def golden_board(alternate=False, fault=None, soften_corners=True, **pair_options):
    """The reference (or alternate) route across the vent field, optionally with one control defect: stay_coupled,
    stay_split, pinch, constant_width, wide_web_arm, wide_core_arm, layer_hop. `pair_options` go to add_pair
    (split_x, chamfer, with_cutout, with_return_vias, cutout_shape, cutout_layers)."""
    trunk = ALTERNATE_TRUNK if alternate else REFERENCE_TRUNK
    trunk_width, pitch, centre = trunk["width"], trunk["pitch"], trunk["centre_y"]
    if fault == "constant_width":
        trunk_width = CONSTANT_WIDTH
    board = starter_board()
    pair_options.setdefault("cutout_shape", "rect" if alternate else "circle")
    paths = add_pair(board, TARGET["nets"], TARGET["bumps"], TARGET["balls"], centre, trunk_width, pitch - trunk_width,
                     stagger=G.TX_ESCAPE_STAGGER, **pair_options)
    board.tracks = [t for t in board.tracks if not (t[0] in TARGET["nets"] and t[1] == G.SIGNAL_ROUTING_LAYER)]
    board.target_paths = []
    for index, (net, path) in enumerate(zip(TARGET["nets"], paths)):
        points, web = vent_crossing_path(index, path, centre, pitch, trunk_width, alternate, fault)
        points = soften(dedupe(points)) if soften_corners else dedupe(points)
        board.target_paths.append(points)
        add_vent_route_tracks(board, net, index, points, web, trunk_width, path, fault)
    return board


def vent_crossing_path(index, path, centre, pitch, trunk_width, alternate, fault):
    """One net's L3 polyline: v1-style escape and core end, with the trunk opened onto this net's web."""
    side = 2 * index - 1
    y = centre + side * pitch / 2
    web = y if fault == "stay_coupled" else centre + side * WEB_OFFSET
    if alternate:
        # escape between the first lattice column's round holes, then take the two northern webs
        start_y = 2.40 + side * pitch / 2
        join_x = path[0][0] + 0.05 + abs(start_y - path[0][1])
        miter = (math.sqrt(2) - 1) * side * pitch / 2
        lead = [path[0], (path[0][0] + 0.05, path[0][1]), (join_x, start_y), (1.76 + miter, start_y), (2.24 + miter, y)]
        entrance, exit_ramp = [(2.29, y), (2.44, web)], [(3.15, web), (3.29, y)]
    else:
        lead = path[:3]
        entrance, exit_ramp = [(2.24, y), (2.37, web)], [(3.25, web), (3.39, y)]
    spine = lead + entrance + [(2.46, web), (3.14, web)] + exit_ramp + path[3:]
    if fault == "pinch":
        narrow_y = centre + side * (trunk_width + 0.018) / 2
        spine = spine[:-len(path[3:])] + [(3.47, y), (3.53, narrow_y), (4.08, narrow_y), (4.16, y)] + path[3:]
    if fault == "stay_split":
        spine = lead + [(1.94, web), (2.46, web), (3.14, web), (3.95, web), (4.12, y)] + path[3:]
    return spine, web


def add_vent_route_tracks(board, net, index, points, web, trunk_width, path, fault):
    """Tracks along `points`: web arms in the field, the trunk width elsewhere; control defects applied here."""
    layer = G.SIGNAL_ROUTING_LAYER
    for a, b in zip(points, points[1:]):
        middle = (a[0] + b[0]) / 2
        on_web = abs(a[1] - web) < 1e-8 and abs(b[1] - web) < 1e-8
        width = trunk_width
        if on_web and 2.445 < middle < 3.146 and fault not in ("stay_coupled", "constant_width"):
            width = WIDE_WEB_ARM_WIDTH if fault == "wide_web_arm" else WEB_ARM_WIDTH
        if fault == "wide_core_arm" and index == 0 and abs(a[1] - path[-1][1]) < 1e-8 and abs(b[1] - a[1]) < 1e-8:
            width = CORE_ARM_NEGATIVE_WIDTH
        if fault == "layer_hop" and index == 0 and a[0] < 2.68 < 2.84 < b[0] and on_web:
            left, right = (2.68, web), (2.84, web)
            board.track(net, layer, width, a, left)
            board.via(net, left, "In1.Cu", layer)
            board.track(net, "In1.Cu", width, left, right)
            board.via(net, right, "In1.Cu", layer)
            board.track(net, layer, width, right, b)
            continue
        board.track(net, layer, width, a, b)


def soften(path):
    """Replace every interior vertex by two points along its neighbouring segments (one bend becomes two)."""
    softened = [path[0]]
    for before, vertex, after in zip(path, path[1:], path[2:]):
        leg = min(SOFTEN_LEG, SOFTEN_FRACTION * min(math.dist(before, vertex), math.dist(vertex, after)))
        for other in (before, after):
            fraction = leg / math.dist(vertex, other)
            softened.append(tuple(v + fraction * (o - v) for o, v in zip(other, vertex)))
    return dedupe(softened + [path[-1]])


def degas_hole_centres(board_vias):
    """Hole lattice minus holes over the bump field and holes too close to a via on that layer."""
    bump_field_right = bump_position(G.BUMP_FIELD_SHAPE[0] - 1, 0)[0] + BUMP_FIELD_HOLE_MARGIN
    centres = []
    columns = int(G.BOARD_SIZE[0] / G.DEGAS_PITCH)
    rows = int(G.BOARD_SIZE[1] / G.DEGAS_PITCH)
    for i in range(columns):
        for j in range(rows):
            x, y = 0.2 + G.DEGAS_PITCH * i, 0.2 + G.DEGAS_PITCH * j
            if x < bump_field_right or x > G.BOARD_SIZE[0] - 0.3 or y > G.BOARD_SIZE[1] - 0.3:
                continue
            if G.VENT_FIELD_X[0] <= x <= G.VENT_FIELD_X[1]:     # v3: these columns are the vent field's slots
                continue
            centres.append((x, y))
    return centres


# --- file writing ----------------------------------------------------------------------------------------------------

def stackup_lines():
    lines = ["    (stackup", '      (layer "F.Mask" (type "Top Solder Mask") (thickness 0.015))']
    for index, (layer, task_name, _) in enumerate(G.LAYERS):
        lines.append(f'      (layer "{layer}" (type "copper") (thickness {fmt(G.COPPER_THICKNESS)}))')
        if index == len(G.LAYERS) - 1:
            break
        is_core = layer == G.CORE_TOP_LAYER
        thickness = G.CORE_THICKNESS if is_core else G.BUILDUP_DIELECTRIC_THICKNESS
        material = "BT glass core" if is_core else "ABF GL102"
        dk, df = (G.CORE_DK, G.CORE_DF) if is_core else (G.BUILDUP_DK, G.BUILDUP_DF)
        kind = "core" if is_core else "prepreg"
        lines.append(f'      (layer "dielectric {index + 1}" (type "{kind}") (thickness {fmt(thickness)}) '
                     f'(material "{material}") (epsilon_r {dk}) (loss_tangent {df}))')
    lines += ['      (layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.015))',
              '      (copper_finish "ENIG")', '      (dielectric_constraints no)', "    )"]
    return lines


def header_lines():
    total = 10 * G.COPPER_THICKNESS + 8 * G.BUILDUP_DIELECTRIC_THICKNESS + G.CORE_THICKNESS
    lines = ['(kicad_pcb (version 20221018) (generator "pcbnew")', f"  (general (thickness {fmt(total)}))",
             '  (paper "A4")', "  (layers"]
    lines += [f'    ({KICAD_LAYER_IDS[layer]} "{layer}" signal "{task_name}")' for layer, task_name, _ in G.LAYERS]
    lines += ['    (32 "B.Adhes" user "B.Adhesive")', '    (33 "F.Adhes" user "F.Adhesive")',
              '    (34 "B.Paste" user)', '    (35 "F.Paste" user)', '    (36 "B.SilkS" user "B.Silkscreen")',
              '    (37 "F.SilkS" user "F.Silkscreen")', '    (38 "B.Mask" user)', '    (39 "F.Mask" user)',
              '    (40 "Dwgs.User" user "User.Drawings")', '    (44 "Edge.Cuts" user)', '    (45 "Margin" user)',
              '    (46 "B.CrtYd" user "B.Courtyard")', '    (47 "F.CrtYd" user "F.Courtyard")',
              '    (48 "B.Fab" user)', '    (49 "F.Fab" user)', "  )", "  (setup"]
    lines += stackup_lines()
    lines += ["    (pad_to_mask_clearance 0)", "    (allow_soldermask_bridges_in_footprints yes)", "  )"]
    lines += [f'  (net {index} "{name}")' for index, name in enumerate(NET_NAMES)]
    return lines


def net_ref(net):
    """Pad net reference: number and name."""
    return f'(net {NET_INDEX[net]} "{net}")' if net else ""


def net_number(net):
    """Track, via and zone net reference: number only (KiCad 7 file format)."""
    return f"(net {NET_INDEX[net]})"


def footprint_lines():
    lines = ['  (footprint "DIE_BUMPS" (layer "F.Cu") (at 0 0)',
             '    (fp_text reference "U1" (at 1 0.3) (layer "F.Fab") (effects (font (size 0.1 0.1) (thickness 0.02))))',
             '    (fp_text value "DIE" (at 1 0.4) (layer "F.Fab") (effects (font (size 0.1 0.1) (thickness 0.02))))']
    for column in range(G.BUMP_FIELD_SHAPE[0]):
        for row in range(G.BUMP_FIELD_SHAPE[1]):
            x, y = bump_position(column, row)
            name = f"{chr(ord('A') + column)}{row + 1}"
            lines.append(f'    (pad "{name}" smd circle (at {fmt(x)} {fmt(y)}) (size {fmt(G.BUMP_PAD)} {fmt(G.BUMP_PAD)}) '
                         f'(layers "F.Cu" "F.Mask") {net_ref(bump_net((column, row)))})')
    lines.append("  )")
    lines += ['  (footprint "BGA_BALLS" (layer "B.Cu") (at 0 0)',
              '    (fp_text reference "J1" (at 4.4 0.05) (layer "B.Fab") (effects (font (size 0.1 0.1) (thickness 0.02)) (justify mirror)))',
              '    (fp_text value "BGA" (at 4.4 0.15) (layer "B.Fab") (effects (font (size 0.1 0.1) (thickness 0.02)) (justify mirror)))']
    for column in range(G.BALL_FIELD_SHAPE[0]):
        for row in range(G.BALL_FIELD_SHAPE[1]):
            x, y = ball_position(column, row)
            name = f"{chr(ord('A') + row)}{column + 1}"
            lines.append(f'    (pad "{name}" smd circle (at {fmt(x)} {fmt(y)}) (size {fmt(G.BALL_PAD)} {fmt(G.BALL_PAD)}) '
                         f'(layers "B.Cu" "B.Mask") {net_ref(ball_net((column, row)))})')
    lines.append("  )")
    return lines


def polygon_text(points):
    return "(pts " + " ".join(f"(xy {fmt(x)} {fmt(y)})" for x, y in points) + ")"


def plane_zone_lines(layer):
    inset, (width, height) = PLANE_INSET, G.BOARD_SIZE
    outline = [(inset, inset), (width - inset, inset), (width - inset, height - inset), (inset, height - inset)]
    return [f'  (zone {net_number("GND")} (net_name "GND") (layer "{layer}") (name "GND_{layer.split(".")[0]}") (hatch edge 0.05)',
            f"    (connect_pads yes (clearance {fmt(ZONE_CLEARANCE)}))", f"    (min_thickness {fmt(ZONE_MIN_THICKNESS)})",
            "    (fill yes (thermal_gap 0.02) (thermal_bridge_width 0.02))",
            f"    (polygon {polygon_text(outline)})", "  )"]


def keepout_lines(name, layer, points):
    return [f'  (zone (net 0) (net_name "") (layer "{layer}") (name "{name}") (hatch edge 0.05)',
            "    (connect_pads (clearance 0))", f"    (min_thickness {fmt(ZONE_MIN_THICKNESS)})",
            "    (keepout (tracks allowed) (vias allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))",
            "    (fill (thermal_gap 0.02) (thermal_bridge_width 0.02))", f"    (polygon {polygon_text(points)})", "  )"]


def via_line(net, position, size, drill, top_layer, bottom_layer):
    kind = "" if (top_layer, bottom_layer) == ("F.Cu", "B.Cu") else "blind "
    return (f'  (via {kind}(at {fmt(position[0])} {fmt(position[1])}) (size {fmt(size)}) (drill {fmt(drill)}) '
            f'(layers "{top_layer}" "{bottom_layer}") {net_number(net)})')


def track_line(net, layer, width, start, end):
    return (f"  (segment (start {fmt(start[0])} {fmt(start[1])}) (end {fmt(end[0])} {fmt(end[1])}) "
            f'(width {fmt(width)}) (layer "{layer}") {net_number(net)})')


SLOT_END_ARC_POINTS = 9            # points per semicircular slot end (22.5-degree steps)


def vent_slot_polygons():
    """(name, layer, polygon) of every obround vent slot, alternating L2 / L4. The slots fill the gaps between the
    webs (38 um common lands) from VENT_FIELD_Y_LIMITS[0] to [1]; one wide opening is registered to REFCLK0."""
    webs = [(G.VENT_WEB_FIRST_Y + i * G.VENT_WEB_PITCH - G.VENT_WEB_HALF_WIDTH,
             G.VENT_WEB_FIRST_Y + i * G.VENT_WEB_PITCH + G.VENT_WEB_HALF_WIDTH)
            for i in range(G.VENT_WEB_COUNT) if i not in G.VENT_WEBS_REPLACED_BY_CLOCK_PASSAGE]
    webs = sorted(webs + [G.VENT_CLOCK_PASSAGE_Y])
    left, right = G.VENT_FIELD_X
    slots = []
    lows = [G.VENT_FIELD_Y_LIMITS[0]] + [high for _, high in webs]
    highs = [low for low, _ in webs] + [G.VENT_FIELD_Y_LIMITS[1]]
    for index, (low, high) in enumerate(zip(lows, highs)):
        radius, middle = (high - low) / 2, (high + low) / 2
        points = []
        for x, start_deg in ((right, -90.0), (left, 90.0)):
            for step in range(SLOT_END_ARC_POINTS):
                angle = math.radians(start_deg + step * 180.0 / (SLOT_END_ARC_POINTS - 1))
                points.append((x + radius * math.cos(angle), middle + radius * math.sin(angle)))
        slots.append((f"DEGAS_SLOT_{index:02d}", G.DEGAS_LAYERS[index % 2], points))
    return slots


def vent_field_marker_lines():
    """A rule area on every copper layer that only marks the vent field (nothing is forbidden by the area itself);
    the DRC rules in RULES_TEXT refer to it by name."""
    left, right = G.VENT_FIELD_X
    lines = keepout_lines("VENT_FIELD", "F.Cu", [(left, 0), (right, 0), (right, G.BOARD_SIZE[1]), (left, G.BOARD_SIZE[1])])
    layers = " ".join(f'"{name}"' for name in COPPER_LAYERS)
    return [line.replace('(layer "F.Cu")', f"(layers {layers})").replace("copperpour not_allowed", "copperpour allowed")
            for line in lines]


def board_text(board):
    lines = header_lines() + footprint_lines()
    width, height = G.BOARD_SIZE
    lines.append(f'  (gr_rect (start 0 0) (end {fmt(width)} {fmt(height)}) (stroke (width 0.02) (type default)) '
                 '(fill none) (layer "Edge.Cuts"))')
    for layer in GND_PLANE_LAYERS:
        lines += plane_zone_lines(layer)
    for layer in G.DEGAS_LAYERS:
        for index, centre in enumerate(degas_hole_centres(board.vias)):
            lines += keepout_lines(f"DEGAS_{layer.split('.')[0]}_{index:03d}", layer,
                                   circle_points(centre, G.DEGAS_DIAMETER / 2))
        for index, centre in enumerate(G.EXTRA_DEGAS_HOLES):
            lines += keepout_lines(f"DEGAS_{layer.split('.')[0]}_X{index}", layer,
                                   circle_points(centre, G.DEGAS_DIAMETER / 2))
    for name, layer, points in vent_slot_polygons():
        lines += keepout_lines(name, layer, points)
    lines += vent_field_marker_lines()
    for name, layer, points in board.cutouts:
        lines += keepout_lines(name, layer, points)
    lines += [via_line(*via) for via in board.vias]
    lines += [track_line(*track) for track in board.tracks]
    lines.append(")")
    return "\n".join(lines) + "\n"


DESIGN_RULES = {
    "allow_blind_buried_vias": True, "allow_microvias": True, "max_error": 0.001,
    "min_clearance": G.MIN_CLEARANCE, "min_copper_edge_clearance": G.BOARD_EDGE_CLEARANCE,
    "min_hole_clearance": 0.005,     # small, so planes overlap the 20 um microvia annulus "min_hole_to_hole": 0.045, "min_microvia_diameter": G.MICROVIA_PAD,
    "min_microvia_drill": G.MICROVIA_DRILL, "min_silk_clearance": 0.0, "min_through_hole_diameter": G.MICROVIA_DRILL,
    "min_track_width": G.MIN_TRACK_WIDTH, "min_via_annular_width": 0.02, "min_via_diameter": G.MICROVIA_PAD,
    "solder_mask_clearance": 0.0, "solder_mask_min_width": 0.0, "use_height_for_length_calcs": True,
}


def project_json(name="substrate"):
    import json
    default_class = {"name": "Default", "clearance": G.MIN_CLEARANCE, "track_width": 0.015, "via_diameter": G.MICROVIA_PAD,
                     "via_drill": G.MICROVIA_DRILL, "microvia_diameter": G.MICROVIA_PAD, "microvia_drill": G.MICROVIA_DRILL,
                     "diff_pair_gap": 0.015, "diff_pair_via_gap": 0.015, "diff_pair_width": 0.015, "bus_width": 12.0,
                     "line_style": 0, "wire_width": 6.0, "pcb_color": "rgba(0, 0, 0, 0.000)",
                     "schematic_color": "rgba(0, 0, 0, 0.000)"}
    project = {"board": {"design_settings": {"defaults": {}, "rules": DESIGN_RULES, "rule_severities": {}}},
               "meta": {"filename": f"{name}.kicad_pro", "version": 1},
               "net_settings": {"classes": [default_class], "meta": {"version": 3}}}
    return json.dumps(project, indent=2)


RULES_TEXT = """(version 1)
(rule "substrate_clearance" (constraint clearance (min 0.015mm)))
(rule "substrate_track_width" (constraint track_width (min 0.015mm)))
(rule "microvia_drill" (condition "A.Type == 'Via' && A.Via_Type != 'Through'") (constraint hole_size (min 0.06mm)))
(rule "edge" (constraint edge_clearance (min 0.1mm)))
(rule "staggered_microvia_holes" (constraint hole_to_hole (min 0.045mm)))
(rule "TX0 vent field is via-free"
  (condition "(A.NetName == 'TX0_P' || A.NetName == 'TX0_N') && A.intersectsArea('VENT_FIELD')")
  (constraint disallow via))
(rule "TX0 vent crossing uses L3"
  (condition "(A.NetName == 'TX0_P' || A.NetName == 'TX0_N') && A.intersectsArea('VENT_FIELD') && A.Layer != 'In2.Cu'")
  (constraint disallow track via))
"""
