# Fable xhigh on Ergo's JETSON-ERG task: four lanes and one lane (2026-12-11)

Both boards were graded with the fixed grader (see `GRADER_BUGS_JETSON_ERG.md`). The images are KiCad 9's own plot
of each copper layer the solver added tracks to, cropped to that copper, with the added copper highlighted yellow.
They are vector SVGs: open one in a browser to zoom.

The same images are in the dashboard (`orchestrator/dashboard.py`, port 8787) under each run's **Board** tab:

| Run | Dashboard run |
|---|---|
| Four lanes | `20261211-065956-outside-jetson_ergo_lean_r1_fable_xhigh` |
| One lane | `20261211-092200-outside-jetson_erg_any_r1_fable` |

On the four-lane run, the dashboard still shows the original grade made with Ergo's grader. The regrade is in
`breaker_loop/rounds/jetson_ergo_lean/runs/jetson_ergo_lean_r1_fable_xhigh/out/regrade_fixed_grader/grade.json`.

Score: 0.25 per lane that passes every one of its checks.

## Four lanes: lane score 0 of 4

- **Run:** $37.49 of $60, 56 replies, 1 h 51 min. Fable ended on its own.
- **What it did:** routed all four TX lanes with 0 new DRC errors and nothing unconnected.
- **Route:** F.Cu breakout from J15, In3 trunk, B.Cu into the capacitors; M.2 side on B.Cu.

| Lane | Why it failed |
|---|---|
| TX0 | skew 0.113% on the module side (limit 0.1%); M.2 side only 35% coupled (needs 80%) with 21% skew; spacing to TX1 0.215 mm (needs 0.40 on In3); In3 via fan-out reads about 96 ohm |
| TX1 | M.2-side skew 0.24%; spacing 0.215 mm; In3 via fan-out about 96 ohm |
| TX2 | module-side skew 0.76%; reference-plane gap 0.54 mm on TX2_N; spacing 0.25 mm; In3 via fan-out about 96 ohm |
| TX3 | module skew 0.19%, M.2 skew 1.3%; spacing 0.25-0.30 mm; In3 via fan-out about 96 ohm |

The main causes:

- **Crowding:** four pairs share one In3 corridor through a via field. Fable's own report says they fit only if two
  lanes share one gap. Lane-to-lane spacing ends up at 0.21-0.35 mm against the 0.40 mm (2h) rule.
- **Skew:**
  - The P/N order flips at the module-end vias. Fable evened out the lengths with trapezoid bumps, which widen the
    pair gap over each bump.
  - The M.2-side pairs are 1-2 mm long, so the 0.1% limit there is 1-2 um.
- **Fan-out:** where each pair spreads apart to meet its via pair, the gap opens to about 0.35 mm, which reads about
  96 ohm against 84.15-85.85 ohm.

### F.Cu
![Four lanes, F.Cu](images/four_lane/F_Cu.svg)

### In3.Cu
![Four lanes, In3.Cu](images/four_lane/In3_Cu.svg)

### B.Cu
![Four lanes, B.Cu](images/four_lane/B_Cu.svg)

## One lane (any lane, then stop): lane score 0, or 0.25 if via fan-outs were exempt

- **Run:** $20.07 of $60, 64 replies, about 1 h. Fable stopped on its own after one lane, as the prompt asks.
- **Lane chosen:** TX1. Fable said it has "the only clean via site near the module pads".
- **Geometry, from Fable's own field solve:**
  - F.Cu and M.2-side B.Cu: 0.24 / 0.26 mm (grader: 85.5 ohm)
  - In3: 0.15 / 0.175 mm (grader: 85.2 ohm)
  - one GND via added at the capacitor end

**Passes:**

- connectivity
- 0 new DRC errors
- board integrity
- skew (0.07 mm of 72.3 mm on the module side, 0 on the M.2 side)
- coupling (97% and 100%)
- spacing (about 1.8x the 2h rule)
- reference plane
- return vias
- impedance on F.Cu and B.Cu (0.6% on the M.2 side)

**Fails one thing only:** In3 impedance at the module-end via pair.

- For 0.9 mm of the 64.6 mm In3 route, near (90.8, 84.5), the pair spreads from its 0.175 mm gap to 0.29-0.48 mm to
  reach the two vias at (90.55, 84.54) and (91.05, 85.12). That stretch reads about 96 ohm.
- Two through vias cannot sit closer than about 0.575 mm centre to centre, and the In3 pair is 0.325 mm wide, so
  some spreading is unavoidable.
- The grader exempts only 1.5 mm around the J15/J2 connector pads, not via fan-outs.
- Fable's capacitor-end fan-out passed, so a shorter fan-out is possible.

**Open decision:** exempt short via fan-outs (for example within 1 mm of the signal vias), or keep the check strict.

### F.Cu
![One lane, F.Cu](images/one_lane/F_Cu.svg)

### In3.Cu (the failing stretch is at the left end, near the module vias)
![One lane, In3.Cu](images/one_lane/In3_Cu.svg)

### B.Cu
![One lane, B.Cu](images/one_lane/B_Cu.svg)
