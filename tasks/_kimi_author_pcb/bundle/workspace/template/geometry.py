"""Shared geometry of the pkg_substrate_route task: stackup, layer roles, design rules and fixed object positions.

All lengths in mm; KiCad convention (x right, y down). The board is a 6 x 4 mm crop of an FCBGA substrate:
die bumps on L1 (top, die side) at the left, BGA ball pads on L10 (bottom) at the right, one locked pair of core
PTHs under the target balls. The solver routes one differential pair (TX0_P / TX0_N) from its bumps to its balls.
"""

# --- stackup: 4-2-4 ABF build-up, top to bottom ---------------------------------------------------------------------
COPPER_THICKNESS = 0.015
BUILDUP_DIELECTRIC_THICKNESS = 0.030      # ABF GL102 (blacked out in the prompt: name only)
BUILDUP_DK, BUILDUP_DF = 3.3, 0.0044      # Ajinomoto GL102 at 5.8 GHz
CORE_THICKNESS = 0.800
CORE_DK, CORE_DF = 4.4, 0.010             # stated in the prompt (generic BT/glass core)

# KiCad layer name -> (task name, role)
LAYERS = [
    ("F.Cu", "L1", "bump pads (die side)"),
    ("In1.Cu", "L2", "GND plane"),
    ("In2.Cu", "L3", "signal (stripline between L2 and L4)"),
    ("In3.Cu", "L4", "GND plane"),
    ("In4.Cu", "L5", "GND plane (core top)"),
    ("In5.Cu", "L6", "GND plane (core bottom)"),
    ("In6.Cu", "L7", "GND plane"),
    ("In7.Cu", "L8", "signal / GND fill"),
    ("In8.Cu", "L9", "GND plane"),
    ("B.Cu", "L10", "BGA ball pads"),
]
SIGNAL_ROUTING_LAYER = "In2.Cu"           # long routing only here (stated)
CORE_TOP_LAYER, CORE_BOTTOM_LAYER = "In4.Cu", "In5.Cu"

# --- design rules (stated in the prompt and in the .kicad_dru) -------------------------------------------------------
MIN_TRACK_WIDTH = 0.015
MIN_CLEARANCE = 0.015
MICROVIA_DRILL = 0.060
MICROVIA_PAD = 0.100
MICROVIA_MIN_STAGGER = 0.110              # staggered microvias only: centre offset between hops on adjacent spans
PTH_DRILL = 0.150
PTH_PAD = 0.300
MIN_HOLE_TO_HOLE = 0.050
BOARD_EDGE_CLEARANCE = 0.100

# --- placement ------------------------------------------------------------------------------------------------------
BOARD_SIZE = (6.0, 4.0)
BUMP_PITCH = 0.150
BUMP_PAD = 0.090                          # round, L1
BUMP_FIELD_ORIGIN = (0.60, 0.80)          # first bump centre
BUMP_FIELD_SHAPE = (6, 20)                # columns (x) x rows (y)
BALL_PITCH = 0.800
BALL_PAD = 0.500                          # round, L10
BALL_FIELD_ORIGIN = (3.20, 0.40)
BALL_FIELD_SHAPE = (4, 5)

# target pair: bumps (column, row) in the bump field and balls (column, row) in the ball field
TARGET_NETS = ("TX0_P", "TX0_N")
TARGET_BUMPS = ((5, 11), (5, 12))         # outer bump column, adjacent rows
TARGET_BALLS = ((1, 2), (2, 2))           # adjacent balls in one row
# locked core PTHs for the target pair (L5-L6), between and above the target balls, with GND PTHs beside them
TARGET_PTH_OFFSET = (0.0, -0.45)          # PTH centre relative to its ball centre

# degassing holes in the GND planes L2 and L4 (round voids), staggered grid
DEGAS_DIAMETER = 0.100
DEGAS_PITCH = 0.400
DEGAS_LAYERS = ("In1.Cu", "In3.Cu")

# --- grading targets (hidden or blacked out; the prompt gives only the protocol / data rate / material name) --------
# v2: 85-105 covers both the 802.3ck package-model targets (87.5/92.5) and a design aimed at the stated 100-ohm
# termination with solver noise (v1's top edge at exactly 100 failed a 100.15-ohm design)
DIFF_IMPEDANCE_BAND_OHM = (85.0, 105.0)
UNCOUPLED_ARM_Z0_OHM = 50.0               # half of the 100-ohm differential termination
UNCOUPLED_ARM_MAX_REFLECTION = 0.10       # |(Z0 - 50) / (Z0 + 50)| above this is a gross single-ended mismatch
MAX_MISMATCH_LENGTH_PER_WINDOW = 0.25     # mm of out-of-band copper in any 0.5 mm of route, per impedance regime
MAX_UNSUPPORTED_LENGTH_PER_WINDOW = 0.030 # mm of trace metal without plane under it in any 0.5 mm, per leg and
                                          # plane: one dielectric height of fringe grazing
# v2 artwork: the substrate maker's pattern is not a perfect lattice; these extra locked holes sit in the clean
# channel the v1 routes used, leaving 130 um openings a coupled pair can thread with offset width/gap
EXTRA_DEGAS_HOLES = ((2.40, 2.40), (2.40, 2.63), (3.20, 2.17), (3.20, 2.40))
# v3 (Astra's PROPOSAL_v3.md): a transverse vent field replaces the round-hole columns at x = 2.60 and 3.00. Obround
# pour voids alternate between L2 and L4; between neighbouring slots both planes keep a 38 um common land ("web"),
# wide enough for one trace, not a pair, so the pair must split across two webs and reconverge.
VENT_FIELD_X = (2.55, 3.05)
VENT_FIELD_Y_LIMITS = (0.06, 3.94)
VENT_WEB_FIRST_Y, VENT_WEB_PITCH, VENT_WEB_COUNT = 0.24, 0.16, 23
VENT_WEB_HALF_WIDTH = 0.019
VENT_WEBS_REPLACED_BY_CLOCK_PASSAGE = (18, 19)
VENT_CLOCK_PASSAGE_Y = (3.1475, 3.2525)  # one wide opening registered to the locked REFCLK0 pair
TX_ESCAPE_STAGGER = 0.125                # microvia stagger of the new TX escapes (the locked clock keeps 0.110)
L3_TO_L5_FACE = 0.075                    # mm from L3 to the next solid plane below when both L2 and L4 are slotted
DATA_RATE_GBAUD = 53.125                  # PAM4, 802.3ck-class host
MAX_SKEW_PS = 2.0                         # ~0.1 UI at 53.125 GBd (18.8 ps): a generous package allocation
ABF_DELAY_PS_PER_MM = 6.1
MAX_UNCOUPLED_LENGTH_PER_END = 0.30
RETURN_VIA_RADIUS = 0.30                  # v2: informational only (openEMS showed no measurable effect here)
# hops that need a GND return via: the ones next to the routing layer and through the core-side build-up. The ball
# end (L8-L9, L9-L10) is exempt: there the return path is the ball cutout and the surrounding GND balls.
RETURN_VIA_HOPS = (("In1.Cu", "In2.Cu"), ("In2.Cu", "In3.Cu"), ("In3.Cu", "In4.Cu"), ("In5.Cu", "In6.Cu"),
                   ("In6.Cu", "In7.Cu"))
REFERENCE_VOID_MARGIN_FACTOR = 1.0        # keep >= 1 trace width from any void edge on L2/L4
BALL_CUTOUT_MIN_COVERAGE = 0.6            # cutout on L9 must cover >= 60 % of the ball pad area (3D: 64 % already relieves)
