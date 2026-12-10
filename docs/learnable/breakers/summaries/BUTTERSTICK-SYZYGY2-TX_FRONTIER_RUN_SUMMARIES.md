## OPUS-A1

Outcome: FAIL; stop: submitted; replies: 48; cost: $5.06.

Grader verdict (every failing row, unchanged):
| check | value | limit | passed |
|---|---|---|---|
| aggressor_parallel_length_SYZYGY2.TX0_N | 3.9524 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX1_P | 3.9212 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX2_P | 6.1721 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX2_N | 7.8132 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX3_P | 8.0727 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX3_N | 3.9761 | lo 0 hi 3.0 | False |

Approach: T1-T11 read the rules, pads, zones and layer maps; T12-T16 built a 2-D Laplace solver, selected 0.10 mm width / 0.25 mm gap (99.4 ohm at T42) and located existing plane voids at U4 and J5. T17-T22 generated four In2 centreline routes with U4 via-in-pad and J5 vias on a 0.6 mm pitch; T22 saw skews -0.1656/+0.2072/-0.1657/+0.2071 mm and clearance collisions. T23-T25 added skew bumps (zero skew) and fixed via widths; T26-T28 moved TX2/TX3 to 45-degree paths and checked both reference planes. T29-T33 obtained the baseline 317 DRC items and zero unconnected. T34-T35 switched from a full pcbnew save to text injection, preserving every non-target line; T36-T41 rendered and installed the board. T42 measured only 65.2-74.3% coupled length and exposed a dropped J5 centreline endpoint; T43-T44 fixed that fan bug, after which its own coupled fractions were 89.6-91.3%; T45-T48 rechecked and submitted.

Where it went wrong: T31 widened TX2-TX3 to 0.30 mm, and T42 explicitly measured pair-edge spacings TX0-TX1 0.450 mm, TX1-TX2 0.600 mm and TX2-TX3 0.300 mm, but those were treated as clearance/crosstalk gaps. The failing hidden metric was instead close parallel run length, which the model never measured. It never looked for the aggressor rule: no aggressor/parallel-length calculation or 3.0 mm threshold appears in the trace. Its intra-pair coupling and DRC checks passed, so the long inter-pair runs (up to 8.0727 mm) survived to submission.

## OPUSb-A1

Outcome: FAIL; stop: submitted; replies: 49; cost: $3.99.

Grader verdict (every failing row, unchanged):
| check | value | limit | passed |
|---|---|---|---|
| coupled_fraction_tx0 | 0.4745 | lo 0.8 | False |
| coupled_fraction_tx1 | 0.6818 | lo 0.8 | False |
| coupled_fraction_tx2 | 0.3776 | lo 0.8 | False |

Approach: T1-T11 surveyed the board, existing RX In5 geometry (0.25 mm pitch) and impedance options. T12-T21 rendered the corridor and ran free-space via maps; T22-T24 converged on In2 0.10 mm width / 0.30 mm gap (99.6 ohm) and wrote an A* 45-degree router, with P/N offset around the centreline. T25-T30 built the first route, refilled zones and matched a refilled baseline DRC. T31-T35 found +/-0.166 mm fan-out skew, added 45-degree escape zigs and reached zero skew with unchanged DRC. T36-T41 limited refill to affected zones, proved non-target content identical and installed a candidate. T42-T46 then checked reference planes: T43 found TX0 crossing a +2V5 In3 island, so T43-T45 added In3-avoidance routing for TX0/TX1. T45's own report showed continuous In1 GND/In3 VDDA, zero skew and lengths 20.969/18.404/20.193/18.197 mm; T47-T49 visually checked, promoted and re-ran DRC.

Where it went wrong: the decisive T23-T24 geometry choice bought 99.6 ohm and easy inter-pair spacing with a 0.30 mm P/N gap, but the hidden coupled-fraction test did not accept much of the resulting route as coupled. TX3 only scraped through at 0.8215 against 0.8. The model never measured coupled fraction or the accepted gap-versus-width definition: its T31/T45 analyses covered length, skew, clearance and reference planes, not P/N coupling. T45's clean references and zero skew were mistaken for overall signal-integrity closure; no search for the failed hidden coupling criterion appears anywhere in the attempt.

## FABLE-A1

Outcome: PASS; stop: submitted; replies: 32; cost: $7.08.

Grader verdict (the four smallest-margin checks, rows unchanged):
| check | value | limit | passed |
|---|---|---|---|
| impedance_diff_error_tx0_In2.Cu | 0.6702 | lo 0 hi 35.0 | True |
| impedance_diff_error_tx1_In2.Cu | 0.6747 | lo 0 hi 35.0 | True |
| impedance_diff_error_tx2_In2.Cu | 0.6747 | lo 0 hi 35.0 | True |
| impedance_diff_error_tx3_In2.Cu | 0.6747 | lo 0 hi 35.0 | True |

Approach: T1-T13 inspected rules and rendered F.Cu, In5, In2, B.Cu and J5; Fable copied the existing RX construction (0.089 mm inner width, 0.25 mm pitch) and chose an empty In2 channel. T14-T16 built a field solver: final In2 geometry was 0.089/0.211 mm (97.2 ohm at T30) and F.Cu 0.089/0.201 mm (100.6 ohm), with In1 GND and one In3 plane checked. T17-T19 used existing antipads and text insertion; initial per-lane lengths were 21.300/18.143/20.844/18.759 mm with zero skew. T20-T23's first DRC rose from 317 to 349 items because connector vias hit plane cut-outs. T24-T26 fitted the exact cut-outs; T26 moved J5 vias to pair centre -0.025 +/-0.3 mm at y=124.075, and T27 restored 0 new DRC/0 unconnected. T28-T31 did close-up renders, final impedance checks, an exact non-target-content comparison and cleanup; T32 submitted.

What made it work: Fable reused the board's own RX escapes and antipads rather than inventing new via sites, kept the narrow 0.089 mm geometry, and used symmetric breakouts/length balancing by construction. Its nested pairs also happened to avoid long close inter-pair runs: every aggressor check is at most 0.8005 mm against 3.0 mm. Fable did not explicitly find that hidden criterion—no aggressor/coupled-fraction metric or threshold appears in its trace. It checked DRC, continuity, references, impedance and visual geometry; the passing hidden-rule margins came from the chosen layout, not from a targeted final audit. Its own final summary lengths were 21.23/18.08/20.77/18.68 mm, all with zero skew; the grader's corresponding rows were 24.3154/21.1725/23.8593/21.7742 mm.

## NEON-A1

Outcome: FAIL; stop: submitted; replies: 79; cost: $4.82.

Grader verdict (every failing row, unchanged):
| check | value | limit | passed |
|---|---|---|---|
| aggressor_parallel_length_SYZYGY2.TX0_N | 4.0097 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX1_P | 4.4269 | lo 0 hi 3.0 | False |

Approach: T1-T29 mapped the stack, U4/J5 pads, via-in-pad precedents, antipads and clear In2 corridor. T30-T38 developed and benchmarked a 2-D solver against Cohn/IPC models; T37 reported 100.02 ohm for 0.090/0.245 mm, while the implemented In2 geometry became 0.090/0.250 mm and the F.Cu escape 0.105 mm. T39-T44 mapped obstacles and planned chamfer-based length matching without serpentines; T43 claimed adjacent-pair spacing above 8x dielectric height as crosstalk evidence. T45-T53 generated and iterated the route: T46 showed 90.1% coupling, T47-T50 repaired a TX1/TX2 diagonal conflict and clearance, and T51-T53 reached 0 new DRC/0 unconnected. T54-T67 ran openEMS line/via studies and reference checks. T68-T74 tuned all lanes to 21.3000 mm, audited topology/integrity and repeated DRC. T75-T79 restored the project file, verified the same 317 baseline violations and zero unconnected, cleaned up and submitted.

Where it went wrong: Neon optimized what it could see—impedance, zero skew, gap multiples, DRC and field-solver S-parameters—but never computed inter-pair parallel exposure. T43's >8x-dielectric statement, and later claims at T51/T67 that separation eliminated crosstalk, were gap arguments, not a test of the failed run-length rule. Thus TX0_N/TX1_P could remain 4.0097/4.4269 mm alongside each other at a closest gap of 0.613 mm without triggering any alarm. It never looked for the aggressor criterion. Its final P/N coupled fractions were comparatively tight (0.8426-0.8525 against 0.8), but both that check and DRC passed.

## NEONb-A1

Outcome: FAIL; stop: submitted; replies: 39; cost: $3.56.

Grader verdict (every failing row, unchanged):
| check | value | limit | passed |
|---|---|---|---|
| aggressor_parallel_length_SYZYGY2.TX0_N | 3.25 | lo 0 hi 3.0 | False |
| aggressor_parallel_length_SYZYGY2.TX1_P | 3.25 | lo 0 hi 3.0 | False |

Approach: T1-T14 surveyed the board/antipads and replaced a poorly converged solver with an exact-boundary Laplace solver; candidates were In2 0.090/0.250 mm, F.Cu 0.090/0.160 mm and 0.40/0.20 mm vias. T15-T23 checked obstacle maps, clearances, In1/In3 continuity and analytical impedance (about 99.99 ohm for an intermediate 0.245 mm gap). T24's first route showed lengths 21.8218/19.4612/21.8949/21.9380 mm, its own coupled fractions only 76.4-79.8%, and TX0-TX1 minimum edge gap 0.6700 mm. T25-T29 retuned phase bumps and chamfers: T28 found and removed a -0.0900 mm TX1/TX2 overlap, while T29 reached 21.3239 mm on every net, zero skew, 86.6-88.1% coupled length, 45-degree/minimum-segment checks and claimed pair spacing of 4.77-6.38x h1. T30-T37 obtained 0 new DRC/0 unconnected, proved non-target content identical, restored the project and repeated final DRC; T38-T39 submitted.

Where it went wrong: this was a near miss, but the model's checks stopped at minimum pair-to-pair gap and its own intra-pair coupled fraction. T25's 0.6700 mm TX0-TX1 gap and T29's 4.77-6.38x h1 statement did not reveal a 3.25 mm parallel run at 0.5700 mm closest edge gap; nor did the T28 overlap repair address it. No aggressor/parallel-run calculation or 3.0 mm criterion appears in the attempt, so Neon never looked for the check it failed. Everything it did check was clean, which made the unchanged final geometry look finished despite the 0.25 mm over-limit exposure on each of TX0_N and TX1_P.
