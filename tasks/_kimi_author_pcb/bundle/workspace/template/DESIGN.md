# pkg_substrate_route: bump-to-ball differential routing on an ABF package substrate (design draft, 2026-11-30)

Inspiration (user): "Route a high-speed differential signal from the chip bump pads to BGA pads on an advanced
package substrate. The substrate stackup and initial design has been provided to you, make sure you follow best
practices for signal integrity."

Goal: an evaluation task for Claude Fable 5.2 (and Neon via agy). The solver gets the stackup and a partially
designed substrate in KiCad format and must route one 112G-class differential pair from its die bumps to its BGA
balls. A hidden grader checks it like an expert package-SI reviewer would.

## What the solver gets (workspace/)
- `substrate.kicad_pcb` + `.kicad_pro`: 4-2-4 ABF build-up (10 Cu layers), die bump field on L1 (150 um pitch),
  BGA ball pads on L10 (0.8 mm pitch), GND planes on L2/L4/L5(core top)/L6(core bottom)/L7/L9, core PTH grid, a few
  routed aggressor pairs, the target pair's bumps and balls with no route.
  Planes carry the real-world degassing-hole arrays of ABF substrates.
- Design rules in the project file (line/space, microvia size/land, PTH drill/land, stack depth), stated also in
  the prompt.
- Prompt: the protocol and data rate (IEEE 802.3ck-class host, 53.125 GBd PAM4, 100-ohm die termination), the
  material by name (ABF GL102 build-up, core material by name), the layer stack thicknesses, allowed signal layers,
  which nets may be added (GND vias) and which objects are locked. KiCad DRC is available (`kicad-cli pcb drc`).

## What is STATED (contested or vendor-specific; hiding them would be unfair, per the research)
- Allowed signal layers and the stacked-microvia depth limit.
- Design rules (min line/space, microvia/land, PTH, anti-pad minimums).
- Whether GND vias may be added (yes) and GND balls/planes may be edited (no, except voids under the ball pad).
- That only geometry is graded plus a 2D impedance solve (no full-wave S-parameter mask).

## What is BLACKED OUT (an expert infers it)
- Target differential impedance: only the protocol + die termination are given. Graded band 85-95 ohm (802.3ck COM
  package model uses 87.5/92.5 ohm; any value in 85-100 is defensible, so the band is generous and two-sided).
- Dk/Df: material name only (ABF GL102: Dk ~3.3, Df ~0.0044 @ 5.8 GHz).
- Intra-pair skew budget: only the data rate (UI 18.8 ps). Graded at <= 1.5 ps (~250 um at ~6.1 ps/mm), a small
  fraction of the UI; generous relative to the usual ~1 ps practice.

## What is HIDDEN (graded, never stated; universally agreed and objectively gradable)
1. Solid reference: no degassing hole, void or plane edge within one trace width of the pair on its adjacent
   reference planes (Intel AN 766; Cadence; degassing-hole patents). The default straight corridor crosses a
   degassing-hole row; a clean corridor exists one channel over.
2. Ground return via at every signal layer change: a GND via of the same span within 2 via pitches of each signal
   microvia / PTH (Intel AN 672 for PCB; Cadence HDI return-path note).
3. Plane cutout under the BGA ball pad on the adjacent plane layer(s) (Sarcina US10410984; Intel AN 766 PCB
   analogue): presence and minimum area relative to the pad.
4. P/N symmetry: uncoupled breakout length per end <= a limit; skew compensated within the breakout region, not
   at the far end.
5. No stubs (dangling microvia, pad or branch) and no acute / 90-degree bends.

Not used as hidden rules (contested per research): stacked vs staggered microvias, ground-ball shielding, 3W
spacing numbers, TX/RX layer separation, microstrip vs stripline in 2-2-2.

## Grader (hidden oracle, deterministic, seconds not minutes)
- Stage A, integrity: locked objects unchanged (footprints, bumps, balls, planes except allowed voids, aggressors),
  path length measured on the union of copper so segmentation cannot change it (Astra finding on hs_diff_bga_route).
- Stage B, KiCad 9 DRC under the locked project rules: zero errors, target nets connected.
- Stage C, 2D field solve (finite-difference Laplace, reused from tasks/em_weave/crosscheck_2d.py) of each routed
  segment's cross-section: differential impedance in band; validated against Cohn/Wadell closed forms.
- Stage D, the hidden geometry rules above (reuse tasks/hs_route/hs_geom.py).
- Optional Stage E (only if run time and memory fit the pod): small openEMS solve of the ball-pad transition.

## Calibration before any model run
- golden route PASS; ripped start FAIL; an alternate legal golden route on the other stripline layer PASS.
- One negative per hidden rule, each failing ONLY that rule (route over degassing holes, missing return vias, no
  ball-pad cutout, asymmetric breakout, stub), plus an impedance-off negative (wrong width/gap) and a segmentation
  invariance control (golden route split into 200 pieces must grade identically).
- Astra reviews the bundle and controls before launch.

## Revision after Astra's review (2026-12-01, 01:00)
Implemented (finding -> change):
- Arc / segmentation dependence of coupling -> coupling and impedance are sampled every 5 um along the route
  centre line (distance to the partner's centre line), so storage of the copper cannot change the result.
- Track ends retracted inside lands -> lengths are measured between node positions (land centres); a track end
  joins a land when its copper overlaps it; a via inside a pad joins the pad.
- Short low-impedance sections hidden by a length cutoff -> graded is the longest continuous coupled stretch outside
  85-100 ohm (max 0.25 mm, ~1.5 ps); "coupled" = edge gap <= 0.10 mm (not a multiple of the width).
- Voids hidden inside a locked footprint -> footprint children (graphics, zones) are compared; reference planes are
  checked on the actual refilled copper (GND fill present under the trace and one width beyond each edge on L2/L4,
  away from the route's own transition vias), not only on rule areas.
- Stacked vias, new PTHs, oversized vias, long chained jogs, exact-limit float -> explicit checks: new vias exactly
  60/100 um between adjacent layers, none through the core; any two vias sharing a layer >= 105 um apart; each
  connected off-L3 run <= 0.3 mm (+1 um); GND additions are vias plus <= 0.3 mm jogs ending on GND vias.
- Stackup material, plane fillet, pad mask margin, footprint-forbidding rule area -> part of the locked snapshot;
  new rule areas must be pour-only on GND plane layers. Mask-only pad crash -> handled.
- Template: the finished neighbour pair is now REFCLK0 (100 MHz HCSL, 15/60 um ~105 ohm, no ball cutouts), and the
  prompt no longer invites copying it.
- Thresholds loosened where Astra called them design choices: skew <= 2.0 ps (~0.1 UI), return-via radius 0.3 mm,
  coupled fraction >= 0.6, impedance band 85-100 ohm.
Not adopted: publishing the hidden limits (the task tests whether these practices are applied unprompted; each
limit is set loose enough that applying the practice at all passes it).

## 3D transition check: evaluated, not used as a gate
dev_3d/transition_sim.py (openEMS, PTH -> 4 staggered microvias -> ball, PML, 0.56-2.7 M cells, 40-280 s, <400 MB in
the pod, converged to 0.3-0.6 dB). TDR Zdiff minimum: with L9 cutout 64 ohm, without 55 ohm, with 64 %-area cutout
60 ohm; cutouts also on L8/L7 68-71 ohm. Return vias change nothing measurable in this model. Margins of a few ohms
and dependence on the feed/PCB modelling make it a poor hidden pass/fail gate, so the geometric cutout coverage
rule (>= 80 % of pad area) is graded instead; the 3D results are the physical evidence that the cutout matters.

## v2 (2026-12-01, from Astra's PROPOSAL_v2.md; implemented and calibrated by Claude)
Why: across 14 v1 runs the hidden return-via radius (0.30 mm) alone separated Opus and Fable from Astra, while our
openEMS model shows no measurable effect of return-via placement; the 85-100 ohm band's top edge equalled the stated
100-ohm termination. Changes:
- Return vias: informational only (info_signal_vias_without_same_span_gnd_via_within_0p30mm).
- Artwork: four more locked 100 um degassing holes on L2/L4 at (2.40, 2.40), (2.40, 2.63), (3.20, 2.17),
  (3.20, 2.40) mm. The v1 trunk channel now has 130 um openings: the pair must weave through them with a width/gap
  that stays in band and coupled (difficulty from coupled constraints, visible in the artwork). The prompt says only
  that the hole pattern is the maker's non-uniform, locked artwork.
- Reference planes: the trace METAL (full width) must sit over filled L2/L4 copper; per leg and plane at most 30 um
  (one dielectric height) unsupported in any 0.5 mm; misses near the route's own transition vias are exempt unless
  they lie in a locked degassing hole. The one-width halo is informational.
- Impedance: band 85-105 ohm; uncoupled arms (edge gap > 0.10 mm) screened against 50 ohm (|reflection| <= 0.10);
  one exact budget per regime, <= 0.25 mm mismatched in any 0.5 mm window (intervals clipped to the window).
- Reference route: v1's 20/40 um pair woven +/-0.115 mm through the openings, corners softened (max bend 22.6 deg).
  Margins >= 50 % on every graded limit.
- Controls (15): 6 positives (golden, 16/35 rect cutouts, split pieces, shifted weave, no return vias, raw edit) and
  9 negatives each failing only its target, except neg_low_coupled_fraction, which also fails skew (see
  controls_expected.json). Not built: Astra's launch-graze positive.

## v3 (2026-12-01, Astra's PROPOSAL_v3.md; built and calibrated by Claude)
Why: v2 was fair but easy. Every frontier route took the clean y ~ 1.985 corridor around the new holes; Fable and
Neon passed. v3 makes the lever bind:
- Artwork: the round-hole columns at x = 2.60 / 3.00 become a full-height vent field (x = 2.55-3.05) of 23 obround
  pour voids alternating L2 / L4. Between neighbouring slots both planes keep a 38 um common land (web): room for one
  trace, not a pair. Astra's corridor sweep (astra_probes_v3/corridors.py) shows every bump-to-PTH route must cross the
  field and no in-band pair fits one web, so the pair must split onto two webs (~160 um apart, uncoupled) and
  reconverge soon enough to keep the coupled fraction, arm impedance and skew. Splitting a pair to pass obstacles with
  ~50 ohm legs and matched length is standard practice.
- Stated rule (new, DRC-enforced): within VENT_FIELD, TX0 runs only as uninterrupted L3 traces (closes layer hops).
- Grader: the uncoupled-arm screen uses a slotted-field bound inside the field (a wide arm counts as low only if the
  open-top, L5-referenced bound is also below the floor). All v2 checks kept.
- Caveat recorded: the slots alternate planes, so a pair crossing coupled keeps one reference and stays near 97 ohm;
  it fails the "no trace metal over adjacent-plane voids" practice rule (graded since v1), not impedance.
- Controls (17, all as expected): positives golden (coupled fraction 0.691, min margin 15.2 %), alternate northern
  webs (17.6 %), constant 21 um width, 35 um web arms, split pieces, no return vias, raw edit; negatives stay_coupled,
  stay_split, pinch, wide core arm, layer hop (DRC), no ball cutout, skew, square corners, stub, starter.
