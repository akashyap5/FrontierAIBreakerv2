"""`pcb info`, `pcb net`, `pcb query`, `pcb length`: read-only facts about the board (not named inspect: that is a standard module)."""

import math

from shapely.geometry import LineString, Point, box

from stackup import Stackup

QUERY_LIMIT = 40              # most items listed by one query
VIA_TOUCH_TOLERANCE_MM = 0.01


def add_info_arguments(parser):
    pass


def run_info(board, arguments):
    print("copper layers:", ", ".join(board.copper_layers))
    print("stack-up (top to bottom): name, type, thickness mm, epsilon_r")
    for name, kind, thickness, permittivity in Stackup(board.path).rows():
        print(f"  {name:12} {kind:14} {thickness:.4f} {permittivity if permittivity else ''}")
    print(f"board minimum clearance {board.rules.board_minimum_mm} mm; net-class clearances (mm):")
    for name, clearance in sorted(board.rules.class_clearance_mm.items()):
        print(f"  {name}: {clearance}")


def add_net_arguments(parser):
    parser.add_argument("names", nargs="+", help="net names")


def run_net(board, arguments):
    stackup = Stackup(board.path)
    for net in arguments.names:
        pads = sorted({(item.label, item.layer, round(item.shape.centroid.x, 4), round(item.shape.centroid.y, 4))
                       for item in board.net_pads(net)})
        print(f"{net}: class {board.rules.class_of(net)}, clearance to other nets >= {board.rules.clearance(net, '')} mm")
        for label, layer, x, y in pads:
            print(f"  pad {label} on {layer} at ({x}, {y})")
        tracks = [item for item in board.items if item.kind == "track" and item.net == net]
        vias = {id(item.item): item for item in board.items if item.kind == "via" and item.net == net}
        print(f"  copper: {len(tracks)} track pieces, {len(vias)} vias, routed length {routed_length(board, net, stackup):.4f} mm")


def add_query_arguments(parser):
    parser.add_argument("--at", nargs=2, type=float, metavar=("X", "Y"), help="a point")
    parser.add_argument("--box", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"), help="a region")
    parser.add_argument("--line", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"),
                        help="a centre line: lists copper near it and the free distance on each side")
    parser.add_argument("--layer", help="copper layer (default: all)")
    parser.add_argument("--radius", type=float, default=0.3, help="search radius around --at / --line (mm)")


def run_query(board, arguments):
    """Items near a point, inside a box, or along a line, nearest first, with the gap to each."""
    shape = query_shape(arguments)
    layers = [arguments.layer] if arguments.layer else board.copper_layers
    found = []
    for layer in layers:
        reach = 0 if arguments.box else arguments.radius
        for item in board.nearby(layer, shape, reach):
            found.append((item.shape.distance(shape), layer, item))
    found.sort(key=lambda entry: entry[0])
    for distance, layer, item in found[:QUERY_LIMIT]:
        print(f"  {distance:7.4f} mm  {layer:7} {item.kind:7} {item.net or '-':28} {item.label}")
    print(f"{len(found)} items" + (f" (first {QUERY_LIMIT} shown)" if len(found) > QUERY_LIMIT else ""))


def query_shape(arguments):
    if arguments.at:
        return Point(*arguments.at)
    if arguments.box:
        return box(*arguments.box)
    if arguments.line:
        return LineString([arguments.line[:2], arguments.line[2:]])
    raise SystemExit("give --at, --box or --line")


def add_length_arguments(parser):
    parser.add_argument("names", nargs="+", help="nets; with exactly two (P then N) the skew is printed too")


def run_length(board, arguments):
    stackup = Stackup(board.path)
    lengths = [(net, routed_length(board, net, stackup)) for net in arguments.names]
    for net, length in lengths:
        print(f"{net}: {length:.4f} mm (track + via barrel)")
    if len(lengths) == 2:
        skew = abs(lengths[0][1] - lengths[1][1])
        print(f"skew {skew:.4f} mm = {100 * skew / max(lengths[0][1], lengths[1][1], 1e-9):.4f} % of the longer leg")


def routed_length(board, net, stackup):
    """Track centre-line length plus, for each via, the barrel between the outermost layers its copper uses."""
    import board_model
    track_length = sum(LineString(board_model.track_centerline(item.item)).length
                       for item in board.items if item.kind == "track" and item.net == net)
    return track_length + sum(via_barrel(board, via, net, stackup) for via in net_vias(board, net))


def net_vias(board, net):
    return list({id(item.item): item.item for item in board.items if item.kind == "via" and item.net == net}.values())


def via_barrel(board, via, net, stackup):
    """Barrel length between the top- and bottom-most layers where this net's tracks or pads touch the via."""
    import board_model
    centre = Point(board_model.xy(via.GetPosition()))
    touching = [item.layer for item in board.items if item.net == net and item.kind in ("track", "pad")
                and item.shape.distance(centre) <= board_model.mm(via.GetWidth(board.layer_ids[item.layer])) / 2
                + VIA_TOUCH_TOLERANCE_MM]
    if len(set(touching)) < 2:
        return 0.0
    order = [layer for layer in board.copper_layers if layer in touching]
    return stackup.barrel_mm(order[0], order[-1])


def heading_deg(start, end):
    return math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))
