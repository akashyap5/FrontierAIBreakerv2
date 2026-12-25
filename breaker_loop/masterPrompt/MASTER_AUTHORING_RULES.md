# Authoring rules for model-written tasks (one page)

General rules for any model that authors a task from a real design (blackout + grader). Each comes from a real miss;
the run that taught it is in brackets. Put this page, not long guides, into an author's workspace.

## Scope
1. The job is: black out a part of a real design, write the solver's prompt, write a grader. The original routing is
   the answer key: it must pass every check of the final grader (rules 37-38), and the blacked-out starter must fail.
   A failure of the original means a grader bug or a stack-up mismatch: fix that, never the limit.
   Nothing else: no broken variants, mutations, alternate routes or new checks. [Ergo JETSON-PCIE-1 spent its last
   turns on variants]
2. The grader must accept any valid solution: check the engineering criteria.

## Difficulty
3. Black out a group of nets that must share space, such as every lane of a link or all TMDS lanes plus the clock,
   not one net. One blacked-out net leaves a cleared channel shaped like the answer, with finished sister lanes
   beside it as a pattern. [NANO-HDMI-1 and JETSON-PCIE-1 were single lanes: frontier models passed; the 4-lane
   X4 broke Fable]
4. Grade where the original design is tight: a narrow gap between vias or pads, a length-match budget across a
   layer change, spacing in a crowded channel. Requirements must pull against each other; if every check lands
   comfortably, there is no task. A check that every solution passes the same way, such as return-via distance when
   new vias are forbidden, tests nothing.
5. Limits come from the [EE added] rules, as written. Where no EE rule applies, use the standard figure or the
   design's own rule for that net class.
6. Hardness is checked before any solver money is spent, by the reviewer, not the author: a cheap baseline such as
   copying a sister lane's geometry must fail the grader. The author still builds only the starter and the original
   board (rule 1).
7. In the prompt everything that is mentioned in grader robustness should not be mentioned as much as possible without it being unfair. If a task fails, then we can make the task learnable based on the grader robustness hints. E.g. '- Sound differential signal integrity: keep P and N coupled and close in length, choose geometry appropriate for this stack-up, keep a continuous reference path, and provide a nearby return path at layer transitions.'. This is unnecessary information that reduces difficulty that a real engineer would know on their own. [EE added]

## Limits
8. Breakout zones: within 1.5 mm of a connector, BGA or IC pad that a target net must reach, spacing (rule 18) and
   impedance (rule 19) are not graded, because the pins' fixed pitch makes them impossible there. This is the only
   exemption; name each zone in the report.
9. Report margin as the distance to the limit (1 = far, 0 = at the limit), never value/limit, which reads a perfect
   value as 0. [NANO-HDMI-1]
10. Never borrow a threshold from another net class. [our 0.2 mm spacing came from USB/HDMI rules]
11. You must never relax an EE limit (the 0.1% skew limit or the impedance tiers of rule 38). If a limit looks
    impossible, say so in the report and keep it.

## Grader robustness
12. Count DRC errors against the starter's own DRC (refilled the same way), by violation type and affected items.
    New errors anywhere count, not only on target nets: a route can cut a GND pour into an island. [X4]
13. Read KiCad 9's DRC JSON keys as KiCad 9 writes them (`unconnected_items`, nested `items` with UUIDs); test the
    reader on a board with a known unconnected pad. [X4 read `unconnected`, so that check never fired]
14. Protect everything outside the target nets: compare the board's content (pads, footprints, stack-up, vias, arcs)
    with the starter after removing target copper and zone fill. Compare object by object, one board in memory at a
    time, never as one big text. [X4; whole-board text comparison is the suspected cause of Ergo's lost pods]
15. Measure along physical distance, not per drawn segment: sample impedance and coupling every fixed length so the
    result does not depend on how the copper was split into pieces. Exempt only the breakout zones of rule 8. [X4]
16. Run plane and reference checks on a freshly refilled board, and solve impedance against the same reference
    layers the plane check uses. [X4]
17. For differential pairs, check P to N spacing against the calculated geometry for meeting target impedance. [EE added]
18. Check signal-to-signal spacing for crosstalk: the edge-to-edge gap to any other signal is at least 2x the dielectric height to the reference plane. Signals closer than that are ok only if ground via stitching and ground plane lie between them. [EE added]
19. Impedance is calculated at each point checked along the route (outside the breakout zones of rule 8 and the fan-out zones of rule 28), using nominal geometry (ignore manufacturing effects such as etch and dielectric tolerance), by 2-D field solve of the board's stack-up, nominal values, no solder mask. It is graded with tiered limits per net: the share of checked length within 1 %, 5 % and 10 % of target, each at least the original's worst net (rule 38). [EE added; tiered by the user 12-13]
20. For references above and below signal routing, there should be no split planes or voids. There should be no other signal routing right above or below without shielding in between. [EE added]
21. For high speed signals, every via transition has a ground via beside it, ideally from the reference layer above to the reference layer below, placed as close to the signal via as the DRC rules allow. Check that it is there; set no distance limit for now (it can later be tuned to match impedance at the transition). [EE added]
22. For differential signals, keep intra-pair skew as low as possible: P and N lengths match to within 0.1% of the pair's length, where each side's length is its total routed length from pad to pad (track plus via barrel through the stack-up), compared over the whole pair, not per segment. For bus-like interfaces, match all the signals the same way. [EE added]
23. DO NOT include any explicit routing rules. Don't give routing hints and don't guide the agent in the prompt on how to keep the design SI/PI clean (see rule 7); the board's DRC limits may be given. State the facts of the job (interface, data rate, stack-up, what stays routed); don't say how to route it. [EE added]
24. Heights for the impedance field solve and for the 2h spacing rule are dielectric only: from the
    strip's face to the reference plane, the sum of the dielectric layers between the two copper layers. Never use
    top-of-copper to top-of-copper distances, which include the copper thickness. Check: the textbook geometry for
    the target impedance solves to the target.
25. A dielectric can be several sheets: KiCad lists each sheet's thickness, so add them all up. Check: the modelled
    stack-up adds up to the board's total thickness. [bug 2: two 0.12 mm prepreg sheets were read as one, the stack-up
    came to 1.36 mm instead of about 1.6 mm, and an 85 ohm In3 pair read 75 ohm]
26. Board integrity allows what the prompt and the rules allow: GND vias added beside signal vias (rule 21) must not
    fail it; removed or moved non-target copper still does. Check: the starter plus one added GND via passes
    integrity. [bug 3: one added GND via zeroed every lane]
27. Measure arcs along the arc (chords of at most 3 degrees), never as the straight line from start to end, in length, skew, spacing and coupling.
28. Exempt fan out impedance requirements to within 0.5 mm.
29. The blackout leaves no trace of the removed copper: after deleting the target nets' tracks and vias, refill every
    zone and save the starter, so no fill void, pour island or thermal marks where the removed copper was. Check by
    probing the original via sites: each must be inside the GND fill on every plane layer. [JETSON-ERG four-lane
    starter kept the gold's via holes in all GND fills; Fable read the old via sites from them]

## Sandbox
30. Write files by a path relative to the workspace; an absolute `/sandbox/workspace/...` path in a write tool lands
   in the wrong folder. [Ergo X4 reports]
31. Keep one scratch copy of a large design at a time, delete it after use, and check `du -sh /sandbox /tmp` before
   each grade. Exceeding the disk limit wipes the container. [Ergo X4 lost its pod]
32. Run grades one at a time, in the background (`nohup ... > log &`), and read the log.
33. Capture a grader's result before `eelib.Grader.finish()`, which exits the process.

## Solver prompt
34. Name each input file in one place only. [Ergo X4 named them twice]
35. Generate tables of nets, pads and parts from the design by code, not by hand.
36. No grading numbers in the prompt unless the task version states its criteria on purpose. The impedance tiers
    (rule 38) and the stack-up are always stated.

## Stack-up and impedance limits (the original is the answer key)
37. Recover the stack-up the original was built on. When the original measures off target, the board file's stack-up
    is usually not the fab's. (a) Read the designer's intent: the net class and design rules name the target and the
    width and gap per layer (e.g. `85Ohm-diff_PCIE`, inner 0.16/0.138 mm, outer 0.155/0.144 mm), and measure the
    original's actual widths and gaps. (b) Measure the original on the file's stack-up with the grader's field solver:
    per layer, the median and the share within 1/5/10 %; an offset shared by every pair of a layer is a stack-up
    mismatch, not a routing error. (c) For each routed layer, solve the dielectric thickness (and Er) that puts the
    original's nominal geometry on target (median within about 0.5 %); a stripline sees both sides, so one change
    moves its neighbour. (d) Snap to materials a fab stocks (name each prepreg or core, e.g. 1080, 2116, 3313, 7628 or
    a named low-Dk laminate, with its real pressed thickness and Er), re-centre, and keep the board thickness near the
    file's. Change only the stack-up, never the routing; write it into every board file and the prompt's stack-up
    table. [JETSON-ERG four lanes: the file's stack-up put the original at 97.5 ohm outer, 78.5 ohm on In3 against 85;
    the net class showed it was routed for 85]
38. Set the impedance tiers from the original on that stack-up: per net, the share of checked length within 1 %, 5 %
    and 10 % of target; each tier's minimum is the original's worst net, floored to 0.1 %. State the three tiers in
    the prompt. Report both measurements (before and after the stack-up) with numbers. [JETSON-ERG four lanes:
    93.8 / 98.2 / 98.7 %; pointwise 1 % was impossible for the original, whose own gap varies by 2.1 ohm]

## Reference planes and neighbouring layers
39. Wherever impedance is checked along the signal (rule 19), check at that same point that GND planes exist above
    and below the trace on the adjacent copper layers (for a trace on an outer layer, the plane below). A checked
    point without them fails. [user added 12-23]
40. No signal may overlap another signal on an adjacent layer: check along the whole route that no other net's track
    runs directly over or under the target nets' copper on the next copper layer. Count every net except GND, power
    tracks included, and never skip a net because of its name: VSYNC_CAM2_3V3 is a signal. [user added 12-23, 12-24]
