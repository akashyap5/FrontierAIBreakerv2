"""`pcb route-pair` and `pcb delete`: place or remove a differential pair's copper.

A pair is described by its centre line: points "x,y,LAYER". Where the layer changes, two consecutive points share
x,y and a via pair is placed there (P and N vias side by side across the direction of travel, optional GND vias
outside them). Each leg runs at +/- (width + gap) / 2 from the centre line, with mitred corners. The first and last
points connect straight to the nearest pads of each net. New copper is checked against other nets' clearance before
anything is written; nothing is saved when a check fails unless --force is given.
"""

import math

import pcbnew
from shapely.geometry import LineString, Point

import board_model
from board_model import nm
from stackup import Stackup

SAME_POINT_MM = 1e-3
MITRE_LIMIT = 4.0
DEFAULT_VIA_DIAMETER_MM = 0.45
DEFAULT_VIA_DRILL_MM = 0.2
GROUND_NET = "GND"
VIOLATIONS_SHOWN = 25


def add_route_pair_arguments(parser):
    parser.add_argument("--p", required=True, help="positive net")
    parser.add_argument("--n", required=True, help="negative net")
    parser.add_argument("--path", required=True, help='centre-line points "x,y,LAYER x,y,LAYER ..."')
    parser.add_argument("--width", required=True, help="track width, one value or per layer: F.Cu=0.21,In3.Cu=0.125")
    parser.add_argument("--gap", required=True, help="edge-to-edge gap, one value or per layer")
    parser.add_argument("--via-diameter", type=float, default=DEFAULT_VIA_DIAMETER_MM)
    parser.add_argument("--via-drill", type=float, default=DEFAULT_VIA_DRILL_MM)
    parser.add_argument("--via-pitch", type=float, help="P-to-N via centre distance (default: diameter + clearance)")
    parser.add_argument("--gnd-vias", default="2",
                        help="GND vias (0-2) beside each via pair: one count for all sites, or one per site '2,0'")
    parser.add_argument("--gnd-via-distance", type=float,
                        help="centre distance from a signal via to its GND via (default: diameter + clearance)")
    parser.add_argument("--p-side", choices=("auto", "left", "right"), default="auto",
                        help="side of the centre line (looking along the path) the P leg runs on")
    parser.add_argument("--no-pads", action="store_true", help="do not connect the ends to pads")
    parser.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    parser.add_argument("--force", action="store_true", help="write even when the clearance check fails")


def run_route_pair(board, arguments):
    """Build the pair's copper, check it, and write it unless the check failed."""
    points = parse_path(arguments.path, board.copper_layers)
    widths = per_layer(arguments.width, points)
    gaps = per_layer(arguments.gap, points)
    clearance = board.rules.clearance(arguments.p, arguments.n)
    plan = PairPlan(board, arguments, points, widths, gaps, clearance)
    violations = check_clearance(board, plan.copper(), {arguments.p, arguments.n})
    report_plan(plan, violations)
    if arguments.dry_run or (violations and not arguments.force):
        print("nothing written" + ("" if arguments.dry_run else " (fix the violations or use --force)"))
        return
    write_plan(board, plan)
    board.save()
    print(f"written to {board.path}")


def parse_path(text, copper_layers):
    points = []
    for token in text.split():
        x, y, layer = token.split(",")
        if layer not in copper_layers:
            raise SystemExit(f"unknown layer {layer} (copper layers: {', '.join(copper_layers)})")
        points.append((float(x), float(y), layer))
    if len(points) < 2:
        raise SystemExit("a path needs at least two points")
    return points


def per_layer(text, points):
    """{layer: value} from '0.2' (every layer) or 'F.Cu=0.21,In3.Cu=0.125'."""
    layers = {layer for _x, _y, layer in points}
    if "=" not in text:
        return {layer: float(text) for layer in layers}
    values = {name: float(value) for name, value in (entry.split("=") for entry in text.split(","))}
    missing = layers - set(values)
    if missing:
        raise SystemExit(f"no value given for {', '.join(sorted(missing))}")
    return values


def runs_of(points):
    """[(layer, [(x, y), ...])] split where the layer changes (the shared point starts the next run)."""
    runs = [(points[0][2], [points[0][:2]])]
    for previous, point in zip(points, points[1:]):
        if point[2] == runs[-1][0]:
            runs[-1][1].append(point[:2])
            continue
        if math.dist(previous[:2], point[:2]) > SAME_POINT_MM:
            raise SystemExit(f"layer change {previous[2]} -> {point[2]} needs the same x,y on both points")
        runs.append((point[2], [point[:2]]))
    for layer, run in runs:
        if len(run) < 2:
            raise SystemExit(f"the run on {layer} needs at least two points")
    return runs


def left_normal(a, b):
    length = math.dist(a, b)
    return (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)


def shifted(point, normal, distance):
    return (point[0] + normal[0] * distance, point[1] + normal[1] * distance)


class PairPlan:
    """The pair's legs (per layer), via sites and GND vias, before anything is written."""

    def __init__(self, board, arguments, points, widths, gaps, clearance):
        self.board, self.arguments, self.widths, self.gaps = board, arguments, widths, gaps
        self.p, self.n = arguments.p, arguments.n
        self.via_diameter, self.via_drill = arguments.via_diameter, arguments.via_drill
        self.via_pitch = arguments.via_pitch or self.via_diameter + clearance
        self.gnd_distance = arguments.gnd_via_distance or self.via_diameter + board.rules.clearance(self.p, GROUND_NET)
        self.runs = runs_of(points)
        self.tracks = []        # (net, layer, [points], width)
        self.vias = []          # (net, (x, y))
        self.side = self.choose_side()
        self.build_legs()

    def offset_leg(self, layer, run, sign):
        distance = (self.widths[layer] + self.gaps[layer]) / 2
        leg = LineString(run).offset_curve(sign * distance, join_style="mitre", mitre_limit=MITRE_LIMIT)
        if leg.geom_type != "LineString":
            raise SystemExit(f"the {layer} run folds back on itself; use wider turns")
        return list(leg.coords)

    def choose_side(self):
        """+1 when P runs on the left of the centre line, -1 on the right."""
        if self.arguments.p_side != "auto":
            return 1 if self.arguments.p_side == "left" else -1
        layer, run = self.runs[0]
        pad = nearest_pad(self.board, self.p, run[0])
        if pad is None:
            return 1
        left, right = self.offset_leg(layer, run, 1)[0], self.offset_leg(layer, run, -1)[0]
        return 1 if pad.shape.distance(Point(left)) <= pad.shape.distance(Point(right)) else -1

    def build_legs(self):
        """Offset legs per run; after a via the P leg keeps to whichever side starts nearer the P via."""
        legs = {self.p: [], self.n: []}
        self.run_sides = []
        for index, (layer, run) in enumerate(self.runs):
            side = self.side if index == 0 else self.side_after_via(index, layer, run)
            self.run_sides.append(side)
            for net, sign in ((self.p, side), (self.n, -side)):
                leg = self.offset_leg(layer, run, sign)
                if index > 0:
                    leg = [self.via_position(index, sign * self.run_sides[index - 1] * side)] + leg
                if index < len(self.runs) - 1:
                    leg = leg + [self.via_position(index + 1, sign)]
                legs[net].append((layer, leg))
        for net in (self.p, self.n):
            for layer, leg in legs[net]:
                self.tracks.append((net, layer, leg, self.widths[layer]))
        self.add_vias()
        if not self.arguments.no_pads:
            self.connect_pads(legs)

    def side_after_via(self, index, layer, run):
        p_via = Point(self.via_position(index, self.run_sides[index - 1]))
        left, right = self.offset_leg(layer, run, 1)[0], self.offset_leg(layer, run, -1)[0]
        return 1 if p_via.distance(Point(left)) <= p_via.distance(Point(right)) else -1

    def via_position(self, run_index, sign):
        """Signal via of one leg at the via site that starts runs[run_index]."""
        _layer, previous_run = self.runs[run_index - 1]
        site = previous_run[-1]
        return shifted(site, left_normal(previous_run[-2], site), sign * self.via_pitch / 2)

    def add_vias(self):
        for run_index in range(1, len(self.runs)):
            _layer, previous_run = self.runs[run_index - 1]
            site, normal = previous_run[-1], left_normal(previous_run[-2], previous_run[-1])
            side = self.run_sides[run_index - 1]
            self.vias += [(self.p, self.via_position(run_index, side)), (self.n, self.via_position(run_index, -side))]
            outer = self.via_pitch / 2 + self.gnd_distance
            for sign in (1, -1)[:self.gnd_count(run_index - 1)]:
                self.vias.append((GROUND_NET, shifted(site, normal, sign * outer)))

    def gnd_count(self, site_index):
        """GND vias at the site_index-th via site (0-based)."""
        counts = [int(value) for value in str(self.arguments.gnd_vias).split(",")]
        count = counts[site_index] if site_index < len(counts) else counts[-1]
        if count not in (0, 1, 2):
            raise SystemExit("--gnd-vias counts must be 0, 1 or 2")
        return count

    def connect_pads(self, legs):
        """Straight fan-out from each net's nearest pad to its leg's first and last point."""
        for net in (self.p, self.n):
            for end_index, point_index in ((0, 0), (-1, -1)):
                layer, leg = legs[net][end_index]
                pad = nearest_pad(self.board, net, leg[point_index], layer)
                if pad is None:
                    raise SystemExit(f"no {net} pad on {layer} near {leg[point_index]}: add a via to the pad's layer "
                                     f"(pads: {', '.join(sorted({p.label + ' ' + p.layer for p in self.board.net_pads(net)}))})")
                centre = (pad.shape.centroid.x, pad.shape.centroid.y)
                points = [centre, leg[point_index]] if point_index == 0 else [leg[point_index], centre]
                self.tracks.append((net, layer, points, self.widths[layer]))

    def copper(self):
        """[(net, layer, shape)] of everything the plan would add."""
        shapes = [(net, layer, LineString(points).buffer(width / 2)) for net, layer, points, width in self.tracks]
        for net, position in self.vias:
            for layer in self.board.copper_layers:
                shapes.append((net, layer, Point(position).buffer(self.via_diameter / 2)))
        return shapes

    def leg_lengths(self):
        """{net: track length + via barrels} of the plan."""
        stackup = Stackup(self.board.path)
        lengths = {self.p: 0.0, self.n: 0.0}
        for net, _layer, points, _width in self.tracks:
            lengths[net] += LineString(points).length
        for index in range(1, len(self.runs)):
            barrel = stackup.barrel_mm(self.runs[index - 1][0], self.runs[index][0])
            lengths[self.p] += barrel
            lengths[self.n] += barrel
        return lengths


def nearest_pad(board, net, point, layer=None):
    pads = [pad for pad in board.net_pads(net) if layer is None or pad.layer == layer]
    return min(pads, key=lambda pad: pad.shape.distance(Point(point)), default=None)


def check_clearance(board, shapes, own_nets):
    """[(gap, required, layer, new net, other net, other label, where)] for new copper too close to other nets."""
    violations = []
    for net, layer, shape in shapes:
        for item in board.nearby(layer, shape, board.rules.clearance(net, "") + 0.5):
            if item.net == net or (item.net in own_nets and net in own_nets):
                continue
            required = 0.0 if item.kind == "keepout" else board.rules.clearance(net, item.net)
            gap = shape.distance(item.shape)
            if gap < required - 1e-6 or (item.kind == "keepout" and shape.intersects(item.shape)):
                where = shape.intersection(item.shape.buffer(required)).centroid if gap < required else shape.centroid
                violations.append((gap, required, layer, net, item.net or "keep-out", item.label, (round(where.x, 3), round(where.y, 3))))
    violations += new_copper_conflicts(board, shapes)
    return sorted(set(violations))


def new_copper_conflicts(board, shapes):
    """New pieces of different nets too close to each other (e.g. a GND via against a signal leg)."""
    conflicts = []
    for i, (net_a, layer_a, shape_a) in enumerate(shapes):
        for net_b, layer_b, shape_b in shapes[i + 1:]:
            if layer_a != layer_b or net_a == net_b:
                continue
            required = board.rules.clearance(net_a, net_b)
            gap = shape_a.distance(shape_b)
            if gap < required - 1e-6:
                where = shape_a.intersection(shape_b.buffer(required)).centroid
                conflicts.append((gap, required, layer_a, net_a, net_b, "new copper", (round(where.x, 3), round(where.y, 3))))
    return conflicts


def report_plan(plan, violations):
    lengths = plan.leg_lengths()
    print(f"plan: {len(plan.tracks)} track runs, {len(plan.vias)} vias "
          f"({sum(1 for net, _ in plan.vias if net == GROUND_NET)} GND); P side: {'left' if plan.side > 0 else 'right'}")
    print(f"lengths: {plan.p} {lengths[plan.p]:.4f} mm, {plan.n} {lengths[plan.n]:.4f} mm, "
          f"skew {abs(lengths[plan.p] - lengths[plan.n]):.4f} mm")
    if not violations:
        print("clearance check: ok")
        return
    print(f"clearance check: {len(violations)} violations (gap < required):")
    for gap, required, layer, net, other, label, where in violations[:VIOLATIONS_SHOWN]:
        print(f"  {layer:7} {net} vs {other} ({label}): gap {gap:.4f} < {required:.4f} mm near {where}")


def write_plan(board, plan):
    for net, layer, points, width in plan.tracks:
        for start, end in zip(points, points[1:]):
            if math.dist(start, end) > SAME_POINT_MM:
                add_track(board, net, layer, start, end, width)
    for net, position in plan.vias:
        add_via(board, net, position, plan.via_diameter, plan.via_drill)


def add_track(board, net, layer, start, end, width):
    track = pcbnew.PCB_TRACK(board.pcb)
    track.SetStart(pcbnew.VECTOR2I(nm(start[0]), nm(start[1])))
    track.SetEnd(pcbnew.VECTOR2I(nm(end[0]), nm(end[1])))
    track.SetWidth(nm(width))
    track.SetLayer(board.layer_ids[layer])
    track.SetNet(board.pcb.FindNet(net))
    board.pcb.Add(track)


def add_via(board, net, position, diameter, drill):
    via = pcbnew.PCB_VIA(board.pcb)
    via.SetViaType(pcbnew.VIATYPE_THROUGH)
    via.SetPosition(pcbnew.VECTOR2I(nm(position[0]), nm(position[1])))
    via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    via.SetWidth(pcbnew.F_Cu, nm(diameter))
    via.SetDrill(nm(drill))
    via.SetNet(board.pcb.FindNet(net))
    board.pcb.Add(via)


def add_delete_arguments(parser):
    parser.add_argument("names", nargs="+", help="nets whose tracks and vias are removed")
    parser.add_argument("--box", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"), help="only inside this region")


def run_delete(board, arguments):
    from shapely.geometry import box
    region = box(*arguments.box) if arguments.box else None
    doomed = [track for track in board.pcb.GetTracks() if track.GetNetname() in arguments.names
              and (region is None or region.intersects(Point(board_model.xy(track.GetPosition()))
                                                        if track.GetClass() == "PCB_VIA" else
                                                        LineString(board_model.track_centerline(track))))]
    for track in doomed:
        board.pcb.Remove(track)
    board.save()
    print(f"removed {len(doomed)} tracks/vias of {', '.join(arguments.names)}")
