# CYNTHION-LEARN-1: lever analysis

## What changed
Only one authored version is present: R0, a new task, so there is no measured before/after for this design. Kimi ran it three times (R0-A1/A2/A3), not three task versions. R0 applied **E5 only**: FPGA escapes/launch vias and resistor approaches were retained (6 D+ and 15 D- fixed objects; 5.83045/5.81479 mm of fixed copper), with the roughly 16 mm middle removed. Limits and hidden engineering review were unchanged; gold passed and the starter failed. No E1-E4/E6 change was made. The only comparison available is with Kintex round 1 (**E3+E4**, 0/3 -> 1/3), a different design with two levers applied together.

For later rounds I would name **E7, connectivity-first closure**: require one continuous chain per net, length/skew including fixed copper, and final refilled-DRC/integrity checks before submission. This is a prompt requirement, not a supplied checker or verdict.

## Failures after the change
There is no version-to-version disappearance to report. Within R0:
- **A1** was a near miss: coupled fraction 0.296 (min 0.8), skew 2.42282 mm (max 0.127), and three clearance errors. Connectivity, return vias, reference plane and impedance passed.
- **A2 and A3 shared the terminal-topology failure**: D- became a degree-4 junction (at `(153.7730,84.9744)` and `(153.7730,85.0000)` respectively), pair geometry was unmeasurable, and `drc_unconnected` was 1. This is the clearest recurring failure across attempts.
- **A2** additionally failed D+ length (38.6432 mm, max 35), both return-via checks (4.425/3.251 mm, max 2.5), D+ reference plane (0.3013 mm, max 0.25), and nine new DRC errors including a DATA4 short; it stopped at the turn limit.
- **A3** additionally had eight new DRC errors, including a D+/D- crossing. Its length/via checks are not evidence of success: geometry was not measurable after the branch.

## Hypothesis
E5 removed end-of-route decisions but left an obstacle-dense, roughly 16 mm B.Cu job with J3 pads, power pours, via antipads, an awkward fixed D- join and hidden criteria. Kimi substituted tooling for closure: A1 spent turns 8-14 on an impedance solver; A2 spent turns 22-51 changing layers/vias; A3 spent turns 23-36 on A* (often `no path`). All then used local DRC edits without reliably checking topology, coupling and total length. Kintex E3+E4 supplied both criteria and board facts. E5-only may therefore be insufficient here, but this is **correlation from one Cynthion version and three attempts (plus one different Kintex row), not cause**.

## Lessons for a new learnable task
- **Expected failure modes:** P/N crossings, shorts, clearance slivers and terminal branches; uncoupled detours; skew/length mismatch (and disagreement with the grader); new vias without nearby GND returns; reference-plane gaps; stale-zone/refill confusion; submitting on "zero unconnected" alone.
- **Turns:** first connectivity took only 5 turns (A3), 10 (A2), and about 15-16 (A1). A verified one-lane solution took longer than the 66-reply limit in all three. Budget roughly 60-80 replies and $3-4 per attempt, with 10-20 replies reserved for final topology, refilled-DRC, length and integrity checks. Astra's 33-turn pass is not a Kimi estimate.
- **Levers to try first:** retain E5's fixed ends and add E7. If still 0/3, try E4 (name open endpoints, reference plane, keep-outs and return vias) or E3 (state criteria and measurement definitions), one named change at a time; then E1 (a genuinely shorter/easier route). Use E6 only with the loosest cited standard figure, never fitted to Kimi. Do not harden this 0/3 task.
- **For a different design:** keep one short lane/main layer, fixed launches near GND, no new GND vias, and interacting constraints. Confirm gold/starter controls and that a naive or sister-lane copy fails. Require serial grades and final checks of the actual deliverable, including fixed-copper and non-target integrity.