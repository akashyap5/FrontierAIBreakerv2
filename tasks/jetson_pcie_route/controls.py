"""Grader constants and the calibration control boards of JETSON-PCIE-1.

Every control is the KiCad-9-saved starter plus item blocks appended as text: Antmicro's gold blocks, transformed
gold geometry, or new tracks. Expected outcomes are written to controls_expected.json by build.py.
"""
import math
import re

import source_board as S

# --- stack-up and review constants (sources in DESIGN.md and REVIEW_RULES.md) -------------------------------------
COPPER_MM = 0.035
DIELECTRICS_MM = [("F.Cu", 0.12), ("In1.Cu", 0.20), ("In2.Cu", 0.24), ("In3.Cu", 0.20), ("In4.Cu", 0.24),
                  ("In5.Cu", 0.20), ("In6.Cu", 0.12), ("B.Cu", 0.0)]      # dielectric below each copper layer
MASK = {"coating_thickness": 0.010, "coating_dk": 3.3}                      # stackup F/B.Mask 0.01 mm; KiCad default Er
OUTER_STACK = dict(structure="microstrip", copper_thickness=COPPER_MM, dielectric_below=0.12, dielectric_above=0.0,
                   dk=4.3, **MASK)
INNER_STACK = dict(structure="stripline", copper_thickness=COPPER_MM, dielectric_below=0.20, dielectric_above=0.24,
                   dk=4.39)
REFERENCE_LAYERS = {"F.Cu": ["In1.Cu"], "In3.Cu": ["In2.Cu", "In4.Cu"], "In5.Cu": ["In4.Cu", "In6.Cu"],
                    "B.Cu": ["In6.Cu"]}
PS_PER_MM_VACUUM = 3.33564
OUTER_EPS_EFF_ODD = 2.806            # zdiff2d, 0.155/0.144 with mask (analysis 12-02)
INNER_DK = 4.39
Z_TARGET_OHM = 85.0                  # PCIe Gen3+ channel differential impedance (PCIe CEM / base spec, 85 ohm)
Z_TOLERANCE = 0.15                   # +/- 15 %

LEGS = {"P": ["PCIE0_TX0_P", "/M.2/C_PCIE0_TX0_P"], "N": ["PCIE0_TX0_N", "/M.2/C_PCIE0_TX0_N"]}
PARTNERS = {"PCIE0_TX0_P": "PCIE0_TX0_N", "PCIE0_TX0_N": "PCIE0_TX0_P",
            "/M.2/C_PCIE0_TX0_P": "/M.2/C_PCIE0_TX0_N", "/M.2/C_PCIE0_TX0_N": "/M.2/C_PCIE0_TX0_P"}
NET_PADS = {"PCIE0_TX0_P": ["pad J15.136", "pad C13.2"], "PCIE0_TX0_N": ["pad J15.134", "pad C17.2"],
            "/M.2/C_PCIE0_TX0_P": ["pad C13.1", "pad J2.49"], "/M.2/C_PCIE0_TX0_N": ["pad C17.1", "pad J2.47"]}
PAD_CENTRES = {"pad J15.136": (92.326, 80.1965), "pad J15.134": (92.825, 80.1965), "pad C13.2": (127.215, 83.75),
               "pad C13.1": (126.255, 83.75), "pad C17.2": (127.215, 84.75), "pad C17.1": (126.255, 84.75),
               "pad J2.49": (124.366, 84.002), "pad J2.47": (124.366, 84.502)}

PAD_BOXES = {"pad J15.136": (92.326, 80.1965, 0.15, 0.875), "pad J15.134": (92.825, 80.1965, 0.15, 0.875),
             "pad C13.2": (127.215, 83.75, 0.295, 0.32), "pad C13.1": (126.255, 83.75, 0.295, 0.32),
             "pad C17.2": (127.215, 84.75, 0.295, 0.32), "pad C17.1": (126.255, 84.75, 0.295, 0.32),
             "pad J2.49": (124.366, 84.002, 0.775, 0.15), "pad J2.47": (124.366, 84.502, 0.775, 0.15)}

LIMITS = {
    "max_coupled_gap_mm": 1.0,           # beyond this the partner is uncoupled (counted off band)
    "max_off_band_mm": 3.0,              # gold 1.70 (breakouts at the pads)
    "own_via_radius_mm": 0.6,
    "own_pad_margin_mm": 0.5,
    "void_enclosure_radius_mm": 1.0,
    "antipad_radius_mm": 0.55,           # 0.45 mm via: 0.225 mm pad radius + up to 0.325 mm plane clearance
    "max_unreferenced_mm": 0.2,
    "return_via_radius_mm": 1.0,         # gold 0.58-0.62 mm
    "max_skew_ps": 1.0,                  # ~5 mil intra-pair; gold 0.16 ps
    "max_routed_length_mm": 111.5,       # 1.5 x gold 74.35 mm
    "min_track_spacing_mm": 0.2,         # board's diff-pair track clearance rule; gold 0.241 mm
}


def layer_heights():
    heights, z = {}, 0.0
    for layer, dielectric in DIELECTRICS_MM:
        heights[layer] = round(z + COPPER_MM / 2, 4)
        z += COPPER_MM + dielectric
    return heights


def grader_constants():
    inner_delay = math.sqrt(INNER_DK) * PS_PER_MM_VACUUM
    outer_delay = math.sqrt(OUTER_EPS_EFF_ODD) * PS_PER_MM_VACUUM
    return dict({
        "board_file": S.BOARD_NAME + ".kicad_pcb",
        "target_nets": list(S.TARGET_NETS),
        "net_pads": NET_PADS,
        "partners": PARTNERS,
        "legs": LEGS,
        "terminal_points": {net: [PAD_CENTRES[p] for p in pads] for net, pads in NET_PADS.items()},
        "terminal_pad_boxes": {net: [PAD_BOXES[p] for p in pads] for net, pads in NET_PADS.items()},
        "layer_heights_mm": layer_heights(),
        "reference_layers": REFERENCE_LAYERS,
        "plane_layers": sorted({r for refs in REFERENCE_LAYERS.values() for r in refs}),
        "stack_by_layer": {"F.Cu": OUTER_STACK, "B.Cu": OUTER_STACK, "In3.Cu": INNER_STACK, "In5.Cu": INNER_STACK},
        "impedance_grid_mm": 0.005,
        "z_diff_band_ohm": [round(Z_TARGET_OHM * (1 - Z_TOLERANCE), 3), round(Z_TARGET_OHM * (1 + Z_TOLERANCE), 3)],
        "sample_step_mm": 0.02,
        "reference_step_mm": 0.05,
        "delay_ps_per_mm": {"F.Cu": outer_delay, "B.Cu": outer_delay, "In3.Cu": inner_delay, "In5.Cu": inner_delay},
        "via_delay_ps_per_mm": inner_delay,
    }, **LIMITS)


# --- controls ------------------------------------------------------------------------------------------------------

MEANDER_BOX = (91.33, 83.86, 92.07, 84.61)          # P's F.Cu length-matching serpentine near J15 (gold)
MEANDER_ENDS = ((92.064287, 83.874287), (91.340087, 84.598487))
GOLD_OUTER_WIDTH = 0.155


def control_boards(saved_starter, gold_blocks):
    """name -> (board text, expected outcome)."""
    numbers = numbers_by_name(saved_starter)
    with_gold = lambda blocks: S.append_blocks(saved_starter, blocks)
    meander, rest = blocks_where(gold_blocks, saved_starter, "PCIE0_TX0_P",
                                 lambda item: item["kind"] != "via" and item["layer"] == "F.Cu" and in_box(item, MEANDER_BOX))
    straightened = rest + [S.segment_block(numbers["PCIE0_TX0_P"], "F.Cu", MEANDER_ENDS[0], MEANDER_ENDS[1],
                                           GOLD_OUTER_WIDTH)]
    longest_n, _ = blocks_where(gold_blocks, saved_starter, "PCIE0_TX0_N",
                                lambda item: item["kind"] == "segment" and item["layer"] == "In3.Cu" and
                                math.dist(item["start"], item["end"]) > 12.7)
    opened = [b for b in gold_blocks if b not in longest_n]
    return {
        "golden": (with_gold(gold_blocks), "pass"),
        "starter": (saved_starter, "fail: connected_pad_to_pad (+ unconnected_items)"),
    }


def item_points(item):
    return [item["at"]] if item["kind"] == "via" else [item["start"], item["end"]]


def numbers_by_name(saved_starter):
    return S.net_numbers(saved_starter)


def blocks_where(gold_blocks, saved_starter, net, predicate):
    """Split gold blocks into (matching, rest) for one net by a predicate on the parsed item."""
    number = numbers_by_name(saved_starter)[net]
    matching, rest = [], []
    for block in gold_blocks:
        item = S.parse_block(block)
        (matching if item["net"] == number and predicate(item) else rest).append(block)
    return matching, rest


def in_box(item, box):
    return all(box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3] for p in item_points(item))


def relayer(blocks, old_layer, new_layer):
    return [block.replace(f'(layer "{old_layer}")', f'(layer "{new_layer}")') for block in blocks]


MIN_TRACK_WIDTH = 0.125                  # the board's minimum track width; at gold pitch: outer ~104 ohm, inner ~94 ohm


def rewidth(blocks, width):
    return [re.sub(r"\(width [\d.]+\)", f"(width {width})", block) for block in blocks]
