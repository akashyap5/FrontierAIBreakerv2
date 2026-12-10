# BUTTERSTICK-LEARN-1: Kimi K3.1 Pro attempt summaries

All four prompt files are identical; R1, R1b, R1c and R1d are the same E5-variant task, not successive rule changes. Together R1-A1/A2 and R1b/R1c/R1d-A1 are 4 passes in 5 attempts. The open FPGA-side ends were P (129.675, 114.248222), N (129.925, 114.351778); the connector-side ends used by the solver were P (131.977502, 124.865803), N (131.983529, 124.582629), all on In5.Cu.

## R1-A1

**Outcome:** PASS; stop `submitted`; 82 replies; **$1.92**. The four narrowest grader margins were:

| check | value | limit | passed |
|---|---|---|---|
| length_rx0_SYZYGY2.RX0_P | 28.6211 | lo 0 hi 35.0 | True |
| length_rx0_SYZYGY2.RX0_N | 28.6211 | lo 0 hi 35.0 | True |
| aggressor_parallel_length_SYZYGY2.RX0_P | 1.7655 | lo 0 hi 3.0 | True |
| aggressor_parallel_length_SYZYGY2.RX0_N | 1.715 | lo 0 hi 3.0 | True |

**Approach, in order:** turns 1-5 read the 10 MB board, fixed target objects, net class and baseline DRC (321 violations, two unconnected). Turns 6-25 built and debugged a finite-difference impedance solver and investigated In3/In5 references; it eventually stayed on In5/In6 GND without new vias. Turns 26-49 extracted fixed lengths (P 12.801409346496728 mm, N 13.315158540875984 mm) and tried direct, crossed and parallel endpoint constructions. Turn 50 wrote a low-skew candidate (calculated skew -0.0000524588 mm), but full DRC found two GND-via conflicts. Turns 51-75 searched via detours/S-channels with repeatedly incomplete obstacle checks; turn 75 still had N 0.2368 mm from the +2V5 via and P/N distance 0. Turns 76-78 diagnosed the real endpoint issue: unnecessary final vertical segments caused crossings. A left-of-via route at x=130.0/130.25 with horizontal joins at the fixed Y levels gave DRC 317/0 unconnected and skew 0.1169538 mm (turn 78). Turn 79 applied a reversed meander and got skew -4.44 mm; turn 80 replaced it with a 0.2 mm outward N bump (h=0.3127769), calculated skew 1.24e-14 and again got DRC 317/0. Turn 81 restored the project and verified non-target copper unchanged; turn 82 submitted.

**What made it work / waste:** the decisive simplification was turns 77-78 (remove final verticals), followed by exact length compensation at 80, not the early impedance work. The pass also kept fixed copper and avoided new vias, so reference/return/integrity checks were inherited. About 20 turns (6-25) went into unreliable impedance models, and most of 26-76 into broad searches, buggy obstacle cropping and repeated via-channel failures. Final delivery was very late: only four turns remained when the clean route appeared.

## R1-A2

**Outcome:** FAIL; stop `submitted`; 70 replies; **$1.48**. Sole failing row, unchanged:

| check | value | limit | passed |
|---|---|---|---|
| min_edge_gap_rx0 | 0.0966 | lo 0.1 | False |

**Approach, in order:** turns 1-11 read the board, target escapes, planes and obstacles. Turns 12-16 wrote a custom electrostatic impedance solver; turns 17-20 attempted the first route, but insertion/placement mistakes required diagnosis and a rebuild. Turns 21-27 enumerated vias/pads and tried plotting (turn 27 made `route.png`, but there was no image-viewing tool). Turns 28-39 evaluated candidate channels and fixed lengths. Turns 40-55 iterated complete routes and DRC, including a self-crossing at 53; turn 55 reached 317 violations and zero unconnected. Turns 56-58 built a proper starter-versus-final DRC comparison. Turns 59-66 tuned pitch and bend positions. Turn 67 selected 0.090 mm width and 0.239 mm pitch; turn 68 reported "final centerline clearance 0.186620393655532", "edge clearance 0.09662039365553202 required 0.0889", and skew 0.039058917154505934. Turns 69-70 audited vias and submitted.

**Where it went wrong / waste:** turns 63-68 traded away hidden-review margin. Kimi treated 0.09662 mm as acceptable because it exceeded the 0.0889 mm DRC clearance; the separate coupled-edge floor was 0.1 mm, so the board failed by 0.0034 mm. Its final 0.9888 coupled fraction, 10.0373 ohm differential-impedance error and zero new DRC errors all passed. Waste included about four turns on impedance, three on malformed insertion, two plotting without viewing, many small DRC iterations at 40-53, and extra baseline/project debugging at 56-58. The decisive miss was verification against the wrong clearance criterion at 68, not connectivity or length.

## R1b-A1

**Outcome:** PASS; stop `submitted`; 71 replies; **$2.33**. The four narrowest grader margins were:

| check | value | limit | passed |
|---|---|---|---|
| length_rx0_SYZYGY2.RX0_P | 27.5674 | lo 0 hi 35.0 | True |
| length_rx0_SYZYGY2.RX0_N | 27.54 | lo 0 hi 35.0 | True |
| aggressor_parallel_length_SYZYGY2.RX0_P | 1.7655 | lo 0 hi 3.0 | True |
| aggressor_parallel_length_SYZYGY2.RX0_N | 2.365 | lo 0 hi 3.0 | True |

**Approach, in order:** turns 1-13 inspected fixed copper, target open ends and baseline DRC. Turn 14 generated a first lower-left route with shorts/clearance errors; turns 15-24 tried direct, outer-channel and In2/via alternatives. Turns 25-34 censused layers, made occupancy maps and ran A*, but large detours crossed power/J5/RX1 copper. Turn 35 returned to the narrow left-of-RX1 channel and was close to clean. Turns 36-40 tested symmetric corner variants, mostly fighting bend clearance. Turn 39 identified the key construction error: 45-degree bends staggered by 0.10 mm rather than the 0.25 mm pitch projection. Turn 41 reconstructed the validated asymmetric route and obtained 317 violations/zero unconnected, with total lengths 24.4773626/24.4499758 mm. Turns 42-43 audited preservation: 12 tracks added, none removed, after deleting `/tmp/inspect.py`, which had shadowed Python's `inspect` module. Turns 44-66 went back into impedance calculations and wider/In2 experiments; turns 50-58 also wasted time on test boards that KiCad would not load. Turns 67-68 measured minimum pitch 0.2461809 mm and edge gap 0.1571809 mm, recognizing the tightest point was at the supplied connector launch. Turns 69-70 found KiCad had migrated the project from 11,224 to 14,623 bytes and restored it byte-for-byte; turn 71 submitted.

**What made it work / waste:** the turn-39/41 corner correction and acceptance of a simple asymmetric In5 route, rather than the earlier layer changes/detours, produced closure with 27.39 um own-measured mismatch. Fixed geometry carried the reference/return checks. Roughly turns 21-34 (about 12-14 turns) explored unproductive detours/A*, while 44-66 (about 20, including the broken test-board loop) were mostly impedance/verification churn. Final coupled fraction 0.8856 and aggressor-N run 2.365 mm passed but were not generous.

## R1c-A1

**Outcome:** PASS; stop `submitted`; 56 replies; **$1.45**. The four narrowest grader margins were:

| check | value | limit | passed |
|---|---|---|---|
| length_rx0_SYZYGY2.RX0_P | 28.5186 | lo 0 hi 35.0 | True |
| length_rx0_SYZYGY2.RX0_N | 28.5186 | lo 0 hi 35.0 | True |
| aggressor_parallel_length_SYZYGY2.RX0_P | 1.7655 | lo 0 hi 3.0 | True |
| aggressor_parallel_length_SYZYGY2.RX0_N | 1.715 | lo 0 hi 3.0 | True |

**Approach, in order:** turns 1-8 read the target/fixed geometry and nearby obstacles. Turn 9 wrote a generator; turn 10's six-segment route had zero unconnected but 322 violations. Turns 11-14 chased a supposed endpoint crossing with an In4 two-via swap; turn 14 also exposed duplicate old/new objects because the script appended without a reliable clean rebuild (355 violations). Turn 15 reverted to no vias and rebuilt from `starter/`; turn 16 achieved 317/zero unconnected. Turn 17 measured total P 25.4285991 mm and N 25.3116453 mm: fixed N was 0.5137492 mm longer while the middle favored P. Turns 18-38 built/debugged another finite-difference solver through mesh, sign, indexing and unit bugs; usable results at 38 were about 95.65 ohm with the upper plane and 97.29 without, so it retained 0.089 mm/0.25 mm geometry. Turns 39-44 shifted corners and accounted for length; turn 45's compensation jog went toward P and shorted. Turns 46-49 restored an explicit six-segment generator. Turn 50 used an outward N jog and remained DRC-clean; turn 51 measured P 25.428600/N 25.428636 mm (37 nm in that copper-only calculation; grader skew 4e-05). Turns 52-55 checked UUIDs, structure, DRC and removed scratch; turn 56 submitted.

**What made it work / waste:** rebuilding from original starter at 15-16 and the outward, not inward, length correction at 50 were decisive. It did not need new vias or a new layer, and the final fixed-copper/integrity checks passed. The biggest waste was 18-38 (21 turns) on the impedance solver; 39-49 added about six turns of mis-targeted corner/tuning iterations, and the via/duplicate episode consumed 11-14. This was the cheapest and shortest passing attempt.

## R1d-A1

**Outcome:** PASS; stop `submitted`; 77 replies; **$2.56**. The four narrowest grader margins were:

| check | value | limit | passed |
|---|---|---|---|
| min_edge_gap_rx0 | 0.123 | lo 0.1 | True |
| impedance_diff_error_rx0_In5.Cu | 29.4517 | lo 0 hi 35.0 | True |
| length_rx0_SYZYGY2.RX0_P | 27.8493 | lo 0 hi 35.0 | True |
| length_rx0_SYZYGY2.RX0_N | 27.8342 | lo 0 hi 35.0 | True |

**Approach, in order:** turns 1-6 inspected the board and baseline DRC. Turns 7-8 produced a simple clean route, then turns 9-20 built a Gmsh/FEM impedance model, repeatedly fixing factor-of-1000 and velocity-unit errors; turn 20 preferred 0.15 mm width/0.18 mm gap (calculated 99.884 ohm). Turns 21-23 generated a wide route, discovered it had appended duplicates, and rebuilt cleanly with matched lengths. Turn 24's DRC comparison found a new corner clearance of 0.0858 mm versus 0.0889 mm; turns 25-31 tried shifts and tapers. Turns 32-42 searched hybrid narrow-bend/wide-body geometries; turn 41 found clean candidates at x=129.98/130.00, and turn 42 calculated 99.491 ohm for 0.16 mm width at 0.305 mm pitch, but total skew was about 0.52 mm. Turns 43-53 attempted dogleg/root solves, often failing the Brent bracket; turns 54-63 tried lateral, left/right and narrower alternatives, encountering J6/power pads. Turns 64-72 moved compensation to the connector exits; turn 71 achieved an exactly matched monotonic candidate, still DRC-clean. Turn 73 then recognized the wide body occupied only short stretches and abandoned it. Turns 73-75 built concentric arcs at constant 0.283174 mm pitch; turn 74 had dangling arc starts, turn 75 joined exact endpoints and got 317/zero unconnected. Turn 76 measured N 24.74471235/P 24.75955943 mm (about 0.01485 mm skew), zero missing original records, 15 added records and unchanged project; turn 77 submitted.

**What made it work / waste:** the late arc construction (73-76) preserved width/pitch through bends and avoided the corner clearance that killed earlier candidates. However, Kimi's own ~99.5 ohm estimate did not predict the grader: final `z_diff` was 70.54826 and error 29.4517, only 5.5483 below the error ceiling; final edge gap 0.123 also had just 0.023 mm absolute margin. Turns 43-72 (about 30) were mostly unsuccessful skew compensation/root bracketing, and turns 9-20 plus 27-31 were solver/geometry churn. The pass was real but much closer electrically than Kimi believed.
