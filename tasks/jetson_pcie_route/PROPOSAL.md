# Proposal: JETSON-PCIE-1, route a PCIe link on a real 10-layer board (not built; waiting for the user's go-ahead)

Source (the only design used): antmicro/jetson-orin-baseboard, Apache-2.0, KiCad 8 (`version 20240108`), files in
`third_party/jetson-orin-baseboard-dl/` (git-ignored). Gold output = Antmicro's own routing of the chosen nets.

## What the board has (measured 12-02)

- 8 copper layers (F, In1-In6, B; I first miscounted 10). F.Cu / B.Cu microstrip on 0.12 mm PR2116 (Er 4.3); In3 and In5 are stripline between GND planes
  In2/In4 and In4/In6 (0.2 mm cores, 0.24 mm prepregs, Er 4.39, tan d 0.02). In1 is split: GND plus +3V3, +5V,
  VCC_IN, VDD_SoM islands, and it is the reference for F.Cu.
- No BGA and no package substrate: the SoC is on a plug-in module. The fine-pitch end is the 260-pin SO-DIMM socket
  J15 (TE 2309413); the far ends are M.2 Key M (J2, NVMe x4, bottom side), M.2 Key E (J1), USB-C, HDMI, GbE.
- Impedance classes in `.kicad_dru`: 85 ohm (PCIe, USB SS, CSI) at 0.155/0.144 mm outer, 0.16/0.138 mm inner;
  100 ohm (HDMI, MDI).
- Gold PCIE0_TX0 (J15 -> AC caps -> J2): F.Cu -> In3.Cu -> B.Cu, 2 signal vias, about 61 mm, a GND via 0.58-0.62 mm
  from every signal via. Raw P/N segment lengths differ by 1.17 mm (to check with pad geometry before any skew limit).

## Task shape (adapting the user's text: "board stack-up", not "substrate")

"Route PCIe from the module connector to the NVMe slot. The stack-up and the rest of the design are given; follow
signal-integrity best practice." Blacked out: the routing of the chosen nets, the diff-pair width/gap rules and the
impedance in the net-class names. Placement, every other net and all planes stay as obstacles. The solver works in
a pod with KiCad 9, openEMS, scikit-rf and numpy, and must work out geometry itself (2D field solve for 85 ohm).

Two sizes: (A) one pair, PCIE0_TX0; (B) the whole x4 link, 8 data pairs + REFCLK, 18 nets from J15 to J2.

## Grading: any design an engineer would accept, calibrated so gold passes every check

1. Connected, KiCad DRC clean under the board's own remaining rules (zones refilled).
2. Differential impedance of every routed segment 85 ohm +/- 15 % by our validated 2D solver (PCIe convention).
3. Every segment over an unbroken GND reference (no crossing of In1 power islands or plane voids).
4. A GND via within about 1 mm of every signal via that changes reference layer (gold: 0.58-0.62 mm).
5. Intra-pair skew and total length within budgets derived from gold with stated slack.
6. Spacing to other nets at least the board's 0.2 mm rule (3W where the board itself keeps it).
Each limit cites a standard or the gold design; anything only a judgement call is reported, not graded.

## Risks

- Difficulty: frontier models passed similar stated-rule routing (PKG-SI-1 v2: Fable, Neon); single pair likely easy.
- Contested thresholds (PKG-SI-1 lesson): return-via radius and skew must come from gold or a standard, not taste.
- 36 MB board: refill and DRC time in a 2 GB pod and the 900 s exec cap are unmeasured.
- No internet after noon 12-02: building, Astra review and Fable/Neon runs all wait for it.
