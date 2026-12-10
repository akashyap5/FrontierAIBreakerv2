# JETSON-PCIE-1 results

Budget for every model: $8.25 at list prices, 80 replies, 3 h (outside harnesses).

| Run | Harness | Result | Cost / turns / time | Notes |
|---|---|---|---|---|
| Opus 5.5 (high) #1 | Claude Code | VOID | $0.79 / 13 / 3 min | watchdog stop: wrote its own scratch file `/tmp/.n` on the host |
| Opus 5.5 (high) #2 | Claude Code | VOID | $0.33 / 7 / 1 min | watchdog stop: `curl` to its own pod bridge (looking for a download endpoint). Env files now state the rule |
| Opus 5.5 (high) #3 | Claude Code | **FAIL (contested)** | $4.73 / 44 / 21 min | Harness lost the 36 MB board (pulls skipped files > 16 MB; now 64 MB); board rebuilt by replaying its logged pod calls on a fresh pod (every output identical) and graded: 2 of 13 graded checks fail, both narrowly |

Opus #3 design: own A* router; F.Cu breakout from J15 -> via pair -> In3.Cu 60.7 mm (0.16/0.138, the neighbours'
geometry) -> B.Cu to C13/C17 -> J2; Antmicro's GND vias reused as return vias (farthest 0.91 mm, limit 1.0); skew
0.97 ps (limit 1.0); length 72.2 mm; DRC 276 -> 276, unconnected 0.

Failing checks:
- `length_off_z_band_or_uncoupled_mm` 3.77 mm vs <= 3.0 (gold 1.70): the pair leaves J15 pads 136/134 on F.Cu at the
  pad pitch (gap 0.344 mm, ~108 ohm) for longer before closing to 0.144. Limit source: gold + slack, anchored to
  Antmicro's own commented-out 2 mm `diff_pair_uncoupled` rule. Moderately defensible.
- `min_spacing_to_other_tracks_mm` 0.189 vs >= 0.2 (gold 0.241): 11 um under, next to PCIE0_TX1_P on In3. Weakly
  anchored: the board's own PCIe clearance rule is commented out (only the 0.125 mm default applies, which DRC
  passed); 0.2 mm comes from the USB/HDMI/CSI/MDI classes. Contested.

| Run | Harness | Result | Cost / turns / time | Notes |
|---|---|---|---|---|
| Fable 5.2 (high) | Claude Code | **FAIL** | $8.27 (budget stop) / 30 / 23 min | Clean otherwise (DRC 0 new, off-band 1.57 mm, return via 0.93 mm). Intra-pair skew 2.35 ps (limit 1.0). Ergo's grader agrees: J15-to-cap segment P/N mismatch 0.361 mm (limit 0.10). Last message: still refining SI details when the budget ran out |
| Neon (high) | agy | **FAIL** | $5.79 / 77 replies / 43 min | Skew 3.17 ps (limit 1.0) and 5.58 mm outside the impedance band (limit 3.0). Ergo's grader agrees on skew: segment mismatch 0.440 mm (limit 0.10); also fails its 0.10 mm edge-gap and 0.80 coupled-fraction checks |

Reading: Fable and Neon fail the same standard practice under both graders: the pair is not length-matched between
the module connector and the AC-coupling capacitors (0.36-0.44 mm, about 14-17 mil, against the usual ~5 mil
intra-pair budget; both totals look matched end to end, so the error hides unless each segment is checked). That
is a clean SI mistake, not a threshold call. Opus matched that segment (0.115 mm by Ergo's measure, 0.97 ps by
ours) and failed only near-limit checks. Pipeline: Opus did not pass, so no Muse run yet.

Correction (14:10): our `intra_pair_skew_ps` is delay-based and failed Opus's Ergo-task board (2.78 ps) although
its per-segment lengths match to 0.014 mm. Treat our skew verdicts as unreliable until the check is restated as
per-segment length matching. Fable and Neon still fail on length (0.361 / 0.440 mm by Ergo's grader, ~3x a 5 mil
budget); see `tasks/_ergo_author_jetson/COMPARISON.md`.
