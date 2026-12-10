# Lever analysis — BUTTERSTICK-LEARN-1

## What changed, by lever

- The four supplied prompts (`R1`, `R1b`, `R1c`, `R1d`) are **byte-identical**. Thus R1b/c/d do not show further lever changes in this evidence: they are additional attempts at the same task. E1 is embodied throughout (one short lane, one In5.Cu layer); E3/E4/E6/E7 are absent (criteria and board facts remain hidden; limits unchanged; no closure-audit instruction).
- Between round 0 and this version the only substantive change was an **E5 setting**, not a new lever: E5.1 (about 38% of each leg blacked out) -> **E5.2** (Ergo called it E5.4), about 48% blacked out. The connector-side cut moved into the diagonal/serpentine approach; fixed copper fell from 38/36 objects to 15/16, and the missing middle grew from 11.55336/11.61572 mm to 14.95861/14.44486 mm (P/N). Gold, starter construction rules and all checks stayed unchanged.
- Measured result here: **4/5 attempts passed** (R1-A1, R1b-A1, R1c-A1, R1d-A1), so the version remained in the “too easy” band (allowed target is 1-3/5). All five stopped by submission, not turn/budget/infra limits; costs were $1.45-$2.56.

## Failures that disappeared, and failures that remained

- Against the author's round-0 evidence, the task became less template-like: round 0's easy, nearly aligned bridge was no longer sufficient. In these five attempts, the catastrophic modes seen on other tasks did **not** occur: no open/branched final net, no added return-via/reference-plane failure, no board-integrity failure, and no new-DRC failure. Length and skew also passed in every attempt (skew values were 0, 0.03906, 0.02739, 4e-05 and 0.01512 mm).
- The only outright failure was **min_edge_gap_rx0 = 0.0966 against lo 0.1**, in R1-A2. Kimi checked against the 0.0889 mm DRC clearance and shipped a 0.0966 mm gap, missing the separate hidden 0.1 mm floor by 0.0034 mm.
- Two narrow near misses remained despite the pass: R1d-A1's impedance error was 29.4517 (limit 35) and edge gap 0.123 (limit 0.1); its own field model predicted about 99.5 ohm while the grader computed 70.54826 ohm. R1b-A1 also had only 0.8856 coupled fraction and a 2.365 mm aggressor run. Thus a pass did not always mean robust electrical margin.

## Hypothesis, and lessons for a new task

This is **correlation from a handful of attempts, not cause**. Plausibly, retaining fixed launches/vias removed the terminal/return-path disasters, while lengthening and de-aligning the missing middle restored real routing work without revealing the review. But 4/5 passes says the added difficulty was still insufficient; R1-A2 looks like an independent verification mistake rather than inability to route. Kimi's own impedance models were repeatedly wrong, so its confidence is not evidence of margin.

Recurring failure modes to design against are: long custom impedance/solver debugging; using the wrong acceptance criterion (DRC clearance versus engineering gap); duplicate copper or stale-script appends unless every build starts from the pristine starter; late delivery; excessive detour/layer-change ideas; and unproductive final length-tuning/root searches. A one-lane route here took **56-82 replies** ($1.45-$2.56), with the fastest clean route at turn 16 but the best geometry often appearing only after turn 70. A new task needs a generous reply allowance or a shorter, cleaner middle.

For a different design, try **E5.1/E5.2 first** (one lever per round, varying only fixed-copper share), because fixed ends preserve the task while moving difficulty in measurable steps. On this geometry, go beyond 48% blackout while retaining sound launch/return ends rather than tightening limits. Then try **E7** if closure/audit errors dominate; use E3/E4 only if restoring copper is not enough, and E6 only with a cited standard—not fitted to Kimi's route.
