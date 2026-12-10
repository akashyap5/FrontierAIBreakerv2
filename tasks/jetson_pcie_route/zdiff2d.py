"""2D quasi-static differential-impedance solver for an edge-coupled pair (stripline or microstrip).

Finite-volume Laplace solve on the pair's cross-section with finite conductor thickness, on a nonuniform grid that is
graded geometrically towards the conductor edges and corners. The pair's mirror symmetry is used: only the half
x >= 0 is meshed, with V = 0 on the symmetry plane for the odd mode and a zero-flux (Neumann) plane for the even mode.
Each mode is solved with the real dielectric and with air; the per-unit-length capacitance comes from the discrete
stored energy (C = sum of edge conductance * dV^2 at V_strip = 1), and

    Z_mode = 1 / (c * sqrt(C_mode * C_mode_air)),   eps_eff_mode = C_mode / C_mode_air,   Z_diff = 2 * Z_odd.

Stripline: solid GND planes below and above, homogeneous dielectric. Microstrip: GND below, dielectric below the
strips, air beside and above them; the open top and sides are closed by far GND walls. Optional solder-mask
coating (JETSON-PCIE-1 addition): a conformal layer of coating_thickness_mm and coating_dk over the substrate
surface and around the strips (top and sides), air above it.
Pure numpy / scipy. All lengths in mm.
"""
import math
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sparse
import scipy.sparse.linalg as sparse_linalg

SPEED_OF_LIGHT_M_PER_S = 299_792_458.0
VACUUM_PERMITTIVITY_F_PER_M = 8.8541878128e-12
PS_PER_S = 1e12
MM_PER_M = 1e3

STRUCTURE_STRIPLINE = "stripline"
STRUCTURE_MICROSTRIP = "microstrip"

# Mesh: steps start at FINE_STEP_FRACTION * smallest feature at conductor edges and grow by GROWTH_RATIO per cell.
FINE_STEP_FRACTION = 0.01               # 0.15 um at a 15 um feature; edge-corner singularities need it
PLANE_STEP_FRACTION = 0.075             # coarser start at GND planes / symmetry plane, where the field is smooth
GROWTH_RATIO = 1.12                     # geometric grading ratio between neighbouring cells
MAX_STEP_FRACTION_NEAR = 0.125          # cap on any step inside the strip / dielectric region, times smallest feature
# Stripline side wall: the field decays as exp(-pi * x / H); 5 plane spacings leave ~1e-7 of it.
STRIPLINE_SIDE_WALL_PLANE_SPACINGS = 5.0
# Microstrip open boundary: far GND walls at this many times the structure size (dipole field, error ~ size^2/dist^2).
MICROSTRIP_OPEN_BOUNDARY_FACTOR = 60.0
MIN_FEATURE_MM = 1e-9                   # thicknesses / spacings below this are treated as zero
DUPLICATE_COORDINATE_TOLERANCE_MM = 1e-12
# The Laplacian is symmetric: a minimum-degree ordering on A + A^T gives the sparsest LU factors.
LU_COLUMN_ORDERING = "MMD_AT_PLUS_A"


@dataclass(frozen=True)
class CrossSection:
    """Half cross-section (x >= 0) of the pair: one strip at x in [strip_left, strip_right], y in [strip_bottom, strip_top]."""
    strip_left_mm: float
    strip_right_mm: float
    strip_bottom_mm: float
    strip_top_mm: float
    side_wall_mm: float
    top_wall_mm: float
    dielectric_top_mm: float            # cells below this height carry dk; above it (microstrip only) air
    smallest_feature_mm: float
    coating_thickness_mm: float = 0.0   # microstrip solder mask, conformal (0 = none)
    coating_dk: float = 1.0


def differential_impedance(width_mm, spacing_mm, thickness_mm, dielectric_below_mm, dielectric_above_mm, dk,
                           structure=STRUCTURE_STRIPLINE, grid_refinement=1.0, coating_thickness_mm=0.0,
                           coating_dk=1.0):
    """Odd / even / differential impedance and effective permittivities of an edge-coupled pair.

    spacing_mm is the edge-to-edge gap. For a stripline, dielectric_below_mm / dielectric_above_mm are the dielectric
    thicknesses from the strip's bottom face to the lower GND plane and from its top face to the upper plane. For a
    microstrip, dielectric_below_mm is the substrate height and dielectric_above_mm is ignored (no solder mask).
    grid_refinement > 1 makes the mesh finer (2 roughly doubles the nodes per axis); used for convergence checks.
    """
    cross_section = build_cross_section(width_mm, spacing_mm / 2.0, thickness_mm, dielectric_below_mm,
                                        dielectric_above_mm, structure, coating_thickness_mm, coating_dk)
    odd = solve_mode(cross_section, dk, structure, is_odd_mode=True, grid_refinement=grid_refinement)
    even = solve_mode(cross_section, dk, structure, is_odd_mode=False, grid_refinement=grid_refinement)
    return {"z_diff_ohm": 2.0 * odd["z_ohm"], "z_odd_ohm": odd["z_ohm"], "z_even_ohm": even["z_ohm"],
            "eps_eff_odd": odd["eps_eff"], "eps_eff_even": even["eps_eff"]}


def single_ended_impedance(width_mm, thickness_mm, dielectric_below_mm, dielectric_above_mm, dk,
                           structure=STRUCTURE_STRIPLINE, grid_refinement=1.0, coating_thickness_mm=0.0,
                           coating_dk=1.0):
    """Impedance and effective permittivity of one isolated strip (same geometry conventions as the pair)."""
    # A single strip is its own mirror image about its centre line: the even mode of a half-width strip at x = 0.
    cross_section = build_cross_section(width_mm / 2.0, 0.0, thickness_mm, dielectric_below_mm,
                                        dielectric_above_mm, structure, coating_thickness_mm, coating_dk)
    mode = solve_mode(cross_section, dk, structure, is_odd_mode=False, grid_refinement=grid_refinement)
    # The half-domain capacitance is half the strip's, so the impedance of the whole strip is half the mode's.
    return {"z0_ohm": mode["z_ohm"] / 2.0, "eps_eff": mode["eps_eff"]}


def odd_mode_delay_ps_per_mm(eps_eff_odd):
    """Propagation delay of the odd (differential) mode."""
    return math.sqrt(eps_eff_odd) / SPEED_OF_LIGHT_M_PER_S * PS_PER_S / MM_PER_M


# --- geometry ---------------------------------------------------------------------------------------------------------

def build_cross_section(strip_width_mm, strip_left_mm, thickness_mm, dielectric_below_mm, dielectric_above_mm,
                        structure, coating_thickness_mm=0.0, coating_dk=1.0):
    """Place the strip, the walls and the dielectric boundary of the half cross-section."""
    validate_inputs(strip_width_mm, strip_left_mm, thickness_mm, dielectric_below_mm, dielectric_above_mm, structure)
    strip_right_mm = strip_left_mm + strip_width_mm
    strip_top_mm = dielectric_below_mm + thickness_mm
    features_mm = [strip_width_mm, thickness_mm, dielectric_below_mm, 2.0 * strip_left_mm]
    if structure == STRUCTURE_STRIPLINE:
        features_mm.append(dielectric_above_mm)
        top_wall_mm = strip_top_mm + dielectric_above_mm
        side_wall_mm = strip_right_mm + STRIPLINE_SIDE_WALL_PLANE_SPACINGS * top_wall_mm
        dielectric_top_mm = top_wall_mm
    else:
        structure_size_mm = strip_top_mm + strip_right_mm
        top_wall_mm = strip_top_mm + MICROSTRIP_OPEN_BOUNDARY_FACTOR * structure_size_mm
        side_wall_mm = strip_right_mm + MICROSTRIP_OPEN_BOUNDARY_FACTOR * structure_size_mm
        dielectric_top_mm = dielectric_below_mm
    smallest_feature_mm = min(size for size in features_mm if size > MIN_FEATURE_MM)
    coating_mm = coating_thickness_mm if structure == STRUCTURE_MICROSTRIP else 0.0
    if coating_mm > MIN_FEATURE_MM:
        smallest_feature_mm = min(smallest_feature_mm, coating_mm)
    return CrossSection(strip_left_mm, strip_right_mm, dielectric_below_mm, strip_top_mm, side_wall_mm,
                        top_wall_mm, dielectric_top_mm, smallest_feature_mm, coating_mm, coating_dk)


def validate_inputs(strip_width_mm, strip_left_mm, thickness_mm, dielectric_below_mm, dielectric_above_mm,
                    structure):
    """Reject geometry the solver cannot mesh."""
    if structure not in (STRUCTURE_STRIPLINE, STRUCTURE_MICROSTRIP):
        raise ValueError(f"structure must be {STRUCTURE_STRIPLINE!r} or {STRUCTURE_MICROSTRIP!r}, got {structure!r}")
    if strip_width_mm <= MIN_FEATURE_MM or dielectric_below_mm <= MIN_FEATURE_MM:
        raise ValueError("width and dielectric_below must be positive")
    if strip_left_mm < 0 or thickness_mm < 0:
        raise ValueError("spacing and thickness must not be negative")
    if structure == STRUCTURE_STRIPLINE and dielectric_above_mm <= MIN_FEATURE_MM:
        raise ValueError("a stripline needs a positive dielectric_above")


# --- mesh -------------------------------------------------------------------------------------------------------------

def build_axes(cross_section, structure, grid_refinement):
    """Node coordinates along x and y, graded towards the strip edges and with grid lines on every interface."""
    fine_step_mm = FINE_STEP_FRACTION * cross_section.smallest_feature_mm / grid_refinement
    plane_step_mm = PLANE_STEP_FRACTION * cross_section.smallest_feature_mm / grid_refinement
    growth_ratio = GROWTH_RATIO ** (1.0 / grid_refinement)
    near_cap_mm = MAX_STEP_FRACTION_NEAR * cross_section.smallest_feature_mm / grid_refinement
    symmetry_step_mm = fine_step_mm if cross_section.strip_left_mm <= MIN_FEATURE_MM else plane_step_mm
    x_breakpoints = [(0.0, symmetry_step_mm), (cross_section.strip_left_mm, fine_step_mm),
                     (cross_section.strip_right_mm, fine_step_mm), (cross_section.side_wall_mm, math.inf)]
    y_breakpoints = [(0.0, plane_step_mm), (cross_section.strip_bottom_mm, fine_step_mm),
                     (cross_section.strip_top_mm, fine_step_mm), (cross_section.top_wall_mm, math.inf)]
    if structure == STRUCTURE_STRIPLINE:
        y_breakpoints[-1] = (cross_section.top_wall_mm, plane_step_mm)
    coating_mm = cross_section.coating_thickness_mm
    if coating_mm > MIN_FEATURE_MM:
        y_breakpoints += [(cross_section.dielectric_top_mm + coating_mm, fine_step_mm),
                          (cross_section.strip_top_mm + coating_mm, fine_step_mm)]
        x_breakpoints.append((cross_section.strip_right_mm + coating_mm, fine_step_mm))
        if cross_section.strip_left_mm - coating_mm > MIN_FEATURE_MM:
            x_breakpoints.append((cross_section.strip_left_mm - coating_mm, fine_step_mm))
    x_nodes_mm = build_graded_axis(x_breakpoints, growth_ratio, near_cap_mm, cross_section.strip_right_mm)
    y_nodes_mm = build_graded_axis(y_breakpoints, growth_ratio, near_cap_mm, cross_section.strip_top_mm)
    return x_nodes_mm, y_nodes_mm


def build_graded_axis(breakpoints, growth_ratio, near_cap_mm, near_region_end_mm):
    """Nodes through every breakpoint (coordinate, start step); steps grow geometrically away from each breakpoint.

    Steps are capped at near_cap_mm inside [0, near_region_end_mm] and grow without cap beyond it (far field).
    """
    breakpoints = merge_duplicate_breakpoints(breakpoints)
    nodes_mm = [breakpoints[0][0]]
    for (start_mm, start_step_mm), (end_mm, end_step_mm) in zip(breakpoints[:-1], breakpoints[1:]):
        step_cap_mm = near_cap_mm if end_mm <= near_region_end_mm + DUPLICATE_COORDINATE_TOLERANCE_MM else math.inf
        steps_mm = graded_steps(end_mm - start_mm, start_step_mm, end_step_mm, growth_ratio, step_cap_mm)
        nodes_mm.extend(start_mm + np.cumsum(steps_mm))
        nodes_mm[-1] = end_mm
    return np.array(nodes_mm)


def merge_duplicate_breakpoints(breakpoints):
    """Drop coincident breakpoints (zero spacing or zero thickness), keeping the finest start step."""
    merged = []
    for coordinate_mm, step_mm in sorted(breakpoints):
        if merged and coordinate_mm - merged[-1][0] <= DUPLICATE_COORDINATE_TOLERANCE_MM:
            merged[-1] = (merged[-1][0], min(merged[-1][1], step_mm))
            continue
        merged.append((coordinate_mm, step_mm))
    return merged


def graded_steps(interval_mm, left_step_mm, right_step_mm, growth_ratio, step_cap_mm):
    """Cell sizes filling an interval, starting at each end's step and growing towards the middle, scaled to fit."""
    left_steps_mm, right_steps_mm = [], []
    next_left_mm, next_right_mm = min(left_step_mm, interval_mm), min(right_step_mm, interval_mm)
    total_mm = 0.0
    while total_mm < interval_mm:
        if next_left_mm <= next_right_mm:
            left_steps_mm.append(next_left_mm)
            total_mm += next_left_mm
            next_left_mm = min(next_left_mm * growth_ratio, step_cap_mm)
        else:
            right_steps_mm.append(next_right_mm)
            total_mm += next_right_mm
            next_right_mm = min(next_right_mm * growth_ratio, step_cap_mm)
    steps_mm = np.array(left_steps_mm + right_steps_mm[::-1])
    return steps_mm * (interval_mm / steps_mm.sum())


# --- field solve ------------------------------------------------------------------------------------------------------

def solve_mode(cross_section, dk, structure, is_odd_mode, grid_refinement):
    """Impedance and effective permittivity of one mode (odd or even) from a dielectric and an air solve."""
    x_nodes_mm, y_nodes_mm = build_axes(cross_section, structure, grid_refinement)
    capacitance_f_per_m = mode_capacitance(cross_section, x_nodes_mm, y_nodes_mm, dk, is_odd_mode)
    capacitance_air_f_per_m = mode_capacitance(cross_section, x_nodes_mm, y_nodes_mm, 1.0, is_odd_mode)
    impedance_ohm = 1.0 / (SPEED_OF_LIGHT_M_PER_S * math.sqrt(capacitance_f_per_m * capacitance_air_f_per_m))
    return {"z_ohm": float(impedance_ohm), "eps_eff": float(capacitance_f_per_m / capacitance_air_f_per_m)}


def mode_capacitance(cross_section, x_nodes_mm, y_nodes_mm, dk, is_odd_mode):
    """Capacitance per metre of the half-domain strip at 1 V to everything else, for one dielectric fill."""
    cell_permittivity = build_cell_permittivity(cross_section, x_nodes_mm, y_nodes_mm, dk,
                                                cross_section.coating_dk if dk != 1.0 else 1.0)
    x_conductance, y_conductance = build_edge_conductances(x_nodes_mm, y_nodes_mm, cell_permittivity)
    is_fixed, fixed_potential_v = build_boundary_conditions(cross_section, x_nodes_mm, y_nodes_mm, is_odd_mode)
    potential_v = solve_potential(x_conductance, y_conductance, is_fixed, fixed_potential_v)
    stored_energy = (np.sum(x_conductance * np.diff(potential_v, axis=0) ** 2)
                     + np.sum(y_conductance * np.diff(potential_v, axis=1) ** 2))
    return VACUUM_PERMITTIVITY_F_PER_M * stored_energy


def build_cell_permittivity(cross_section, x_nodes_mm, y_nodes_mm, dk, coating_dk=1.0):
    """Relative permittivity of every cell between nodes: dk below the dielectric top, the coating (microstrip
    solder mask) over the substrate and around the strip, air above."""
    cell_centres_y_mm = (y_nodes_mm[:-1] + y_nodes_mm[1:]) / 2.0
    is_dielectric_row = cell_centres_y_mm < cross_section.dielectric_top_mm
    row_permittivity = np.where(is_dielectric_row, dk, 1.0)
    permittivity = np.broadcast_to(row_permittivity, (len(x_nodes_mm) - 1, len(y_nodes_mm) - 1))
    coating_mm = cross_section.coating_thickness_mm
    if coating_mm <= MIN_FEATURE_MM:
        return permittivity
    cell_centres_x_mm = (x_nodes_mm[:-1] + x_nodes_mm[1:]) / 2.0
    over_substrate = ((cell_centres_y_mm >= cross_section.dielectric_top_mm)
                      & (cell_centres_y_mm < cross_section.dielectric_top_mm + coating_mm))[None, :]
    around_strip_x = ((cell_centres_x_mm >= cross_section.strip_left_mm - coating_mm)
                      & (cell_centres_x_mm <= cross_section.strip_right_mm + coating_mm))[:, None]
    around_strip_y = ((cell_centres_y_mm >= cross_section.strip_bottom_mm)
                      & (cell_centres_y_mm < cross_section.strip_top_mm + coating_mm))[None, :]
    is_coating = (over_substrate | (around_strip_x & around_strip_y)) & ~is_dielectric_row[None, :]
    return np.where(is_coating, coating_dk, permittivity)


def build_edge_conductances(x_nodes_mm, y_nodes_mm, cell_permittivity):
    """Finite-volume conductance of every grid edge: permittivity-weighted dual-face length over edge length.

    Returns (x_edges, y_edges) with shapes (nx - 1, ny) and (nx, ny - 1). Cells outside the domain contribute nothing,
    which makes the symmetry plane a zero-flux boundary unless its nodes are fixed.
    """
    x_steps_mm, y_steps_mm = np.diff(x_nodes_mm), np.diff(y_nodes_mm)
    # x-directed edge (i, j)-(i+1, j): its dual face takes half of cell row j-1 and half of cell row j.
    weighted_heights = cell_permittivity * (y_steps_mm / 2.0)[None, :]
    face_x = np.zeros((len(x_nodes_mm) - 1, len(y_nodes_mm)))
    face_x[:, :-1] += weighted_heights
    face_x[:, 1:] += weighted_heights
    weighted_widths = cell_permittivity * (x_steps_mm / 2.0)[:, None]
    face_y = np.zeros((len(x_nodes_mm), len(y_nodes_mm) - 1))
    face_y[:-1, :] += weighted_widths
    face_y[1:, :] += weighted_widths
    return face_x / x_steps_mm[:, None], face_y / y_steps_mm[None, :]


def build_boundary_conditions(cross_section, x_nodes_mm, y_nodes_mm, is_odd_mode):
    """Fixed-node mask and potentials: strip at 1 V; outer walls (and the symmetry plane in odd mode) at 0 V."""
    is_fixed = np.zeros((len(x_nodes_mm), len(y_nodes_mm)), dtype=bool)
    is_fixed[-1, :] = True
    is_fixed[:, 0] = True
    is_fixed[:, -1] = True
    if is_odd_mode:
        is_fixed[0, :] = True
    is_strip = strip_node_mask(cross_section, x_nodes_mm, y_nodes_mm)
    is_fixed |= is_strip
    return is_fixed, np.where(is_strip, 1.0, 0.0)


def strip_node_mask(cross_section, x_nodes_mm, y_nodes_mm):
    """Nodes on or inside the strip's rectangle."""
    tolerance_mm = DUPLICATE_COORDINATE_TOLERANCE_MM
    is_strip_column = ((x_nodes_mm >= cross_section.strip_left_mm - tolerance_mm)
                       & (x_nodes_mm <= cross_section.strip_right_mm + tolerance_mm))
    is_strip_row = ((y_nodes_mm >= cross_section.strip_bottom_mm - tolerance_mm)
                    & (y_nodes_mm <= cross_section.strip_top_mm + tolerance_mm))
    return is_strip_column[:, None] & is_strip_row[None, :]


def solve_potential(x_conductance, y_conductance, is_fixed, fixed_potential_v):
    """Solve the discrete Laplace equation for the free nodes; return the full potential grid."""
    node_count_x, node_count_y = is_fixed.shape
    node_index = np.arange(node_count_x * node_count_y).reshape(node_count_x, node_count_y)
    laplacian = assemble_laplacian(x_conductance, y_conductance, node_index)
    free_nodes = np.flatnonzero(~is_fixed.ravel())
    fixed_nodes = np.flatnonzero(is_fixed.ravel())
    fixed_values_v = fixed_potential_v.ravel()[fixed_nodes]
    free_block = laplacian[free_nodes][:, free_nodes].tocsc()
    right_hand_side = -(laplacian[free_nodes][:, fixed_nodes] @ fixed_values_v)
    potential_v = fixed_potential_v.ravel().copy()
    potential_v[free_nodes] = sparse_linalg.splu(free_block, permc_spec=LU_COLUMN_ORDERING).solve(right_hand_side)
    return potential_v.reshape(node_count_x, node_count_y)


def assemble_laplacian(x_conductance, y_conductance, node_index):
    """Symmetric graph Laplacian of the conductance network on all nodes."""
    edge_starts = np.concatenate([node_index[:-1, :].ravel(), node_index[:, :-1].ravel()])
    edge_ends = np.concatenate([node_index[1:, :].ravel(), node_index[:, 1:].ravel()])
    edge_weights = np.concatenate([x_conductance.ravel(), y_conductance.ravel()])
    node_count = node_index.size
    rows = np.concatenate([edge_starts, edge_ends, edge_starts, edge_ends])
    columns = np.concatenate([edge_ends, edge_starts, edge_starts, edge_ends])
    values = np.concatenate([-edge_weights, -edge_weights, edge_weights, edge_weights])
    return sparse.csr_matrix((values, (rows, columns)), shape=(node_count, node_count))
