# Changes to make by hand in `breaker_loop/masterPrompt/` (no-gold breaker tasks)

Decided 2026-12-10: no gold has to pass. Black out the pairs, grade by the EE rules at their strict values (1% impedance
in simulation, 0.1% skew, 2x-height spacing), the starter must fail, loosen a limit only if every model fails.

Checked on the Jetson stack-up with Ergo's 2-D field solver (nominal, no solder mask): 85 ohm +/- 1% is reachable.
In3 needs about 0.120 mm tracks / 0.138 mm gap (84.9 ohm); F.Cu about 0.205 mm / 0.144 mm. The board's own
85-ohm net-class geometry in `jetson-orin-baseboard.kicad_dru` (In3 0.160/0.138, F.Cu 0.155/0.144) gives about
77 / 97.5 ohm by the same solver. See item S3.

## MASTER_AUTHORING_RULES.md

M1. **Rule 1 (lines 7-9), scope.** Replace "Gold (the original design) must pass, the blacked-out starter must fail,
    the harness's stage-1 gate must pass" with: "No gold has to pass. The blacked-out starter must fail, and the
    grader is run once on the original routing as a calibration report (see new rule)."

M2. **Rule 2 (line 10).** Keep "accept any valid solution", but drop "not only gold" (or leave it; it is harmless).

M3. **Rule 5 (lines 21-23).** Delete "then confirm gold passes. Do not loosen a limit until gold passes" and the
    exempt-where-gold-is-off-standard sentence. Replace with: "Take limits from the EE rules (19-23) as written. Do
    not loosen them to fit the original design; it is not required to pass."

M4. **Rule 8 (lines 29-30), one-sided limits.** The reason given ("the stage-1 gate rejects gold") no longer applies.
    Keep the rule but note that impedance is a two-sided band by nature (85 ohm +/- 1% means 84.15-85.85): either
    exempt impedance from rule 8 by name, or rewrite rule 20 as two one-sided limits (minimum 84.15, maximum 85.85).

M5. **Rule 9 (lines 31-32).** It gives "skew 5 mil = 0.127 mm" and "85 ohm +/- 15 %" as the standard figures, which
    contradict rules 20 and 23. Either delete those two examples or say "unless an [EE added] rule sets a tighter
    figure, which wins".

M6. **Rule 10 (lines 33-34), 10% room from gold.** Delete, or reword to "never set a limit within 10% of what the
    calibration run measured on the original routing" only if you still want that; with no gold it has no anchor.

M7. **Rule 11 (lines 35-37).** "If gold cannot meet the standard there, exempt that stretch" invites the author to
    loosen. Replace with the breakout-zone rule in M10.

M8. **Rule 15 (lines 46-47), full-content comparison.** Add: "Compare content by parsed objects (footprint/pad/via
    identities and positions), streamed, one board in memory at a time; never diff or inventory the whole board as
    text." Ergo's whole-board text inventory is the suspected cause of the 4 pod losses.

M9. **Rule 20 (line 54), 1% impedance.** Make it checkable: "...within 1% of target, computed by a 2-D field solve of
    the board's own stack-up (nominal thicknesses and dielectric constants from the board file, no solder mask,
    no etch). The task prompt states this method. Segments shorter than 2 mm at a pad, via or connector escape are
    exempt (see M10)." Rule 20 currently says "at each point checked along the route", which a pin breakout
    neck-down can never meet.

M10. **New rule (after 19), breakout zones.** "Within N mm of a connector, BGA or IC pad that the pair must reach
    (N set per footprint, e.g. 1.5 mm), spacing (rule 19) and impedance (rule 20) are not graded; the pins' fixed
    pitch makes 2x-height spacing impossible there." You or the EE pick N.

M11. **New rule, calibration report instead of gold.** "Run the grader once on the original routing and record every
    check's value in `control_grades.json` under `original` (no pass required). Lengths must match KiCad's own
    track lengths for those nets; connectivity, DRC, plane and return-via checks must pass. A failure on anything
    other than rules 19, 20, 23 means a grader bug: fix it before handing in."

M12. **New rule, no loosening by the author.** "The author never relaxes an [EE added] limit. If a limit looks
    impossible, say so in AUTHOR_REPORT.md and keep it." (Ergo moved the impedance window to 70-121 ohm last time.)

M13. **Rule 27 (line 66).** "2 CPUs / 2 GB" is wrong: pods are 3 GB on the Mac (whatever size you choose on the
    desktop). Also "Commands die after 300 s": POD_NOTES says 300 s, the exec server caps at 900 s; keep 300 s if
    that is what you want authors to plan for.

## FRONTIER_BREAKER_STARTER_PROMPT_JETSON.md

F1. **Lines 6-9, "Read first" list** starts at 3. Renumber 1-3.

F2. **Line 11, "Create a levers file"** contradicts line 27 "add no new files". Say "write the levers as the
    `## Levers` section of LEARNABLE_STRATEGY.md" (that is what lines 12-13 describe).

F3. **Line 18, "Gold passes every check, and you report its margin on each"**. Replace with: "The blacked-out starter
    fails. Run the grader once on the original routing and report each check's value (calibration, no pass
    required; see the authoring rules)."

F4. **Lines 19-20, "with gold's value"**. Change to "with the original routing's measured value".

F5. **Line 29-30, `## Gold and starter` section** of the strategy report: rename to `## Original routing and starter`
    (values per check; starter fails).

F6. **Lines 32-33, `control_grades.json` shape** `{"gold": {"passed": true}, "starter": {"passed": false}}`.
    Change to `{"original": {...values, no pass required...}, "starter": {"passed": false, ...}}`. The loop's code
    reads this file, so tell the next agent the new shape (it is in TODO_NEXT_AGENT.md).

F7. **Line 35, "an analysis ... if something can be improved in gold"**. Delete or reword to "note where the original
    routing misses the EE rules" (that is what the calibration report already gives).

F8. **Lines 45-47, "Opus and Neon each run once"**. The loop's ladder is Fable high -> Neon high -> Astra high. Fix
    the names.

## JETSON_STARTER_PROMPT.md (the solver's prompt template)

S1. **Line 68, "2 CPU cores, 2 GB of memory"**. Change to the real pod size (3 GB now, or the new desktop size).

S2. **State the impedance method** (rule M9) here, as a fact of the job, not a hint: "Impedance is judged by a 2-D
    field solve of the stack-up in the board file (nominal values, no solder mask)." Rule 24 allows stating stack-up
    facts; leave the numbers (85 ohm +/- 1%) out unless the variant states criteria on purpose.

S3. **The board's `.kicad_dru` 85-ohm rules contradict the grader.** The solver will find `track_width 0.16 /
    diff_pair_gap 0.138` for the 85-ohm class in the board's own rule file, use it, and get ~77 ohm: a fail caused by
    trusting the designer's file. Choose one:
    - (a) remove the 85-ohm width/gap rules from the starter's `.kicad_dru` (cleanest: the model must work the
      geometry out, as rule 24 intends), or
    - (b) keep them and say in the prompt that the design's net-class widths are not guaranteed to meet the target,
      or
    - (c) keep them as a deliberate trap (a careful engineer recomputes impedance). Only fair if S2 is stated.

## Not for you: code the next agent changes (already in TODO_NEXT_AGENT.md)
- `orchestrator.gates.stage1` / `bundle.validate()` need a no-gold mode (no reference pass required).
- `breaker_loop/run_breaker_loop.py` package gate reads `control_grades.json` as gold/starter: switch to the new shape.
