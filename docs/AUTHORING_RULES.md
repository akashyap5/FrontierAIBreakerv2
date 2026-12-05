# Authoring rules for model-written tasks (one page)

General rules for any model that authors a task from a real design (blackout + grader). Each comes from a real miss;
the run that taught it is in brackets. Put this page, not long guides, into an author's workspace.

## Scope
1. The job is: black out a part of a real design, write the solver's prompt, write a grader. Gold (the original
   design) must pass, the blacked-out starter must fail, the harness's stage-1 gate must pass. Nothing else: no
   broken variants, mutations, alternate routes or new checks. [Ergo JETSON-PCIE-1 spent its last turns on variants]
2. The grader must accept any valid solution, not only gold: check the engineering criteria, never gold's geometry.

## Difficulty (why NANO-HDMI-1 was easy: Astra passed it in 68 replies, $3.55)
3. Black out a group of nets that must share space, such as every lane of a link or all TMDS lanes plus the clock,
   not one net. One blacked-out net leaves a cleared channel shaped like the answer, with finished sister lanes
   beside it as a pattern. [NANO-HDMI-1 and JETSON-PCIE-1 were single lanes: frontier models passed; the 4-lane
   X4 broke Fable]
4. Grade where the original design is tight: a narrow gap between vias or pads, a length-match budget across a
   layer change, impedance in a squeezed breakout. Requirements must pull against each other; if every check
   lands comfortably, there is no task. A check that every solution passes the same way, such as return-via
   distance when new vias are forbidden, tests nothing.
5. Take limits from the standard, one-sided, then confirm gold passes. Do not loosen a limit until gold passes.
   Where the original design is off-standard (Nano In3 really is about 73 ohm for a 100 ohm interface), exempt that
   stretch by name and say why. [NANO-HDMI-1 impedance +/- 35 ohm]
6. Hardness is checked before any solver money is spent, by the reviewer, not the author: a cheap baseline such as
   copying a sister lane's geometry must fail the grader. The author still builds only gold and the starter (rule 1).

## Limits
7. Every limit is one-sided: a maximum or a minimum, never a window like `[0, 0.10]`. A window reads a perfect value
   as zero margin and the stage-1 gate rejects gold. [Ergo X4 skew]
8. Use the standard figure where one exists (e.g. 85 ohm +/- 15 %, skew 5 mil = 0.127 mm) or the design's own rule
   for that net class. Never borrow a threshold from another class. [our 0.2 mm spacing from USB/HDMI rules]
9. Never set a limit within 10 % of gold's value: a different correct design must have room. [Ergo X4 return via
   1.30 vs gold 1.245; M.2 coupling 0.80 vs 0.87 failed Fable and Neon]
10. If gold fails a limit, suspect your own measurement first and fix it. Widen only with a written reason.
   [Ergo X4 read one dielectric sublayer of two, got 69.8 ohm for a 78 ohm pair, then widened the band to 65-115;
   Ergo NANO-HDMI-1 read 73 ohm for gold's In3 stripline and widened to 100 +/- 35 ohm, so the check tests nothing]
11. A section that is hard to route (ESD array, connector breakout) gets the same standard limits as the rest, not
   limits loosened to wherever gold happens to sit. If gold cannot meet the standard there, say so in the report
   and exempt that stretch by name and length. [NANO-HDMI-1: ESD-section skew 0.18 and coupling 0.40 vs 0.10/0.80]
12. Report margin as the distance to the limit (1 = far, 0 = at the limit), never value/limit, which reads a perfect
   value as 0. [NANO-HDMI-1]

## Grader robustness (Astra's review of DeepSeek Flash's X4 grader)
13. Count DRC errors against the starter's own DRC (refilled the same way), by violation type and affected items.
    New errors anywhere count, not only on target nets: a route can cut a GND pour into an island. [X4]
14. Read KiCad 9's DRC JSON keys as KiCad 9 writes them (`unconnected_items`, nested `items` with UUIDs); test the
    reader on a board with a known unconnected pad. [X4 read `unconnected`, so that check never fired]
15. Protect everything outside the target nets: compare the board's full content (pads, footprints, stack-up, vias,
    arcs) with the starter after removing target copper and zone fill, not a hand-picked inventory. [X4]
16. Measure along physical distance, not per drawn segment: sample impedance and coupling every fixed length so the
    result does not depend on how the copper was split into pieces. Exempt only short connector escapes, by name. [X4]
17. Run plane and reference checks on a freshly refilled board, and solve impedance against the same reference
    layers the plane check uses. [X4]
18. In the solver prompt, name what stays routed; "other lanes remain routed" was wrong once every lane was
    removed. State hard limits a solver cannot guess (e.g. a connector-escape length cap). [X4]

## Sandbox
19. Write files by a path relative to the workspace; an absolute `/sandbox/workspace/...` path in a write tool lands
   in the wrong folder. [Ergo X4 reports]
20. Keep one scratch copy of a large design at a time, delete it after use, and check `du -sh /sandbox /tmp` before
   each grade. Exceeding the disk limit wipes the container. [Ergo X4 lost its pod]
21. Run grades one at a time, in the background (`nohup ... > log &`), and read the log. Commands die after 300 s;
   parallel grades exhaust 2 CPUs / 2 GB. [Ergo JETSON-PCIE-1 parallel grading crawled; GLM X4 container crashed, likely memory]
22. Capture a grader's result before `eelib.Grader.finish()`, which exits the process.

## Solver prompt
23. Name each input file in one place only. [Ergo X4 named them twice]
24. Generate tables of nets, pads and parts from the design by code, not by hand.
25. No grading numbers in the prompt unless the task version states its criteria on purpose.

## Edit jobs (Ergo's first JETSON-PCIE-1 grader fix: $3, 141 replies, 1 of 4 fixes complete)
26. One fix at a time, finished end to end (code changed, call site switched, gold regraded, one `## Fixes` entry
    written) before the next. Ergo wrote a copper-length function and never switched the skew check to it, then ran
    out of budget before writing any report.
27. A limit without a source is replaced by a cited figure (document, section, value) or the check is removed. It is
    never replaced by another number from "this design's own practice" without the measurements written down. Ergo
    tightened the unsourced 0.90 mm return-via limit to 0.75 mm and claimed a census it never wrote.
28. A fix to a name or number in the prompt is made in the code that generates the prompt, then checked in the
    regenerated prompt. Ergo fixed C18 -> C17 in the grader only; the prompt still said C18.

## Order of work (12-04: Ergo finished CM4-CSI1-D0 for $3.48 but spent the full $7 on KINTEX-PCIE-TX0 and KRIA-USB3-TX)
29. Write `build.py` and the solver prompt for the new board first, build gold and the starter, and only then adapt
    the grader. On Kintex and Kria Ergo spent every turn investigating grader details (via-in-pad connectivity,
    plane lookup, hub escape skew) and handed in the previous task's build script, prompt and reports unchanged.
30. A board the prior code was not written for (a KiCad 6 file saved by KiCad 9, via-in-pad BGA fan-out, a 60 MB
    8-layer board) costs several times more than a near copy of the prior board. Budget it so, or pick a board like
    the prior one.

## Cost and hardness (12-04: five Ergo tasks laddered; round-2 brief cut authoring from $7 to $0.40)
31. Read each file whole, once, and chain commands: earlier outputs stay in context. With full output and this brief
    Ergo authored KINTEX-PCIE-TX0 in 37 turns for $0.35 and KRIA-USB3-TX in 36 turns for $0.40; the same tasks cost
    $7 and 210+ turns of `sed -n` slices and re-reads before.
32. One short lane on one layer is near the challenger's level: Astra passed CM4 and Kintex in 30-37 turns and Kimi
    passed Kintex on one of two attempts. The tasks that held (NANO-HDMI-1, JETSON-PCIE-1) make several constraints
    hold at once along a longer path: layer changes with their return path, AC caps in the pair, skew and coupling
    per segment, a reference plane under every segment. Kimi's and Muse's recorded fails were reference plane, new
    DRC errors, skew and coupled fraction. Choose a target from the real design that carries those constraints.
33. Write limits as ratios where the solver may choose a different width: a pair is coupled when its edge gap is at
    most 2x the mean trace width, not within a fixed centre spacing (a fixed 0.50 mm failed Astra's correct 85 ohm
    Kintex pair). Use the cited figure itself: 5 mil is 0.127 mm, not 0.10.
34. `build.py` writes the starter and gold to `$PCB_TASK_OUT` and nowhere else (Kria's wrote to /sandbox/scratch),
    and grading copies go under `/sandbox/scratch`, not `/tmp` (1 GiB; CM4's authoring pod was evicted there).
