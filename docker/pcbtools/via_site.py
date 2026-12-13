"""`pcb via-site`: places near a point where a P/N through-via pair (and its GND vias) clears every layer."""

import math

from shapely.geometry import Point

CANDIDATE_STEP_MM = 0.1
AXIS_ANGLES_DEG = (0, 45, 90, 135)     # direction of the line through the P and N vias
SITES_SHOWN = 8
GROUND_NET = "GND"


def add_via_site_arguments(parser):
    parser.add_argument("--near", nargs=2, type=float, required=True, metavar=("X", "Y"))
    parser.add_argument("--radius", type=float, default=1.0, help="search radius (mm)")
    parser.add_argument("--nets", required=True, help="P,N")
    parser.add_argument("--diameter", type=float, default=0.45, help="via pad diameter (mm)")
    parser.add_argument("--pitch", type=float, help="P-to-N via centre distance (default: diameter + clearance)")
    parser.add_argument("--gnd-vias", type=int, choices=(0, 1, 2), default=2)
    parser.add_argument("--gnd-via-distance", type=float, help="signal-via to GND-via centre distance")
    parser.add_argument("--extra-gap", type=float, default=0.0, help="keep this much more than the clearance (mm)")


def run_via_site(board, arguments):
    p_net, n_net = arguments.nets.split(",")
    pitch = arguments.pitch or arguments.diameter + board.rules.clearance(p_net, n_net)
    gnd_distance = arguments.gnd_via_distance or arguments.diameter + board.rules.clearance(p_net, GROUND_NET)
    sites = []
    for centre in candidate_points(arguments.near, arguments.radius):
        for angle in AXIS_ANGLES_DEG:
            vias = via_layout(centre, angle, pitch, gnd_distance, arguments.gnd_vias, p_net, n_net)
            if is_clear(board, vias, arguments.diameter, arguments.extra_gap):
                sites.append((math.dist(centre, arguments.near), centre, angle))
    report_sites(board, sorted(sites)[:SITES_SHOWN], arguments.near, pitch)


def candidate_points(near, radius):
    steps = int(radius / CANDIDATE_STEP_MM)
    for i in range(-steps, steps + 1):
        for j in range(-steps, steps + 1):
            if math.hypot(i, j) * CANDIDATE_STEP_MM <= radius:
                yield (round(near[0] + i * CANDIDATE_STEP_MM, 3), round(near[1] + j * CANDIDATE_STEP_MM, 3))


def via_layout(centre, angle_deg, pitch, gnd_distance, gnd_count, p_net, n_net):
    """[(net, (x, y))]: P and N either side of the centre along the axis, GND vias outside them."""
    axis = (math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg)))

    def along(distance):
        return (centre[0] + axis[0] * distance, centre[1] + axis[1] * distance)
    vias = [(p_net, along(pitch / 2)), (n_net, along(-pitch / 2))]
    outer = pitch / 2 + gnd_distance
    return vias + [(GROUND_NET, along(sign * outer)) for sign in (1, -1)[:gnd_count]]


def is_clear(board, vias, diameter, extra_gap):
    """True when every via land clears other nets' copper and keep-outs on every copper layer, and the outline."""
    return all(is_land_clear(board, net, (round(x, 4), round(y, 4)), diameter, extra_gap) for net, (x, y) in vias)


LAND_CACHE = {}


def is_land_clear(board, net, position, diameter, extra_gap):
    key = (net, position, diameter, extra_gap)
    if key not in LAND_CACHE:
        LAND_CACHE[key] = check_land(board, net, position, diameter, extra_gap)
    return LAND_CACHE[key]


def check_land(board, net, position, diameter, extra_gap):
    """True when one via land clears other nets and keep-outs on every copper layer and sits inside the outline."""
    land = Point(position).buffer(diameter / 2)
    if not board.outline.contains(land):
        return False
    for layer in board.copper_layers:
        for item in board.nearby(layer, land, board.rules.clearance(net, "") + extra_gap + 0.3):
            if item.net == net and item.kind != "keepout":
                continue
            required = board.rules.clearance(net, item.net) + extra_gap
            if (item.kind == "keepout" and land.intersects(item.shape)) or land.distance(item.shape) < required:
                return False
    return True


def report_sites(board, sites, near, pitch):
    if not sites:
        print(f"no clear via site within the radius of {near}; try a larger --radius, fewer --gnd-vias, or another area")
        return
    print("clear via sites, nearest first (angles in board coordinates: x right, y down, 90 deg points down).")
    print("'existing GND via' is the nearest GND via already on the board, from the farther of the two signal vias.")
    for distance, centre, angle in sites:
        print(f"  ({centre[0]}, {centre[1]})  axis {angle:3d} deg  arrive heading {(angle + 90) % 360:3d} or "
              f"{(angle + 270) % 360:3d} deg  ({distance:.3f} mm away)  existing GND via "
              f"{nearest_ground_via_mm(board, centre, angle, pitch):.3f} mm")


def nearest_ground_via_mm(board, centre, angle_deg, pitch):
    """Centre distance from the farther signal via to the nearest existing GND via."""
    axis = (math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg)))
    signal_vias = [(centre[0] + axis[0] * sign * pitch / 2, centre[1] + axis[1] * sign * pitch / 2) for sign in (1, -1)]
    ground_vias = {(round(item.shape.centroid.x, 4), round(item.shape.centroid.y, 4))
                   for item in board.nearby(board.copper_layers[0], Point(centre), 3.0)
                   if item.kind == "via" and item.net == GROUND_NET}
    if not ground_vias:
        return math.inf
    return max(min(math.dist(signal, ground) for ground in ground_vias) for signal in signal_vias)
