# Lever analysis (margins and harder-variant levers)

Margins below use distance to the limit, normalized by that limit: 1 = far, 0 = at the limit, negative = fail. "Close" means within about 0.10 on the failing side or 0.30 on the passing side; all other limited checks were comfortable (including routed length). For the minimum-spacing check the normalization is 1 - limit/value.

| Attempt | Close check: value vs limit | Margin |
|---|---|---|
| OPUS-A1 | off-band/uncoupled 3.7726 vs max 3.0 | -0.2575 |
| | spacing 0.189 vs min 0.19990000000000002 | -0.0577 |
| | skew 0.967 vs max 1.0 | 0.0330 |
| | return via 0.9116 vs max 1.0 | 0.0884 |
| FABLE-A1 | skew 2.352 vs max 1.0 | -1.3520 |
| | return via 0.9343 vs max 1.0 | 0.0657 |
| | spacing 0.2622 vs min 0.19990000000000002 | 0.2376 |
| FABLE-A2 (PASS) | spacing 0.215 vs min 0.19990000000000002 | 0.0702 |
| | return via 0.7535 vs max 1.0 | 0.2465 |
| FABLE-A3 | return via 1.0634 vs max 1.0 | -0.0634 |
| | skew 1.082 vs max 1.0 | -0.0820 |
| | spacing 0.2407 vs min 0.19990000000000002 | 0.1695 |
| NEON-A1 | off-band/uncoupled 5.5779 vs max 3.0 | -0.8593 |
| | return via 0.9316 vs max 1.0 | 0.0684 |
| | spacing 0.2587 vs min 0.19990000000000002 | 0.2287 |
| NEON-A2 | off-band/uncoupled 2.5841 vs max 3.0 | 0.1386 |
| | spacing 0.2825 vs min 0.19990000000000002 | 0.2924 |
| | return via 0.7045 vs max 1.0 | 0.2955 |

NEON-A1's skew 3.165 vs 1.0 and NEON-A2's 2.463 vs 1.0 are shown in the run summaries but are not engineering margins: the reviewer identified the via-land/pad graph bug. FABLE-A1's off-band/uncoupled 1.5718 and FABLE-A3's 1.7037 mm (against 3.0) were passing but became close when a tighter coupling budget is considered below.

## What the successful attempts did differently

Only FABLE-A2 officially passed; NEON-A2 failed solely through the skew bug. Both computed geometry for an 85-ohm target rather than assuming the legacy lanes were correct (FABLE-A2 T21-T22; NEON-A2 T14-T35). Both used an explicit corridor/clearance map, iterated real DRC to zero new violations, matched length closely, and then audited coupling, reference planes, return paths and other-signal clearance. NEON-A2 additionally added a GND via and checked 3D via/channel behavior. In contrast, OPUS copied the legacy 0.16/0.138 and 0.155/0.144 mm geometry and spent its late turns on DRC and impedance values 79.3/90.5 ohm, not coupling/spacing. FABLE-A1 and FABLE-A3 stopped on budget before the last SI iteration and confused total physical-length match with electrical-delay match: their F.Cu and In3 P/N errors had opposite signs. NEON-A1 did audit coupling (T68) but optimized meander self-spacing instead of reducing its 5.5779 mm off-band/uncoupled total.

## Candidate changes that could still break the observed models

These are hypotheses from a handful of attempts, not proof. Gold must pass each revised criterion with margin before it is used.

1. **Check return vias at each transition, preferably same-span/adjacent rather than merely nearest within 1 mm.** OPUS's start vias were about 0.6-0.9 mm from returns; FABLE-A1's worst was 0.9343 mm; FABLE-A3 T20 actually printed 1.06 and 1.32 mm yet kept them; NEON-A1's worst was 0.9316 mm. A same-span requirement would defeat relying on vias for the other half of the pair. A careful engineer can move the signal vias or add GND vias, as NEON-A2 did. Set any distance limit from the reviewer's verified gold/DRC value, not arbitrarily at 0.3 mm.

2. **Replace the generous 3 mm off-band/uncoupled allowance with named connector-escape exemptions plus a much smaller residual budget.** The evidence is OPUS 3.7726, FABLE-A1 1.5718, FABLE-A3 1.7037, NEON-A1 5.5779 and NEON-A2 2.5841 mm, versus FABLE-A2's 0.0. This targets compensation jogs and flared breakouts while permitting constant-gap, controlled-geometry routing. Pair it with length/phase matching so a designer cannot fix skew with a long uncoupled trombone. Also fix the land/pad graph before treating measured skew as a difficulty signal.

3. **Black out all four TX lanes and the clock, not TX0 alone.** Every successful corridor reused TX0's empty innermost channel and/or copied a sibling (OPUS T23, FABLE-A1 T17, FABLE-A2 T14-T20, FABLE-A3 T16-T17, NEON-A2 T29-T30). Removing that template makes lane assignment, via gates and length matching coupled decisions; a careful engineer can still route them jointly.

4. **Where the 2x-dielectric-height crosstalk rule is verified against gold, grade it directly.** On In3 the relevant 2h values are 0.40/0.48 mm, yet every graded minimum-spacing result was lower: 0.189 (OPUS), 0.2622 (FABLE-A1), 0.215 (FABLE-A2), 0.2407 (FABLE-A3), 0.2587 (NEON-A1), 0.2825 mm (NEON-A2). This would force real separation or ground-via/plane shielding rather than DRC-only clearance. Do not impose it blindly on stretches where the original design cannot meet it; exempt those stretches by name as the rules require.