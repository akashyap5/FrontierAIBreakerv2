# Authoring rules for model-written tasks (one page)

General rules for any model that authors a task from a real design (blackout + grader). Each comes from a real miss;
the run that taught it is in brackets. Put this page, not long guides, into an author's workspace.

## Scope
1. The job is: black out a part of a real design, write the solver's prompt, write a grader. No gold has to pass. The
   blacked-out starter must fail, and the grader is run once on the original routing as a calibration report: each
   check's value, no pass required; a failure on anything other than the [EE added] limits means a grader bug.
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
11. You must never relax an EE limit (the 0.1% skew limit or the 1% nominal impedance error limit). If a limit looks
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
19. Impedance calculated at each point checked along the route (outside the breakout zones of rule 8) is within 1% of target, using nominal geometry (ignore manufacturing effects such as etch and dielectric tolerance). Impedance is computed by 2-D field solve of the board's stack-up, nominal values, no solder mask. [EE added]
20. For references above and below signal routing, there should be no split planes or voids. There should be no other signal routing right above or below without shielding in between. [EE added]
21. For high speed signals, every via transition has a ground via beside it, ideally from the reference layer above to the reference layer below, placed as close to the signal via as the DRC rules allow. Check that it is there; set no distance limit for now (it can later be tuned to match impedance at the transition). [EE added]
22. For differential signals, keep intra-pair skew as low as possible: P and N lengths match to within 0.1% of the pair's length, where each side's length is its total routed length from pad to pad (track plus via barrel through the stack-up), compared over the whole pair, not per segment. For bus-like interfaces, match all the signals the same way. [EE added]
23. DO NOT include any explicit routing rules. Don't give routing hints and don't guide the agent in the prompt on how to keep the design SI/PI clean (see rule 7); the board's DRC limits may be given. State the facts of the job (interface, data rate, stack-up, what stays routed); don't say how to route it. [EE added]

## Sandbox
24. Write files by a path relative to the workspace; an absolute `/sandbox/workspace/...` path in a write tool lands
   in the wrong folder. [Ergo X4 reports]
25. Keep one scratch copy of a large design at a time, delete it after use, and check `du -sh /sandbox /tmp` before
   each grade. Exceeding the disk limit wipes the container. [Ergo X4 lost its pod]
26. Run grades one at a time, in the background (`nohup ... > log &`), and read the log.
27. Capture a grader's result before `eelib.Grader.finish()`, which exits the process.

## Solver prompt
28. Name each input file in one place only. [Ergo X4 named them twice]
29. Generate tables of nets, pads and parts from the design by code, not by hand.
30. No grading numbers in the prompt unless the task version states its criteria on purpose.
