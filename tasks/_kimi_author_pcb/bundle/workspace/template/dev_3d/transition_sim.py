"""Full-wave (openEMS FDTD) check of the differential core-PTH-to-ball transition of pkg_substrate_route (dev prototype).

Modelled region, bottom half of the path for both nets: core PTH (L5 -> L6) -> staggered microvias L6 -> L7 -> L8 -> L9
-> L10 -> 500 um ball pad on L10 -> solder ball -> PCB ground plane. GND planes on L4, L5, L6, L7, L9 and a GND fill on
L8 carry the voids (anti-pads, ball-pad cutouts) listed in the geometry; GND PTHs, GND return microvias and GND balls
(with their L9 -> L10 microvia) join the planes. Lengths in mm, KiCad axes (x right, y down); z is height above the PCB
ground plane. Side walls are PML (the planes run on into it, as if infinite); z-min is the PCB plane, z-max a PEC plane
one build-up dielectric above L4 (stands in for the upper reference of the L3 stripline).

Ports: one 50-ohm lumped port per net at the PTH top (L5 pad up to the top wall, through the L4 anti-pad, where the
upward microvias would run), driven with opposite polarity (--mode differential, 100-ohm reference) or the same
polarity (--mode common, 25-ohm reference); one 50-ohm lumped port per net under its solder ball, to the PCB plane.

  python3 transition_sim.py [--geometry geometry.json] [--no-cutout] [--cutout-l8] [--no-return-vias] [--no-l8-fill]
                            [--mesh-scale 1.0] [--side-walls pml|pec] [--mode differential|common] [--tag name]
                            [--setup-only] [--write-geometry path]

--geometry takes all positions from a JSON file (format: see default_geometry(); --write-geometry dumps the default
design as a template), which is how a grader would feed the solver's actual board; the design flags are then ignored.
Results (summary values plus the S11 / S21 curves and the TDR profile) go to out/<tag>.json; the summary is printed.
"""
import argparse
import json
import math
import os
import resource
import shutil
import sys
import tempfile
import threading
import time

import numpy as np

# --- stackup and design rules (copied from ../geometry.py so this folder runs on its own in the pod) ----------------
COPPER_THICKNESS = 0.015
BUILDUP_DIELECTRIC_THICKNESS = 0.030
BUILDUP_DK, BUILDUP_DF = 3.3, 0.0044
CORE_THICKNESS = 0.800
CORE_DK, CORE_DF = 4.4, 0.010
MICROVIA_DRILL, MICROVIA_PAD = 0.060, 0.100
PTH_DRILL, PTH_PAD = 0.150, 0.300
BALL_PAD = 0.500
BALL_PITCH = 0.800
TARGET_BALL_CENTRES = {"P": (4.0, 2.0), "N": (4.8, 2.0)}     # balls (1, 2) and (2, 2) of the ball field
TARGET_PTH_OFFSET_Y = -0.45

# --- default design of the transition (choices of this prototype, not stated in geometry.py) -------------------------
MICROVIA_STAGGER = 0.120               # hop-to-hop centre offset towards the ball (rule: >= 0.110)
PTH_ANTIPAD = 0.450                    # 75 um ring around the 300 um PTH pad on L5 / L6
MICROVIA_ANTIPAD_CLEARANCE = 0.050     # plane clearance around microvia landings on L7 / L8 / L9
GND_PTH_OUTBOARD = 0.500               # GND PTHs beside the signal PTHs, on the far side from the partner
RETURN_VIA_OUTBOARD = 0.300            # GND microvia per signal hop, on the far side from the partner
CROP_X = (2.9, 5.9)                    # wide enough to hold the six GND balls around the pair
CROP_Y = (0.85, 3.1)
GND_BALL_OFFSETS = [(-BALL_PITCH, 0.0), (BALL_PITCH, 0.0), (0.0, -BALL_PITCH), (0.0, BALL_PITCH)]   # per signal ball

# --- PCB side --------------------------------------------------------------------------------------------------------
BALL_STANDOFF = 0.300                  # PCB ground plane to the L10 copper
SOLDER_BALL_DIAMETER = 0.400
BALL_PORT_HEIGHT = 0.050               # lumped port between the bottom of the ball and the PCB plane
BALL_PORT_HALF_SIDE = 0.150
TOP_PORT_HALF_SIDE = MICROVIA_DRILL / 2   # the L5 -> L4 -> L3 microvias the port stands in for
PORT_RESISTANCE_OHM = 50.0
MODE_REFERENCE_OHM = {"differential": 2 * PORT_RESISTANCE_OHM, "common": PORT_RESISTANCE_OHM / 2}
N_POLARITY = {"differential": -1, "common": 1}   # excitation sign of the N top port (P is +1)

# --- solver settings -------------------------------------------------------------------------------------------------
F_MIN_HZ, F_MAX_HZ = 1e9, 30e9         # reported band
EXCITATION_F_MAX_HZ = 40e9             # excited band (wider, for the TDR)
F_STEP_HZ = 0.1e9
LOSS_REFERENCE_HZ = 13e9               # frequency at which Df is turned into a conductivity
END_CRITERIA = 1e-4                    # -40 dB energy decay
MAX_TIMESTEPS = 1_000_000              # the energy criterion stops long before this
WALL_CLOCK_LIMIT_S = 780               # abort (gracefully, via openEMS's ABORT file) before the 900 s pod exec cap
THREADS = 2
BASE_FINE_CELL = 0.020                 # uniform in-plane cell over each net's via/pad zone, at mesh scale 1
BASE_COARSE_CELL = 0.080               # largest in-plane cell away from the nets, at mesh scale 1
BASE_CORE_CELL = 0.050                 # largest z cell inside the core, at mesh scale 1
BASE_BUILDUP_CELLS = 2                 # z cells across each 30 um build-up dielectric, at mesh scale 1
MESH_GRADING_RATIO = 1.4
FINE_ZONE_MARGIN = 0.080               # fine mesh reaches this far beyond each net's copper (covers anti-pads)
MIN_LINE_GAP_FRACTION = 0.4            # mesh lines closer than this times the fine cell are merged
# Side walls: PML (planes run on into the absorber, as if infinite) or PEC (a GND fence at the crop edge). MUR is
# unstable here (energy grows without bound with PEC planes crossing it). z-min is the PCB plane, z-max a plane one
# build-up dielectric above L4 (stands in for the L3 stripline's upper reference).
SIDE_WALL_CONDITIONS = {"pml": "PML_8", "pec": "PEC"}
PML_CELLS = 8
PML_EXTRA_MARGIN = 0.050               # the absorber starts this far beyond the crop
SUMMARY_FREQUENCIES_GHZ = (13.0, 26.5)
SUMMARY_BAND_GHZ = (1.0, 26.5)
TDR_RISE_TIME_S = 15e-12               # 10-90 % rise time of the TDR step
TDR_WINDOW_S = 80e-12                  # impedance minimum is taken over this much round-trip time
TDR_FREQUENCY_STEP_HZ = 0.05e9
TDR_PADDING_FACTOR = 16                # zero padding of the spectrum, for a ~2 ps time step
OUTPUT_DIR = "out"
EPSILON_0 = 8.854187817e-12
PASSIVITY_TOLERANCE = 1.01              # |Sdd11| above this means the run went unstable

BUILDUP_LAYERS_BOTTOM_UP = ["L10", "L9", "L8", "L7", "L6"]
PRIORITY_DIELECTRIC, PRIORITY_PLANE, PRIORITY_VOID, PRIORITY_SIGNAL, PRIORITY_PORT = 1, 10, 20, 30, 50


def main():
    """Build the transition from the default design or a JSON geometry, solve it and write out/<tag>.json."""
    args = parse_args()
    geometry = load_geometry(args)
    if args.write_geometry:
        with open(args.write_geometry, "w") as geometry_file:
            json.dump(geometry, geometry_file, indent=1)
        return
    result = solve_transition(geometry, args.mesh_scale, args.side_walls, args.mode, args.setup_only)
    result.update(tag=args.tag, mode=args.mode, mesh_scale=args.mesh_scale, side_walls=args.side_walls, geometry=geometry)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, args.tag + ".json"), "w") as result_file:
        json.dump(result, result_file)
    print(json.dumps({key: value for key, value in result.items() if key not in ("geometry", "curve")}))


def parse_args():
    """Read the command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--geometry", default="")
    parser.add_argument("--no-cutout", action="store_true")
    parser.add_argument("--cutout-l8", action="store_true", help="also cut the L8 fill under each ball pad")
    parser.add_argument("--no-return-vias", action="store_true")
    parser.add_argument("--no-l8-fill", action="store_true")
    parser.add_argument("--mesh-scale", type=float, default=1.0)
    parser.add_argument("--side-walls", choices=sorted(SIDE_WALL_CONDITIONS), default="pml")
    parser.add_argument("--mode", choices=sorted(N_POLARITY), default="differential")
    parser.add_argument("--tag", default="run")
    parser.add_argument("--setup-only", action="store_true")
    parser.add_argument("--write-geometry", default="")
    return parser.parse_args()


def load_geometry(args):
    """Return the geometry dict: from --geometry if given, else the default design shaped by the flags."""
    if args.geometry:
        with open(args.geometry) as geometry_file:
            return json.load(geometry_file)
    return default_geometry(has_cutout=not args.no_cutout, has_l8_cutout=args.cutout_l8,
                            has_return_vias=not args.no_return_vias, has_l8_fill=not args.no_l8_fill)


# === geometry ========================================================================================================

def default_geometry(has_cutout, has_l8_cutout, has_return_vias, has_l8_fill):
    """The default design in the JSON geometry format.

    Keys: "crop_x" / "crop_y" [min, max]; "ground_planes" [layer]; "signal_copper" {net: [stadium]} (pads, landings,
    traces); "signal_vias" {net: [via]}; "voids" [stadium] cut from the GND planes; "gnd_vias" [via] (GND PTHs and
    return microvias); "gnd_balls" [[x, y]]; "ports" {net: {"top": [x, y] (PTH top), "ball": [x, y]}}. Nets are "P"
    and "N". A stadium is {"layer", "a": [x, y], "b": [x, y], "width"} (a circle when a == b); a via is
    {"at": [x, y], "from": layer, "to": layer, "drill"}. Layers are named L4 .. L10.
    """
    geometry = {"crop_x": list(CROP_X), "crop_y": list(CROP_Y),
                "ground_planes": ["L4", "L5", "L6", "L7", "L9"] + (["L8"] if has_l8_fill else []),
                "signal_copper": {}, "signal_vias": {}, "voids": [], "gnd_vias": [], "gnd_balls": [], "ports": {}}
    for net, (ball_x, ball_y) in TARGET_BALL_CENTRES.items():
        outboard_sign = -1 if net == "P" else 1
        add_default_net(geometry, net, ball_x, ball_y, outboard_sign, has_return_vias)
        cutout_layers = (["L9"] if has_cutout else []) + (["L8"] if has_l8_cutout else [])
        for layer in cutout_layers:
            geometry["voids"].append(stadium(layer, (ball_x, ball_y), (ball_x, ball_y), BALL_PAD))
    signal_balls = [tuple(ball) for ball in TARGET_BALL_CENTRES.values()]
    for ball_x, ball_y in signal_balls:
        for offset_x, offset_y in GND_BALL_OFFSETS:
            gnd_ball = [round(ball_x + offset_x, 4), round(ball_y + offset_y, 4)]
            if tuple(gnd_ball) not in signal_balls and gnd_ball not in geometry["gnd_balls"]:
                geometry["gnd_balls"].append(gnd_ball)
    return geometry


def add_default_net(geometry, net, ball_x, ball_y, outboard_sign, has_return_vias):
    """Add one net's PTH, microvia chain, landings, ball pad, anti-pads, GND PTH, return vias and ports."""
    pth = (ball_x, round(ball_y + TARGET_PTH_OFFSET_Y, 4))
    hop_layers = [("L6", "L7"), ("L7", "L8"), ("L8", "L9"), ("L9", "L10")]
    hop_centres = [(ball_x, round(pth[1] + i * MICROVIA_STAGGER, 4)) for i in range(len(hop_layers))]
    copper = [stadium("L5", pth, pth, PTH_PAD), stadium("L6", pth, pth, PTH_PAD),
              stadium("L10", (ball_x, ball_y), (ball_x, ball_y), BALL_PAD)]
    vias = [via(pth, "L5", "L6", PTH_DRILL)]
    for (top, bottom), centre in zip(hop_layers, hop_centres):
        vias.append(via(centre, top, bottom, MICROVIA_DRILL))
    for i, landing_layer in enumerate(["L7", "L8", "L9"]):
        copper.append(stadium(landing_layer, hop_centres[i], hop_centres[i + 1], MICROVIA_PAD))
        geometry["voids"].append(stadium(landing_layer, hop_centres[i], hop_centres[i + 1],
                                         MICROVIA_PAD + 2 * MICROVIA_ANTIPAD_CLEARANCE))
    # PTH anti-pads on its own layers, and voids in the planes facing its pads (L4 above, L7 below), where the
    # locked board would carry them; L4's void is also where the upward microvia (the feed port) passes.
    geometry["voids"] += [stadium(layer, pth, pth, PTH_ANTIPAD) for layer in ("L4", "L5", "L6", "L7")]
    geometry["gnd_vias"].append(via((round(ball_x + outboard_sign * GND_PTH_OUTBOARD, 4), pth[1]), "L5", "L6", PTH_DRILL))
    if has_return_vias:
        for (top, bottom), centre in zip(hop_layers[:3], hop_centres[:3]):
            return_via_at = (round(ball_x + outboard_sign * RETURN_VIA_OUTBOARD, 4), centre[1])
            geometry["gnd_vias"].append(via(return_via_at, top, bottom, MICROVIA_DRILL))
    geometry["signal_copper"][net] = copper
    geometry["signal_vias"][net] = vias
    geometry["ports"][net] = {"top": list(pth), "ball": [ball_x, ball_y]}


def stadium(layer, a, b, width):
    """A round-ended segment on one copper layer (a circle when a == b)."""
    return {"layer": layer, "a": list(a), "b": list(b), "width": width}


def via(at, from_layer, to_layer, drill):
    """A filled via between two copper layers."""
    return {"at": list(at), "from": from_layer, "to": to_layer, "drill": drill}


def layer_z_ranges():
    """{layer: (z_bottom, z_top)} of every modelled copper layer, plus the z of the top wall."""
    z_ranges, z_bottom = {}, BALL_STANDOFF
    for layer in BUILDUP_LAYERS_BOTTOM_UP:
        z_ranges[layer] = (z_bottom, z_bottom + COPPER_THICKNESS)
        z_bottom += COPPER_THICKNESS + BUILDUP_DIELECTRIC_THICKNESS
    l5_bottom = z_ranges["L6"][1] + CORE_THICKNESS
    z_ranges["L5"] = (l5_bottom, l5_bottom + COPPER_THICKNESS)
    l4_bottom = z_ranges["L5"][1] + BUILDUP_DIELECTRIC_THICKNESS
    z_ranges["L4"] = (l4_bottom, l4_bottom + COPPER_THICKNESS)
    return z_ranges, z_ranges["L4"][1] + BUILDUP_DIELECTRIC_THICKNESS


# === model ===========================================================================================================

def solve_transition(geometry, mesh_scale, side_walls, mode, is_setup_only):
    """Build and run the FDTD model; return run statistics and the differential results."""
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS
    sim_dir = tempfile.mkdtemp(prefix="pkg3d_")
    start_dir = os.getcwd()                    # openEMS chdir()s into sim_dir and does not come back
    try:
        fdtd = openEMS(NrTS=MAX_TIMESTEPS, EndCriteria=END_CRITERIA)
        fdtd.SetGaussExcite((EXCITATION_F_MAX_HZ + F_MIN_HZ) / 2, (EXCITATION_F_MAX_HZ - F_MIN_HZ) / 2)
        fdtd.SetBoundaryCond([SIDE_WALL_CONDITIONS[side_walls]] * 4 + ["PEC", "PEC"])
        csx = ContinuousStructure()
        fdtd.SetCSX(csx)
        domain = simulation_domain(geometry, mesh_scale, side_walls)
        add_structure(csx, geometry, domain)
        ports = add_ports(fdtd, geometry, N_POLARITY[mode])
        cell_count, min_cells_mm = build_mesh(csx, geometry, domain, mesh_scale)
        stats = {"cells": cell_count, "min_cell_um": [round(1000 * size, 2) for size in min_cells_mm]}
        if is_setup_only:
            return stats
        stats.update(run_with_watchdog(fdtd, sim_dir))
        stats.update(mode_results(ports, sim_dir, mode))
        return stats
    finally:
        os.chdir(start_dir)
        shutil.rmtree(sim_dir, ignore_errors=True)


def simulation_domain(geometry, mesh_scale, side_walls):
    """In-plane extent ((x0, x1), (y0, y1)): the crop, plus room for the absorber when the side walls are PML."""
    margin = PML_CELLS * BASE_COARSE_CELL / mesh_scale + PML_EXTRA_MARGIN if side_walls == "pml" else 0.0
    return tuple((crop_start - margin, crop_end + margin) for crop_start, crop_end in (geometry["crop_x"], geometry["crop_y"]))


def add_structure(csx, geometry, domain):
    """Add dielectrics, GND planes with their voids, GND vias and the signal copper of both nets."""
    z_ranges, top_wall_z = layer_z_ranges()
    (x0, x1), (y0, y1) = domain
    buildup = csx.AddMaterial("buildup", epsilon=BUILDUP_DK, kappa=loss_conductivity(BUILDUP_DK, BUILDUP_DF))
    core = csx.AddMaterial("core", epsilon=CORE_DK, kappa=loss_conductivity(CORE_DK, CORE_DF))
    buildup.AddBox([x0, y0, z_ranges["L10"][1]], [x1, y1, z_ranges["L6"][1]], priority=PRIORITY_DIELECTRIC)
    core.AddBox([x0, y0, z_ranges["L6"][1]], [x1, y1, z_ranges["L5"][0]], priority=PRIORITY_DIELECTRIC)
    buildup.AddBox([x0, y0, z_ranges["L5"][0]], [x1, y1, top_wall_z], priority=PRIORITY_DIELECTRIC)
    copper = csx.AddMetal("copper")
    for layer in geometry["ground_planes"]:
        copper.AddBox([x0, y0, z_ranges[layer][0]], [x1, y1, z_ranges[layer][1]], priority=PRIORITY_PLANE)
    for void in geometry["voids"]:
        add_stadium(buildup, void, z_ranges, PRIORITY_VOID)
    for gnd_via in geometry["gnd_vias"]:
        add_via(copper, gnd_via, z_ranges)
    for net in geometry["signal_copper"]:
        for shape in geometry["signal_copper"][net]:
            add_stadium(copper, shape, z_ranges, PRIORITY_SIGNAL)
        for signal_via in geometry["signal_vias"][net]:
            add_via(copper, signal_via, z_ranges)
    add_solder_balls(copper, geometry, z_ranges)
    add_gnd_balls(copper, geometry, z_ranges)


def loss_conductivity(dk, df):
    """Conductivity that gives loss tangent df at LOSS_REFERENCE_HZ."""
    return 2 * math.pi * LOSS_REFERENCE_HZ * EPSILON_0 * dk * df


def add_stadium(prop, shape, z_ranges, priority):
    """Add a round-ended segment through the thickness of its copper layer."""
    z_bottom, z_top = z_ranges[shape["layer"]]
    (ax, ay), (bx, by), radius = shape["a"], shape["b"], shape["width"] / 2
    for x, y in {(ax, ay), (bx, by)}:
        prop.AddCylinder([x, y, z_bottom], [x, y, z_top], radius, priority=priority)
    if (ax, ay) == (bx, by):
        return
    if ax == bx or ay == by:                   # axis-aligned: a box keeps the edges on mesh lines
        prop.AddBox([min(ax, bx) - radius * (ax == bx), min(ay, by) - radius * (ay == by), z_bottom],
                    [max(ax, bx) + radius * (ax == bx), max(ay, by) + radius * (ay == by), z_top], priority=priority)
        return
    length = math.hypot(bx - ax, by - ay)
    normal_x, normal_y = -(by - ay) / length * radius, (bx - ax) / length * radius
    corners = np.array([[ax + normal_x, bx + normal_x, bx - normal_x, ax - normal_x],
                        [ay + normal_y, by + normal_y, by - normal_y, ay - normal_y]])
    prop.AddLinPoly(corners, "z", z_bottom, z_top - z_bottom, priority=priority)


def add_via(prop, via_shape, z_ranges, priority=PRIORITY_SIGNAL):
    """Add a filled via cylinder spanning both of its copper layers."""
    x, y = via_shape["at"]
    z_values = z_ranges[via_shape["from"]] + z_ranges[via_shape["to"]]
    prop.AddCylinder([x, y, min(z_values)], [x, y, max(z_values)], via_shape["drill"] / 2, priority=priority)


def add_solder_balls(prop, geometry, z_ranges):
    """Add one solder ball (a cylinder) under each signal ball pad, stopping at the ball port."""
    for net_ports in geometry["ports"].values():
        x, y = net_ports["ball"]
        prop.AddCylinder([x, y, BALL_PORT_HEIGHT], [x, y, z_ranges["L10"][0]], SOLDER_BALL_DIAMETER / 2,
                         priority=PRIORITY_SIGNAL)


def add_gnd_balls(prop, geometry, z_ranges):
    """Add each GND ball: L10 pad, solder ball down to the PCB plane, and a microvia up to the L9 plane."""
    for x, y in geometry.get("gnd_balls", []):
        add_stadium(prop, stadium("L10", (x, y), (x, y), BALL_PAD), z_ranges, PRIORITY_SIGNAL)
        prop.AddCylinder([x, y, 0.0], [x, y, z_ranges["L10"][0]], SOLDER_BALL_DIAMETER / 2, priority=PRIORITY_SIGNAL)
        add_via(prop, via((x, y), "L9", "L10", MICROVIA_DRILL), z_ranges)


def add_ports(fdtd, geometry, n_polarity):
    """Add the top (driven) and ball (terminating) lumped ports; return them by (net, end)."""
    z_ranges, top_wall_z = layer_z_ranges()
    ports, port_number = {}, 1
    for net, polarity in (("P", 1), ("N", n_polarity)):
        top_x, top_y = geometry["ports"][net]["top"]
        ball_x, ball_y = geometry["ports"][net]["ball"]
        ports[net, "top"] = fdtd.AddLumpedPort(
            port_number, PORT_RESISTANCE_OHM, [top_x - TOP_PORT_HALF_SIDE, top_y - TOP_PORT_HALF_SIDE, z_ranges["L5"][1]],
            [top_x + TOP_PORT_HALF_SIDE, top_y + TOP_PORT_HALF_SIDE, top_wall_z], "z", excite=polarity,
            priority=PRIORITY_PORT)
        ports[net, "ball"] = fdtd.AddLumpedPort(
            port_number + 1, PORT_RESISTANCE_OHM, [ball_x - BALL_PORT_HALF_SIDE, ball_y - BALL_PORT_HALF_SIDE, 0.0],
            [ball_x + BALL_PORT_HALF_SIDE, ball_y + BALL_PORT_HALF_SIDE, BALL_PORT_HEIGHT], "z", priority=PRIORITY_PORT)
        port_number += 2
    return ports


# === mesh ============================================================================================================

def build_mesh(csx, geometry, domain, mesh_scale):
    """Graded mesh: edge lines on every feature, uniform fine cells over each net's zone, graded out to coarse."""
    mesh = csx.GetGrid()
    mesh.SetDeltaUnit(1e-3)
    fine_cell, coarse_cell = BASE_FINE_CELL / mesh_scale, BASE_COARSE_CELL / mesh_scale
    edges_x, edges_y, zones = in_plane_features(geometry)
    for axis, edges, zone_index in (("x", edges_x, 0), ("y", edges_y, 1)):
        zone_ranges = [zone[zone_index] for zone in zones]
        crop_and_domain = list(geometry["crop_" + axis]) + list(domain[zone_index])
        mesh.AddLine(axis, axis_lines(edges + crop_and_domain, zone_ranges, fine_cell))
        mesh.SmoothMeshLines(axis, coarse_cell, MESH_GRADING_RATIO)
    mesh.AddLine("z", z_lines(mesh_scale))
    mesh.SmoothMeshLines("z", BASE_CORE_CELL / mesh_scale, MESH_GRADING_RATIO)
    lines = [np.array(mesh.GetLines(axis)) for axis in "xyz"]
    return int(np.prod([len(axis_lines_mm) - 1 for axis_lines_mm in lines])), [float(np.min(np.diff(axis_lines_mm))) for axis_lines_mm in lines]


def in_plane_features(geometry):
    """Edge coordinates of all shapes, vias and ports in x and y, and each net's fine zone ((x0, x1), (y0, y1))."""
    zones = []
    for net_copper in geometry["signal_copper"].values():
        zone_x, zone_y = [], []
        for shape in net_copper:
            shape_x, shape_y = stadium_edges(shape)
            zone_x += shape_x
            zone_y += shape_y
        zones.append(((min(zone_x) - FINE_ZONE_MARGIN, max(zone_x) + FINE_ZONE_MARGIN),
                      (min(zone_y) - FINE_ZONE_MARGIN, max(zone_y) + FINE_ZONE_MARGIN)))
    feature_edges = [stadium_edges(shape) for shapes in geometry["signal_copper"].values() for shape in shapes]
    feature_edges += [stadium_edges(void) for void in geometry["voids"]]
    feature_edges += [stadium_edges(via_as_stadium(via_shape)) for via_shape in via_list(geometry)]
    feature_edges += [port_edges(net_ports) for net_ports in geometry["ports"].values()]
    for x, y in geometry.get("gnd_balls", []):
        feature_edges.append(stadium_edges(stadium("L10", (x, y), (x, y), BALL_PAD)))
        feature_edges.append(stadium_edges(stadium("L10", (x, y), (x, y), SOLDER_BALL_DIAMETER)))
    edges_x = [x for shape_x, _ in feature_edges for x in shape_x]
    edges_y = [y for _, shape_y in feature_edges for y in shape_y]
    return edges_x, edges_y, zones


def via_list(geometry):
    """All signal and GND vias."""
    return [v for vias in geometry["signal_vias"].values() for v in vias] + geometry["gnd_vias"]


def via_as_stadium(via_shape):
    """A via's footprint as a circle stadium."""
    return {"a": via_shape["at"], "b": via_shape["at"], "width": via_shape["drill"]}


def stadium_edges(shape):
    """x and y coordinates of the centres and outer extents of a stadium."""
    radius = shape["width"] / 2
    xs = [shape["a"][0], shape["b"][0]]
    ys = [shape["a"][1], shape["b"][1]]
    return xs + [min(xs) - radius, max(xs) + radius], ys + [min(ys) - radius, max(ys) + radius]


def port_edges(net_ports):
    """x and y edges of both lumped ports of a net."""
    xs, ys = [], []
    for end, half_side in (("top", TOP_PORT_HALF_SIDE), ("ball", BALL_PORT_HALF_SIDE)):
        x, y = net_ports[end]
        xs += [x - half_side, x + half_side]
        ys += [y - half_side, y + half_side]
    return xs, ys


def axis_lines(edges, zone_ranges, fine_cell):
    """Feature edges plus uniform fine lines inside the zones, with near-duplicates merged."""
    lines = sorted(set(round(edge, 6) for edge in edges))
    for zone_start, zone_end in zone_ranges:
        cell_count = max(1, math.ceil((zone_end - zone_start) / fine_cell))
        zone_lines = np.linspace(zone_start, zone_end, cell_count + 1)
        lines += [float(line) for line in zone_lines if min(abs(line - edge) for edge in edges) > fine_cell / 2]
    return merge_close_lines(sorted(lines), fine_cell * MIN_LINE_GAP_FRACTION)


def merge_close_lines(sorted_lines, min_gap):
    """Drop lines closer than min_gap to the previous kept line."""
    kept = [sorted_lines[0]]
    for line in sorted_lines[1:]:
        if line - kept[-1] >= min_gap:
            kept.append(line)
    return kept


def z_lines(mesh_scale):
    """Lines on every copper face, BASE_BUILDUP_CELLS * scale cells per build-up dielectric, the port gap and walls."""
    z_ranges, top_wall_z = layer_z_ranges()
    lines = [0.0, BALL_PORT_HEIGHT, top_wall_z]
    for z_bottom, z_top in z_ranges.values():
        lines += [z_bottom, z_top]
    dielectric_cells = max(1, round(BASE_BUILDUP_CELLS * mesh_scale))
    dielectric_bottoms = [z_ranges[layer][1] for layer in BUILDUP_LAYERS_BOTTOM_UP[:-1] + ["L5", "L4"]]
    for z_bottom in dielectric_bottoms:
        lines += list(np.linspace(z_bottom, z_bottom + BUILDUP_DIELECTRIC_THICKNESS, dielectric_cells + 1))
    return sorted(set(round(line, 6) for line in lines))


# === run and results =================================================================================================

def run_with_watchdog(fdtd, sim_dir):
    """Run openEMS; stop it gracefully (ABORT file) if it passes WALL_CLOCK_LIMIT_S. Return time and memory."""
    abort_timer = threading.Timer(WALL_CLOCK_LIMIT_S, lambda: open(os.path.join(sim_dir, "ABORT"), "w").close())
    abort_timer.start()
    start_s = time.time()
    try:
        fdtd.Run(sim_dir, cleanup=True, verbose=0, numThreads=THREADS)
    finally:
        abort_timer.cancel()
    return {"solve_s": round(time.time() - start_s, 1), "was_aborted": os.path.exists(os.path.join(sim_dir, "ABORT")),
            "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
            "cgroup_peak_mb": read_cgroup_peak_mb()}


def read_cgroup_peak_mb():
    """Peak memory of the whole pod (cgroup v2), or None outside a container."""
    try:
        with open("/sys/fs/cgroup/memory.peak") as peak_file:
            return round(int(peak_file.read()) / 2 ** 20, 1)
    except OSError:
        return None


def mode_results(ports, sim_dir, mode):
    """S11 and |S21| of the driven mode (Sdd or Scc) over 1-30 GHz, summary values and the TDR impedance extremes.

    Keys are prefixed "sdd" / "zdiff" for the differential drive and "scc" / "zcomm" for the common drive."""
    s_prefix, z_prefix = ("sdd", "zdiff") if mode == "differential" else ("scc", "zcomm")
    frequencies_hz = np.arange(F_MIN_HZ, F_MAX_HZ + F_STEP_HZ / 2, F_STEP_HZ)
    s11, s21 = mode_s_parameters(ports, sim_dir, frequencies_hz, mode)
    s11_db = 20 * np.log10(np.abs(s11) + 1e-15)
    s21_db = 20 * np.log10(np.abs(s21) + 1e-15)
    in_band = (frequencies_hz >= SUMMARY_BAND_GHZ[0] * 1e9) & (frequencies_hz <= SUMMARY_BAND_GHZ[1] * 1e9)
    summary = {f"{s_prefix}11_db_at_{ghz}": round(float(np.interp(ghz * 1e9, frequencies_hz, s11_db)), 2)
               for ghz in SUMMARY_FREQUENCIES_GHZ}
    summary["is_valid"] = bool(np.all(np.isfinite(s11)) and np.max(np.abs(s11)) <= PASSIVITY_TOLERANCE)
    summary[f"{s_prefix}11_max_db_1_26p5"] = round(float(np.max(s11_db[in_band])), 2)
    summary[f"{s_prefix}11_max_at_ghz"] = round(float(frequencies_hz[in_band][np.argmax(s11_db[in_band])] / 1e9), 2)
    summary[f"{s_prefix}21_min_db_1_26p5"] = round(float(np.min(s21_db[in_band])), 2)
    times_ps, impedances_ohm = tdr_profile(ports, sim_dir, mode)
    summary[f"tdr_{z_prefix}_min_ohm"] = round(float(np.min(impedances_ohm)), 2)
    summary[f"tdr_{z_prefix}_min_at_ps"] = round(float(times_ps[np.argmin(impedances_ohm)]), 1)
    summary[f"tdr_{z_prefix}_max_ohm"] = round(float(np.max(impedances_ohm)), 2)
    summary[f"tdr_{z_prefix}_max_at_ps"] = round(float(times_ps[np.argmax(impedances_ohm)]), 1)
    summary["curve"] = {"f_ghz": [round(float(f) / 1e9, 2) for f in frequencies_hz],
                        f"{s_prefix}11_db": [round(float(v), 3) for v in s11_db],
                        f"{s_prefix}21_db": [round(float(v), 3) for v in s21_db],
                        "tdr_ps": [round(float(t), 2) for t in times_ps],
                        f"tdr_{z_prefix}_ohm": [round(float(z), 2) for z in impedances_ohm]}
    return summary


def mode_s_parameters(ports, sim_dir, frequencies_hz, mode):
    """S11 and S21 of the driven mode from the port voltages and currents.

    Differential: V = VP - VN, I = (IP - IN) / 2, reference 2 R. Common: V = (VP + VN) / 2, I = IP + IN, reference R / 2.
    The drive is pure (the other mode has no incident wave), so b1 / a1 is the mode's S11 for any layout."""
    for port in ports.values():
        port.CalcPort(sim_dir, frequencies_hz, ref_impedance=PORT_RESISTANCE_OHM)
    top_voltage, top_current = mode_voltage_current(ports, "top", mode)
    ball_voltage, _ = mode_voltage_current(ports, "ball", mode)
    reference_ohm = MODE_REFERENCE_OHM[mode]
    incident = (top_voltage + reference_ohm * top_current) / 2
    reflected = (top_voltage - reference_ohm * top_current) / 2
    return reflected / incident, ball_voltage / incident


def mode_voltage_current(ports, end, mode):
    """Mode voltage and current at one end (top or ball) of the pair."""
    port_p, port_n = ports["P", end], ports["N", end]
    if mode == "differential":
        return port_p.uf_tot - port_n.uf_tot, (port_p.if_tot - port_n.if_tot) / 2
    return (port_p.uf_tot + port_n.uf_tot) / 2, port_p.if_tot + port_n.if_tot


def tdr_profile(ports, sim_dir, mode):
    """Mode TDR impedance seen from the top port over the first TDR_WINDOW_S: (times_ps, impedances_ohm).

    Below F_MIN_HZ the excitation has little energy, so Sdd11 is interpolated linearly to its exact DC value of 0
    (all conductors are PEC and the ball ports are 50 ohm each)."""
    frequencies_hz = np.arange(0.0, EXCITATION_F_MAX_HZ + TDR_FREQUENCY_STEP_HZ / 2, TDR_FREQUENCY_STEP_HZ)
    is_excited = frequencies_hz >= F_MIN_HZ
    s11 = np.zeros(len(frequencies_hz), dtype=complex)
    s11[is_excited], _ = mode_s_parameters(ports, sim_dir, frequencies_hz[is_excited], mode)
    first_excited = np.argmax(is_excited)
    s11[:first_excited] = s11[first_excited] * frequencies_hz[:first_excited] / frequencies_hz[first_excited]
    sigma_s = TDR_RISE_TIME_S / 2.563          # Gaussian step: 10-90 % rise = 2.563 sigma
    spectrum = s11 * np.exp(-0.5 * (2 * math.pi * frequencies_hz * sigma_s) ** 2)
    padded_length = TDR_PADDING_FACTOR * len(spectrum)
    time_step_s = 1 / (padded_length * TDR_FREQUENCY_STEP_HZ)
    reflection = np.cumsum(np.fft.irfft(spectrum, n=padded_length))[: int(TDR_WINDOW_S / time_step_s)]
    impedances_ohm = MODE_REFERENCE_OHM[mode] * (1 + reflection) / (1 - reflection)
    return np.arange(len(reflection)) * time_step_s * 1e12, impedances_ohm

if __name__ == "__main__":
    sys.exit(main())
