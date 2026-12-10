# Kimi K3.1 Pro: learnable-task strategies (authoring notes + what makes a task learnable + round log)

Started 2026-12-08. One file, given whole to the task author (Ergo 1.0) each round and updated after each round.

## Goal and measurement
- **Learnable** = Kimi K3.1 Pro passes 1 or 2 of 3 attempts. 0/3 = too hard (ease it), 3/3 = too easy (harden it).
  For RL a 2/3 task teaches as much as a 1/3 task: the attempts disagree, which is what produces a learning signal.
- Learnable (user, 12-08): 1-2 of 3, or 1-3 of 5. One pass and two fails is enough: no confirmation runs.
- Three attempts are a loose measure (a 90 % or 10 % task still shows 1-2 of 3 about 27 % of the time); accepted
  to save budget.
- Kimi's run settings are part of the task definition and never change between rounds: OpenRouter
  `moonshotai/kimi-k3.1-pro`, reasoning high, at most 150 replies (rounds up to 12-08 Kintex round 1; new tasks: 
  2x Astra's replies, about 80), $8.25 per attempt at list price, 3 h, our
  harness (solver output limits: newest 10 turns in full, 6,000 / 2,500 characters of stdout / stderr), hosts
  moonshotai/mxfp4, then nebius/fp4, then baseten/fp8.
- Before any easing, Kimi runs 3 times on the unchanged task (round 0): it may already be learnable.
- Infra stops (pod 503, eviction) are void, not fails: rerun the attempt. A budget or turn-limit stop is a fail.

## Rules for the author in this job
- Start from the real design: gold is the original copper, unchanged, and passes every check; the blacked-out
  starter fails. You may edit the existing task, or build a new, similar task from the same open design.
- Every limit stays one-sided and sourced (authoring notes, rules 5-12). To ease a limit, use the loosest figure a
  cited standard for that interface allows, with the citation. Never fit a number to Kimi's route.
- It stays an engineering task: the solver must still route the target nets. Never give the solver the grader, a
  checker that computes the verdict, or gold's coordinates.
- **One lever per round** (user, 12-08). Change one lever, aimed at specific failures in Kimi's attempts, so the
  lever history can tell which lever moved the pass rate. Kintex round 1 (E3 + E4) and Cynthion round 1 (E5 + E7)
  each changed two at once, and their results cannot be split between them.
- The lever history is correlation, not cause: one task and three attempts per row, often two levers at once.
  Treat a "worked" row as a hypothesis worth trying, not a rule.
- You may invent a new lever. Give it the next free id (E7, E8, ...), a one-line definition, and list it under
  `## Levers` in LEARNABLE_STRATEGY.md so it enters the lever history.
- A changed setting of an existing lever is a sub-version: E5.1, E5.2, ... Levers are not tied to a board: define the setting in board-independent terms (for example the share of the target route left blacked out, or the number of layer changes), never in this board's millimetres or net names. The board-specific numbers belong in `## Strategy` and `## Changes`. Give it the next free sub-number and a one-line definition under `## Levers`; the original lever keeps its id and definition.
- E5 settings by share of the target route blacked out: E5 about two thirds, E5.1 about a third, E5.2 about half. Before naming a new sub-version, compute the share and reuse the existing name when it matches; a new number only for a share no sub-version has. So far: E5.1 gave 3/3 (BUTTERSTICK-LEARN-1 r0) and, with E7, 4/5 (CYNTHION-LEARN-1 r1); E5.2 gave 1/3 (CYNTHION-LEARN-1 r2).
- Return the strategy you used in `pcb_task/LEARNABLE_STRATEGY.md` (format below). It is copied into the round log.

### LEARNABLE_STRATEGY.md format
```
## Levers
Ids used (E1-E6 or new ones), each new one with a one-line definition.
## Strategy
One line naming the strategy (e.g. "shorter route on one layer + reference plane named in the prompt").
## Choice
Edited the existing task / built a new task from the same design (which nets, and why).
## Changes
1. What changed. Kimi failure it targets (check name, and the trace turn where it went wrong). Why the task should
   now be passable. What still makes it a real task.
## Gold and starter
Gold: passed (key values and margins). Starter: failed.
## Expected Kimi pass rate and why
## Next step if it comes out 0/3 or 3/3
```

## What makes a task learnable for Kimi (update after every round: mark each line tried / worked / did not work)
Evidence before round 1 (Ergo's eight tasks, solver runs since 12-01):
- Kimi passed 1 of 2 on KINTEX-PCIE-TX0 (one short lane, one layer; the pass took 33 turns and $0.55; the fail
  missed only the reference-plane check). It failed every attempt on the other Ergo tasks (1 pass in 8 overall).
- Kimi's recorded failure modes: traces of one pair overlapping or shorted (CM4-CSI1-D0: edge gap -0.15 mm, 39 new
  DRC errors including shorts); length skew (CM4: 0.357 vs 0.127 mm); a segment off its reference plane (KINTEX,
  CM4, CYNTHION-USBC-TARGET); new DRC errors and track crossings (CYNTHION-SLOT-1 48, CM4-NVME-RX0 3 crossings);
  incomplete or looped connectivity (CYNTHION, JETSON-PCIE-1 at the cost cap); long tasks run out of turns
  (NANO-HDMI-1 at 242 turns).
- Candidate easing levers (E3 + E4 tried on KINTEX round 1: worked, 1/3; the rest untried):
  - E1 Shorter route, fewer layer changes (authoring note 32: one short lane on one layer is near Kimi's level).
  - E2 Leave a sister lane routed as a pattern (note 3: that is what made single-lane tasks easy for frontier models).
  - E3 State the review criteria in the prompt instead of hiding them (JETSON-PCIE-1 has both versions; frontier
    models matched length when told and missed it when not).
  - E4 Name facts a solver must otherwise dig out of a 30 MB board: the reference plane layer under the route, the
    keep-outs, the via and pad positions at each end.
  - E5 Partial blackout: keep the escapes and vias at both ends, black out only the middle of the route.
    **Preferred easing lever from round 2 on (user, 12-08): restore part of the original routing** instead
    of stating the criteria (E3) or writing a construction recipe (E4). Why: the task stays the same kind of
    task (the review stays hidden, the solver still has to find what an engineer would check), difficulty
    moves in small steps (escapes + vias, then also the capacitor or connector approaches, then half the
    channel), and it removes exactly the end-of-route decisions Kimi gets wrong (second layer changes away
    from GND vias, coupling lost in the ball-pitch escape, length overshoot from jogs). Use E3/E4 only if
    restoring routing is not enough. Risks to handle:
    - Kept copper is a template: it shows gold's width and spacing, and the gap it leaves is shaped like
      the answer (authoring note 3). Keep only the ends; the blacked-out stretch must still be a real route.
    - The grader treats kept copper consistently: length and skew include it, the board-integrity check
      treats it as fixed, and the prompt tells the solver it is fixed and must not be moved.
    - Gold still passes, and the starter (kept ends, missing middle) still fails.
    - "Add back components" means routing (tracks, vias). Footprints such as the AC capacitors and the
      connector are never removed, so there is nothing to add back there.
    - On a 30 MB board (CM4) restoring routing also shortens the job, which is where Kimi spends $5-8 per
      attempt re-reading the board.
  - E5.1 (Ergo) E5 with about a third of the target route blacked out (E5 itself left about two thirds): keep the
    escapes, launch vias and complete approaches at both ends, so the missing middle is short and end-aligned.
    First used on CYNTHION-LEARN-1 r1 (8.3 of 23.6 mm per net).
  - E5.2 (Ergo) E5 with about half of the target route blacked out, between E5 and E5.1. First used on
    CYNTHION-LEARN-1 r2 (11.9 of 23.6 mm per net).
  - E7 (Ergo, Cynthion r1) Connectivity-first closure: the prompt asks for one continuous chain per net, joined only
    at the open ends, and a final self-audit of connectivity, length and skew including fixed copper, and refilled
    DRC before handing in. No checker or verdict is supplied.
  - E6 Use the loosest cited standard figure for a limit Kimi misses (e.g. a skew allowance from the interface's own
    specification instead of a generic 5 mil).
- Hardening levers if a task comes out 3/3: the reverse of the above, or a second pair routed at the same time.

## Lever history (one row per measured version; correlation, not cause)
| Date | Task (design) | Levers applied | New lever? | Kimi before -> after | Result | Note |
|---|---|---|---|---|---|---|
| 12-08 | KINTEX-PCIE-TX0 (Kintex-7 FPGA board, one PCIe TX lane) | E3 + E4 | no | 0/3 -> 1/3 (150-reply limit) | learnable | Both levers in one round, so their effects cannot be separated. The fails after easing were near misses again (impedance 32.5 vs 30 ohm; 0.34 mm off plane plus 5 clearance slivers). |
| 12-08 | CYNTHION-LEARN-1 (Cynthion, FS monitor pair; new task) | E5 | no | - -> 0/3 (66-reply limit = 2x Astra) | too hard | Fixed ends did not prevent far misses (branches, crossings, a short); most turns went into self-built impedance solvers. |
| 12-08 | CYNTHION-LEARN-1 r1 (Cynthion) | E5.1 + E7 | E5.1, E7 (Ergo) | 0/3 -> 2/3, then 4/5 | **fail: overshot, too easy at 5** | Two levers at once; the 0/3 -> 4/5 jump says the step was too big. Next: a sub-version between E5 and E5.1 (a gap of about 10-12 mm). |
| 12-09 | BUTTERSTICK-LEARN-1 r0 | **E5.1** (relabelled 12-09: 11.6 of 30.85 mm per leg = 38% blacked out, E5.1's setting; Ergo called it E5.2 before the board-independent rule): E5 partial blackout with an intermediate missing stretch — keep the original escapes, both launch vias and the complete connector approaches, and black out only the middle, about 11.6 mm of gold copper per leg (between E5's 16.2 mm and E5.1's 8.3 mm on Cynthion). The review s | see Levers | new -> 3/3 | too easy | night loop, automatic row |
| 12-09 | CYNTHION-LEARN-1 r2 | E5.2 (new sub-version of E5): partial blackout with an intermediate-length missing middle, between E5 (16.23 mm per leg) and E5.1 (8.30 mm per leg), keeping the escapes, launch vias and part of the resistor approaches at both ends. E7 is unchanged; no limit, criterion or checker changes. | see Levers | 4/5 -> 1/3 | learnable | night loop, automatic row |
| 12-09 | BUTTERSTICK-LEARN-1 r1 | E5.4 (new sub-version of E5): partial blackout with about half of the target route's copper blacked out, between E5 (about two thirds) and E5.2 (about two fifths): keep the original escapes, launch vias, short FPGA-end bends, connector vias and most of the connector approaches, but move the connecto | see Levers | 3/3 -> 4/5 | too easy | night loop, automatic row |
| 12-09 | BUTTERSTICK-LEARN-1 r2 | E5.3 (relabelled from Ergo's "E5.5": about 55-60% of the route blacked out, a new share between E5.2 about half and E5 about two thirds): connector-side fixed/removable boundary moved downstream; no limit, criterion or checker changes. | see Levers | 4/5 -> 2/3 | **2/3, stopped by the user** before a 4th attempt | The one fail was min_edge_gap_rx0 0.0952 vs 0.10 mm (5 um short): a near miss, not a clear fail. |

## Round log
| Round | Task | Strategy (from the author's report) | Author $ / turns | Kimi passes / 3 ($ per attempt) | Kimi's failing checks | Verdict | Lesson |
|---|---|---|---|---|---|---|---|
| 0 (12-08) | KINTEX-PCIE-TX0 unchanged (one PCIe TX lane, Kintex FPGA board) | none (baseline) | - | **0/3** ($1.21, $2.53, $3.73; 68-92 replies, all handed in) | 1: coupled fraction 0.49 (min 0.80). 2: coupled 0.76, skew 0.307 (max 0.127 mm), B.Cu diff impedance error 39 ohm (max 30). 3: length 35.6 mm on both legs (max 35.0), return-via distance 3.8 / 4.3 mm (max 2.5) | too hard (12-04 harness gave 1/2) | Three different near misses; no check failed twice except coupled fraction (2 of 3). |
| 1 (12-08) | KINTEX-PCIE-TX0-L1 (Ergo edit) | E3 + E4: every limit stated in the prompt, plus pad coordinates, reference plane, nearby GND vias and a construction recipe; limits unchanged | $0.63 / 46 | **1/3** (pass $1.39 at 45 replies; fails $1.03 at 38 and $2.67 at 82). Two first-run attempts were void (worker pods crashed under memory pressure) and were rerun | fail 1: B.Cu diff impedance error 32.5 ohm (max 30). fail 2: TX0_N 0.34 mm off its reference plane (max 0.25), 5 new DRC errors (clearance 0.122 vs 0.127 mm) | **learnable** (keep; confirm with 3 more runs, keep if 2-4 of 6) | Stating the criteria and the board facts moved Kimi from three different near misses to 1/3, cheaply ($0.63 of authoring). The task is now a follow-the-stated-spec task: the review is no longer hidden. |
| 0 (12-08) | CM4-CSI1-D0 unchanged (one CSI-2 lane on the CM4 baseboard, 32 MB board) | none (baseline) | - | **0/2 graded** ($7.83 handed in at 152 replies; $5.57 at the 150-reply limit); attempt 3 stopped by the user at 75 replies ($4.46), workspace saved | 1: coupled 0.35 (min 0.80), P/N overlap (edge gap -0.148), In2.Cu diff impedance error 45 ohm (max 35), 23 new DRC errors. 2: length 76 mm (max 50), coupled 0.29, overlap, skew 0.32 mm, 8 new DRC errors | far too hard | Not near misses: overlapping pairs and long detours. Each attempt costs $5-8 here, because Kimi keeps re-reading the 32 MB board. |
| 0 (12-08) | CYNTHION-LEARN-1 (new, Ergo; Cynthion FPGA full-speed monitor pair TARGET_FS_MONITOR_D+/-, ~16 mm middle stretch) | E5 only: fixed FPGA escapes, launch vias and resistor approaches kept; review hidden | $1.37 / 75 | **0/3** at 66 replies (2x Astra's 33): $3.34, $3.37, $3.46. Attempt 1 hung at turn 12 (worker crash) and all three were resumed from checkpoints | 1: coupled 0.296 (min 0.80), skew 2.42 mm (max 0.127), 3 clearance errors. 2 (turn limit): D+ 38.6 mm (max 35), D- branched (degree-4 junction near (153.77, 84.97)), return vias 4.4 / 3.3 mm, off plane 0.30 mm, 9 new DRC incl. a short. 3: D- branched at the same spot, 8 new DRC incl. crossings | too hard | Far misses, unlike Kintex. Astra passed in 33 turns / 8 min; Kimi spent 36-50 of ~60 minutes per attempt on long commands (own impedance field solvers, route searches). Attempts 2-3 were rebuilt by replay on resume, which can differ slightly from the original boards. |
| 1 (12-08) | CYNTHION-LEARN-1 r1 (Ergo edit, from summaries only) | E5 extended (gap 16.2 -> 8.3 mm per leg, ends aligned) + E7 (new, Ergo: join only at open ends, final self-audit) | $0.35 / 27 | **2/3, then 4/5 with two extra attempts** at 66 replies (passes: 19 replies $0.36 / 7 min, and 48 replies $1.13 after a resume at turn 36 when OpenRouter credits ran out; fail: 68 replies $1.18; extra attempts: pass 41 replies $1.76, pass 32 replies $0.56, both by regrade after the harness grader printed no result) | fail: removed a non-target GND via (board integrity), edge gap 0.0994 (min 0.10), skew 1.48 mm, return via 3.3 mm, off plane 0.455 mm, 5 new DRC | **learnable at 3 attempts, too easy at 5 (4/5)**; harden slightly next (e.g. gap 10-12 mm) | From 0/3 far misses to 2/3 in one Ergo round ($0.35). Two levers at once, so not separable; the shorter, aligned gap is the likelier cause. Attempts cost $0.36-1.18, against $3.3-3.5 on round 0. |
| r0 (night) | BUTTERSTICK-LEARN-1 | **E5.1** (relabelled 12-09: 11.6 of 30.85 mm per leg = 38% blacked out, E5.1's setting; Ergo called it E5.2 before the board-independent rule): E5 partial blackout with an intermediate missing stretch — keep the original escapes, both launch vias and the complete connector approaches, and black out only the middle, about 11.6 mm of gold copper per leg (between E5's 16.2 mm and E5.1's 8.3 mm on Cynthion). The review s | $1.38 / 85 | **3/3** at 80 turns (run 20261209-011309-train) | - | too easy | night loop, automatic row |
| r2 (night) | CYNTHION-LEARN-1 | E5.2 (new sub-version of E5): partial blackout with an intermediate-length missing middle, between E5 (16.23 mm per leg) and E5.1 (8.30 mm per leg), keeping the escapes, launch vias and part of the resistor approaches at both ends. E7 is unchanged; no limit, criterion or checker changes. | $0.21 / 20 | **1/3** at 66 turns (run 20261209-005516-train) | min_edge_gap_fs, drc_new_errors, drc_new_detail; coupled_fraction_fs, skew_fs, drc_new_errors, drc_new_detail | learnable | night loop, automatic row |
| r1 (night) | BUTTERSTICK-LEARN-1 | E5.4 (new sub-version of E5): partial blackout with about half of the target route's copper blacked out, between E5 (about two thirds) and E5.2 (about two fifths): keep the original escapes, launch vias, short FPGA-end bends, connector vias and most of the connector approaches, but move the connecto | $0.96 / 56 | **4/5** at 80 turns (run 20261209-031522-train+20261209-050755-train+20261209-061922-train+20261209-071823-train) | min_edge_gap_rx0 | too easy | night loop, automatic row |
| r2 (12-09) | BUTTERSTICK-LEARN-1 | E5.3 (relabelled from Ergo's "E5.5": about 55-60% of the route blacked out, a new share between E5.2 about half and E5 about two thirds): connector-side fixed/removable boundary moved downstream; no limit, criterion or checker changes. | $0.36 / 23 | **2/3** at 80 turns (runs 20261209-083102-train + 20261209-093107-train): pass 61 turns $1.34; fail 79 turns $2.15; pass 79 turns $2.03. Fable high also passed (16 turns, $3.16) | min_edge_gap_rx0 0.0952 (min 0.10) | 2/3: needs a 4th attempt to settle; user stopped here 12-09 10:30 | Ergo's harden step from 4/5 landed at 2/3; the single fail is 5 um from passing, so this version is likely too easy. |

## Author strategy reports (each round's LEARNABLE_STRATEGY.md, verbatim)

### BUTTERSTICK-LEARN-1 round 2 (Ergo, run 20261209-082149-train, 23 turns, $0.36; night loop)
# BUTTERSTICK-LEARN-1 round 2

## Levers
**E5.5** (new sub-version of E5): partial blackout with about 55-60% of the
target route's copper blacked out, between E5.2 (about half) and E5 (about two
thirds): keep the original escapes, launch vias, short FPGA-end bends,
connector vias, outer connector approaches and complete long approach
straights, but remove the connector-side diagonal/tuning approaches as well as
the middle channel. The review stays hidden; no E3/E4/E6/E7 text, criterion,
limit or checker change.

## Strategy
One short SYZYGY2 RX0 lane on one inner layer with the original launches and
long connector approaches fixed, but about 59% of the gold copper left to
reconstruct through the diagonal/tuning region and middle channel.

## Choice
Edited the existing task on the same `/SYZYGY2.RX0_P` (U4.Y5 to J5.5) and
`/SYZYGY2.RX0_N` (U4.Y6 to J5.7) pair. The current E5.2 setting passed 4 of 5
attempts, so this is a one-lever hardening of that task. Keeping the same pair
and the same checks lets the next pass rate be credited to the E5.5 blackout
setting alone.

## Changes
1. (E5.5) Moved the connector-side fixed/removable boundary downstream:
   retained the original J5 vias, outer approaches and the complete 5.700 mm
   In5.Cu approach straights, but removed the diagonal/tuning approach objects
   between the old boundary and those straights. The U4 escapes, launch vias
   and short FPGA-end bends remain fixed. The missing gold middle grew from
   14.95861/14.44486 mm to 16.46515/16.05093 mm per leg (P/N), 59.3%/57.8%
   of planar gold copper (about 59% overall); fixed copper became 14.38487/
   14.79908 mm including via barrels. Fixed/removed object counts became 13/35
   (P) and 13/33 (N). The new connector-side open ends are same-layer
   In5.Cu endpoints at the starts of the fixed long straights, with about
   11.92 mm straight separation from the FPGA-side open ends and 0.25 mm
   pair pitch.
   - Targets R1-A1's turns 50-80: its first clean candidate still had two GND
     via conflicts, the clean route appeared only at turn 78, and exact length
     compensation followed at turn 80. The new gap removes the supplied
     connector-side fan-in, so closure and compensation must be earned over a
     longer, less template-like stretch.
   - Targets R1-A2's turns 63-68: it traded pitch down to a 0.0966 mm edge gap
     while checking only the 0.0889 mm DRC clearance, failing the hidden
     0.10 mm floor. Removing more of the original tight approach geometry
     makes spacing and coupling a larger independent design decision; the
     fixed-end template no longer carries the solver through that region.
   - Targets R1b-A1's turns 39-41 corner correction and R1d-A1's turns 43-72
     connector-exit skew compensation: the new connector-side open ends are at
     the starts of the long straights, before the tuning/diagonal region, so a
     copied corner pattern or late local compensation is less sufficient.
   - What still makes it a real task: both pads must be joined by one
     unbranched chain per net; the solver must reconstruct about 16 mm of
     coupled, length-matched In5.Cu routing per leg through the real obstacle
     field, with the same hidden coupling, spacing, impedance, reference,
     aggressor and DRC review. Kept copper is fixed and counts in every
     measurement. Gold is unchanged; no limit, criterion, board-fact table,
     construction recipe or closure-audit instruction is added.

## Gold and starter
Fresh controls from the final code are in `control_grades.json`.
- Gold: passed all 30 checks with the same values as round 1. Length 30.85002
  mm per leg (limit 35.0), coupled fraction 0.990194 (min 0.80), minimum
  coupled edge gap 0.150 mm (min 0.10), skew 0.00000114 mm (max 0.127),
  return-via worst 0.7280/0.6727 mm (max 2.5), reference gap 0.0 mm (max
  0.12), In5.Cu differential impedance 92.0463 ohm (error 7.9537, max 35),
  aggressor close runs 1.7655/1.7150 mm (max 3.0), zero new DRC and zero
  unconnected.
- Starter: failed 5 of 15 checks (15 check rows total, no errors). Fixed-end
  inventory is 13/13 per net and board integrity passes; both chains are open
  at the new boundaries, pair geometry is unmeasurable, KiCad reports four
  target unconnected items, and `drc_new_errors` is zero because the starter
  is the baseline.
- Scratch-only hardness/feasibility controls: a naive direct bridge between
  the new open ends fails minimum coupled edge gap (0.0799 mm), both
  aggressor runs (4.0163/5.2723 mm), reference support (0.6007/0.8410 mm) and
  creates 9 new DRC entries. A different non-gold control that preserves the
  fixed ends and uses shifted parallel middles passes all 30 checks (lengths
  30.8506/30.8506 mm, coupled 0.9902, edge gap 0.150 mm, skew 0.00001 mm,
  zero new DRC), proving a non-gold valid route exists. Neither control is
  shipped or visible to the solver.

## Expected Kimi pass rate and why
About 1 of 3. The extra 1.51 mm of missing approach per leg removes the last
finished diagonal/fan-in geometry before the long connector straights, adding
real routing, pitch and length-balance decisions where four of five attempts
previously succeeded. Fixed launches, long parallel connector approaches and
an unchanged gold route keep it feasible, while the hidden review still
rejects direct, loosely coupled, mis-spaced, over-long or DRC-unclean routes.

## Next step if it comes out 0/3 or 3/3
If 0/3, return to the E5.2 setting (restore the two diagonal approach objects
now removed) without changing limits or revealing the review. If 3/3, move
the connector cut back to the E5 setting (remove the remaining connector
tuning approaches and long straights while retaining escapes and vias), again
with no limit or prompt-hint change.

### BUTTERSTICK-LEARN-1 round 1 (Ergo, run 20261209-023410-train, 56 turns, $0.96; night loop)
# BUTTERSTICK-LEARN-1 round 1

## Levers
**Relabelled E5.2** (14.7 of 30.85 mm per leg = 48% blacked out, E5.2's setting; Ergo's name below, "E5.4", came from reading r0's old E5.2 label as two fifths). E5.4 (new sub-version of E5): partial blackout with about half of the target route's copper blacked out, between E5 (about two thirds) and E5.2 (about two fifths): keep the original escapes, launch vias, short FPGA-end bends, connector vias and most of the connector approaches, but move the connector-side open ends back into the approaches so the missing middle is longer and less aligned. The review stays hidden; no E3/E4/E6/E7 text or limit change.

## Strategy
One short SYZYGY2 RX0 lane on one inner layer with the original launches fixed, but a longer, less-template-like missing middle: the open ends move from the nearly aligned, finished connector-approach front into the diagonal/serpentine region, while the fixed ends remain electrically and mechanically protected.

## Choice
Edited the existing task on the same `/SYZYGY2.RX0_P` (U4.Y5 to J5.5) and `/SYZYGY2.RX0_N` (U4.Y6 to J5.7) pair. Round 0 passed 3/3, so this is a hardening of that task rather than a new target. The same pair is retained so the pass-rate change can be credited to the one blackout-setting change.

## Changes
1. (E5.4) Move the connector-side fixed/removable boundary back from the far end of the completed approaches to the start of their diagonal/serpentine region. The missing gold middle grows from 11.55336/11.61572 mm to 14.95861/14.44486 mm per leg (P/N); fixed copper becomes 15.89141/16.40515 mm including via barrels. The U4 escapes, both launch vias, the short FPGA-side bends, the J5 vias and the outer connector approaches stay fixed. The open ends are now P (131.977502,124.865803) and N (132.187685,124.710909), still same-layer In5.Cu and same order, but 12.51/12.21 mm from the FPGA-side open ends and separated in x by 0.210 mm instead of 0.235 mm, so a straight bridge is no longer the obvious answer shape.
   - Targets R0-A3's decisive turns 4-5 and 9-10: it recognised the two aligned 10.7 mm open-end pairs and passed with just two straight bridges in 23 replies. The new gap requires constructing the diagonal/bend region rather than a direct join.
   - Targets R0-A1's turns 18-27 east/west fan-in search and R0-A2's turns 8-32 route/DRC loop: the longer missing stretch restores the obstacle-avoidance and length-balancing work that the intermediate setting had removed, while the fixed ends still remove the via/launch decisions that caused far misses on earlier tasks.
   - Targets the recurring hidden-review failures seen in all three R0 summaries as near misses: minimum edge gap 0.15/0.1024/0.1086 mm against the 0.10 mm floor and coupled fraction 0.8242 on A1 against 0.80. The missing stretch includes the original tapering/serpentine approach geometry, so width/gap choices matter rather than being inherited from a short aligned template.
   - Kept copper remains fixed: the prompt says so, length/skew/coupling/reference/spacing/DRC include it, and the starter-derived fixed-end inventory plus full-board integrity comparison reject moving, resizing, re-layering or deleting it. Gold is unchanged. No limit, criterion, checker, E3/E4 board-fact table or E7 audit instruction is added; the solver still routes both target nets through the real middle.

## Gold and starter
Fresh controls from the final code are in `control_grades.json`. Gold passed all 30 checks with the same values as R0: length 30.85002 mm per leg (limit 35.0), coupled fraction 0.990194 (min 0.80), minimum coupled edge gap 0.150 mm (min 0.10), skew 0.00000114 mm (max 0.127), return-via worst 0.7280/0.6727 mm (max 2.5), reference gap 0.0 mm (max 0.12), In5.Cu differential impedance 92.0463 ohm (error 7.9537, max 35), aggressor close runs 1.7655/1.7150 mm (max 3.0), zero new DRC and zero unconnected. The starter failed 15 checks: fixed-end inventory 15/15 and 16/16 and board integrity pass, both chains are open at the new fixed-end boundaries, pair geometry is unmeasurable, KiCad reports four target unconnected items, and `drc_new_errors` is zero because the starter is the baseline. Scratch controls: a naive direct bridge failed (minimum coupled edge gap -0.0231 mm, aggressor runs 3.3676/3.6216 mm, 3 new DRC entries); a west-side routed control passed all 30 checks (lengths 27.4588/27.4674 mm, coupled 0.9887, edge gap 0.1149 mm, skew 0.00860 mm, zero new DRC), proving a non-gold valid route exists without shipping it.

## Expected Kimi pass rate and why
About 1 of 3. The change removes the direct aligned bridge that all three R0 attempts used or converged to, and makes roughly half the route independent engineering work through the RX1/JTAG obstacle region. Fixed launches, no forced layer change and gold-valid geometry keep it feasible: a solver can reproduce the real diagonal/serpentine corridor, match length and keep DRC clean, but a naive straight route now violates the hidden coupling/reference/aggressor review. The fixed ends still remove the terminal-via and return-path decisions behind the earlier far misses.

## Next step if it comes out 0/3 or 3/3
If 0/3, use an E5.5 setting between E5.4 and E5.2 (restore more of the diagonal/approach, roughly 12-13 mm missing) without changing limits or revealing the review. If 3/3, remove more of the connector approach (about 18-19 mm missing, closer to E5's two-thirds setting) while retaining the escapes, vias and bends; do not tighten any limit.

### BUTTERSTICK-LEARN-1 new task (Ergo, run 20261208-235034-train, 85 turns, $1.38; night loop)
## Levers
**Relabelled E5.1** (38% blacked out; see the lever list). E5.2 (new sub-version): E5 partial blackout with an intermediate missing stretch — keep the original escapes, both launch vias and the complete connector approaches, and black out only the middle, about 11.6 mm of gold copper per leg (between E5's 16.2 mm and E5.1's 8.3 mm on Cynthion). The review stays hidden; no E3/E4/E7 text is added.
## Strategy
One short SYZYGY2 RX0 lane on one inner layer with both original via launches and connector escapes fixed, and only the middle channel blacked out.
## Choice
Built a new task from the same ButterStick r1.0 design: `/SYZYGY2.RX0_P` (U4.Y5 to J5.5) and `/SYZYGY2.RX0_N` (U4.Y6 to J5.7), one differential pair. It is not one of the four SYZYGY2 TX pairs used by BUTTERSTICK-SYZYGY2-TX. RX0 is the same physical size as the Kintex lane that Kimi passed 1/3 (gold 30.850 mm per leg including two via barrels, one long In5.Cu section over In6.Cu GND), but its fixed ends remove the launch/return decisions. The board's other RX lanes, REFCLK and all other nets stay routed as supplied.
## Changes
1. (E5.2) Keep the original U4 escapes, the two through launch vias at the U4 end, the J5 through vias and complete connector approaches, and the short FPGA-side bends; remove only the middle. This leaves fixed copper of 19.29665 mm (38 objects) on P and 19.23430 mm (36 objects) on N including via barrels, and missing gold middle of 11.55336 / 11.61572 mm (10 objects per leg). The open ends are same-layer, same-order and nearly aligned on In5.Cu, with a 10.70 / 10.75 mm straight separation, so the remainder is a real route rather than a pad join, but no layer change is forced. Fixed lengths differ by only 0.06236 mm, so ordinary parallel middle routing can meet the 5 mil skew budget. Target: the end-of-route/layer-change failures seen on Cynthion R0 and Kintex R0 (extra transitions away from GND vias, launch escapes, terminal branches) and the long-channel detours that caused low coupling and length overshoot, while avoiding the 8.3 mm + E7 version that went 4/5.
## Gold and starter
Fresh controls from the final code are in `control_grades.json`. Gold: passed, 30 checks, no errors. Length 30.8500/30.8500 mm including fixed copper and via barrels (limit 35.0), coupled fraction 0.990194 (min 0.80), skew 0.00000114 mm (max 0.127), return-via worst 0.7280/0.6727 mm (max 2.5), reference gap 0.0 mm (max 0.12), In5.Cu differential impedance 92.0463 ohm (error 7.9537, max 35), aggressor close runs 1.7655/1.7150 mm (max 3.0), zero new DRC, zero unconnected. Starter: failed, 15 checks, no errors. Fixed-end inventory is 38/38 and 36/36 and board integrity passes, but both connectivity chains are open, pair geometry is unmeasurable, and KiCad reports four target unconnected items; `drc_new_errors` is zero because the starter is the baseline.
## Expected Kimi pass rate and why
About 1-2 of 3. The fixed launches remove the known terminal-topology and return-via failure modes, and the aligned 11.6 mm same-layer gap is shorter than Cynthion R0's 16.2 mm (0/3) but longer than Cynthion r1's 8.3 mm (4/5 with E7); the hidden coupling, skew, impedance, reference and spacing review still requires real engineering. An attempt that routes a short parallel channel and keeps it DRC-clean can pass, while detours, extra vias or a loose pair can still fail.
## Next step if it comes out 0/3 or 3/3
If 0/3, keep this same pair and E5 only but move the connector-side cut back toward the middle (restore less of the connector approach, about 14-15 mm missing), or use E3 to state the measurement definitions without moving the cut. If 3/3, restore less of the connector approach (about 14-15 mm missing) while keeping the review hidden; do not tighten any limit.

### CYNTHION-LEARN-1 round 2 (Ergo, run 20261208-235359-train, 20 turns, $0.21; night loop)
## Levers
E5.2 (new sub-version of E5): partial blackout with an intermediate-length missing middle, between E5 (16.23 mm per leg) and E5.1 (8.30 mm per leg), keeping the escapes, launch vias and part of the resistor approaches at both ends. E7 is unchanged; no limit, criterion or checker changes.
## Strategy
Lengthen only the aligned missing B.Cu channel (E5.2), so the route is still one-layer and end-aligned but demands more independent pair-routing and length-control work; keep the review hidden.
## Choice
Edited the existing CYNTHION-LEARN-1 task (same FS monitor D+/D- pair, IC1.N4/P3 to R58.2/R57.2). The E5.1+E7 version passed 4/5 attempts, and only one attempt failed. A new net or second pair would be a much larger change; the targeted hardening is the residual dependence on the very short aligned channel and the lone failure's extra-via cascade.
## Changes
1. (E5.2) Moved the resistor-end fixed/removable boundary from x about 149.07/149.17 mm to x 152.69/152.79 mm. The missing middle is now 11.92549 mm D+ / 11.90286 mm D- (was 8.30550 / 8.28286; original E5 was about 16.23 mm), with fixed copper 11.64039 / 11.65019 mm including via barrels. The FPGA escapes, launch vias, B.Cu launch bends/diagonals and the resistor pads' own approach ends remain fixed. Targets:
   - R1-A2's late In2/via detour (turns 62-66), which removed a fixed GND via and failed board_integrity, return-via, reference-plane, skew and DRC checks: the intermediate gap requires more actual route construction and verification while remaining naturally all-B.Cu, without adding any hint or criterion.
   - The four passes' short-channel margin (19-48 replies): less of the answer shape is supplied, and the added channel includes the two diagonal joins and more of the J3/via obstacle field, so coupling, total length and final refilled DRC must be earned over a longer stretch.
   Kept copper is explicitly fixed in the generated prompt, counts toward length and skew, and is protected by fixed-end inventory plus board integrity. No E3/E4/E6 change: the review remains hidden and all limits are unchanged.
## Gold and starter
Fresh final-code controls are in `control_grades.json`.
- Gold: passed all 26 checks. Fixed-end inventory 9/9 and 18/18; one unbranched chain per net; lengths 23.5659/23.5530 mm (max 35.0); coupled fraction 0.8910 (min 0.80); minimum coupled edge gap 0.127 mm (min 0.10); skew 0.01284 mm (max 0.127); return-via distances 1.1314/1.6000 mm (max 2.5); reference unsupported interval 0.0 mm (max 0.25); B.Cu differential impedance error 9.4998 ohm (max 13.5) and single-ended error 13.9432 ohm (max 20); zero new DRC and zero target unconnected.
- Starter: failed. Fixed-end/integrity checks pass and both launch vias retain valid returns, but each net is open at the two fixed-end boundaries, pair geometry is unmeasurable, KiCad reports four target unconnected items, and `drc_new_errors` is zero only because the starter is the baseline.
## Expected Kimi pass rate and why
About 1-2 of 3. E5.1's 8.3 mm gap produced 4/5 passes; restoring 3.62 mm of missing middle per leg (an intermediate E5 setting, 11.9 mm) should recover some construction and closure failures without returning to E5's 16.2 mm far-miss regime. The fixed ends still make a direct B.Cu route natural, E7 still requires honest closure, and no numeric review criteria are revealed.
## Next step if it comes out 0/3 or 3/3
If 0/3, restore more routing with an E5.3 setting around 9.5-10 mm. If 3/3, use an E5.3 setting around 13-14 mm or move the open ends farther into the resistor approaches. Change only that setting; do not touch limits.

### CYNTHION-LEARN-1 round 1 (Ergo, run 20261208-215639-train, 27 turns, $0.35; worked from summaries, no raw traces)
Reviewer note (Claude): grader code and limits unchanged; REVIEW_RULES and build.py edited. Halves the routed gap (16.2 -> 8.3 mm per leg) and adds E7, a new lever Ergo named: a joining rule plus a final self-audit requirement (process, no numbers, no checker). Review stays hidden. Risk: with aligned open ends the gap may leave one natural route, close to a template.

## Levers
E5 (extended partial blackout): keep the original escapes, launch vias and complete resistor approaches, and remove only the middle channel. E7 (connectivity-first closure, new): require one continuous chain per net and a final audit of connectivity, length/skew including fixed copper, and refilled DRC before submission; no checker or verdict is supplied.
## Strategy
Restore more of the original routing (E5) so the missing middle is a short, aligned two-leg channel, and add an E7 final-closure requirement while the engineering review stays hidden.
## Choice
Edit the existing CYNTHION-LEARN-1 task (same FPGA bank 6/7 full-speed monitor D+/D- pair, IC1.N4/P3 to R58.2/R57.2). A different net is not needed: all three attempts reached connectivity early; their failures came from the long, offset middle and from joining/verifying it badly.
## Changes
1. (E5, strengthened) Keep the full original launch escapes, launch vias, launch bends/diagonals and complete resistor approaches at both ends. Only two middle objects per leg are removed: the 7.58 mm channel and the short resistor-end diagonal. This leaves 8.3055 mm D+ / 8.2829 mm D- of missing gold middle (was 16.2320 / 16.2349 mm), with fixed lengths 15.2604 / 15.2701 mm that are naturally balanced (the old fixed ends were 7.3339 / 7.3182 mm). Targets:
   - A2/A3 `connectivity_fs_TARGET_FS_MONITOR_D-`: D- became a degree-4 junction at (153.7730, 84.9744)/(153.7730, 85.0000) because new copper tapped the side of the fixed resistor approach and left its open end dangling (A2 turns 52-69, A3 turns 62-63). The open D- end is now at (149.0674, 86.1330), out of the direct channel; the old tap point is behind the fixed approach, about 5 mm from the intended route.
   - A1 `coupled_fraction_fs` 0.296 and `skew_fs` 2.42282 mm, and A2's 38.6432 mm D+ length / layer-via detours: the open ends are now aligned at x about 141 and x about 149 on B.Cu, so a short parallel route is natural and no layer change is needed. The fixed lengths differ by only 0.00980 mm, so ordinary parallel routing also matches total length.
   - A1's three clearance slivers and A3's eight new DRC errors: a shorter channel leaves fewer obstacle encounters and more replies for DRC repair.
   The solver still has to choose width/gap, route both legs through the J3/via obstacle field, keep them coupled, match length and pass the hidden impedance/reference/return-path review. Gold is unchanged and the starter still has two open nets.
2. (E7, new) Add a fixed-content joining rule (new copper joins only at open ends, never a side tap) and a final saved-board audit requirement: one unbranched chain per net, total length/skew including fixed copper and via barrels, and refilled DRC compared with the untouched starter. Targets A2/A3's terminal branches and `drc_unconnected`, A1's final 0.1155 mm clearance miss and 2.42282 mm length-measurement mismatch (turn 67), and A3's turn-63 claim of zero unconnected despite a degree-4 junction. It states process, not the hidden numeric review criteria.
## Gold and starter
Fresh controls from the final code are in `control_grades.json`.
- Gold: passed, 26 checks. Copper length 23.5659/23.5530 mm including via barrels (limit 35.0), coupled fraction 0.8910 (min 0.80), skew 0.01284 mm (max 0.127), return-via distance 1.1314/1.6000 mm (max 2.5), reference gap 0.0 mm (max 0.25), B.Cu differential impedance error 9.4998 ohm (max 13.5), zero new DRC and zero target unconnected.
- Starter: failed. Fixed-end inventory D+/D- = 10/10 and 19/19 and board integrity pass, but both connectivity chains are open, pair geometry is unmeasurable, and KiCad reports four target unconnected items; `drc_new_errors` is zero because the starter is the baseline.
## Expected Kimi pass rate and why
About 1-2 of 3. R0's useful early connectivity (turn 5-16) is preserved, while the two recurring structural causes of failure are removed: the confusing far-side D- tap and the roughly 16 mm offset channel that drove detours, layer changes and measurement mismatch. The remaining 8.3 mm pair route is still a real DRC/coupling/length/impedance task, so it is not a free pass; attempts that skip the final audit can still fail.
## Next step if it comes out 0/3 or 3/3
If 0/3, state the E3 criteria and measurement definitions (especially coupling, skew including fixed copper/via barrels, and refilled DRC) on this same shortened task, then add E4 board facts only if needed. If 3/3, restore less of the resistor approach (move the open ends back toward the J3 obstacle field) or return to the original 16 mm blackout; do not tighten any limit.

### KINTEX-PCIE-TX0 round 1 (Ergo, run 20261208-150226-train, 46 turns, $0.63)
Reviewer note (Claude): limits and grader checks unchanged (one grader edit moves a temp rules file into the work folder). The prompt now states every limit and adds pad coordinates, the reference plane, nearby GND vias and a construction recipe, including a width/gap close to gold's (0.20 vs 0.2032 mm). No gold route coordinates and no checker, so within the rules, but hint-heavy: a 3/3 is possible.

## Strategy
E3+E4: state the quantitative review criteria and the board's real reference/escape facts in the generated prompt, while keeping every limit and all four routing nets unchanged.
## Choice
Edit the existing KINTEX-PCIE-TX0 task (one short TX lane, already the shortest lane on the design). All three baseline attempts completed the physical route and passed DRC, so a different net/lane would not target the observed misses.
## Changes
1. (E3) Put the actual one-sided acceptance figures and their measurement definitions in `task_prompt.md`, generated by `build.py` from the same documented engineering criteria (coupled fraction >=0.80 with coupling defined by edge gap <= 2x mean width, skew <=0.127 mm, length <=35/6 mm, return-via distance <=2.5 mm, impedance error <=30 ohm). Targets attempt 1's `coupled_fraction_fpga` 0.491 (turn 55: 0.454 mm N-only jog finished with only 49% coupled, because the 1 mm ball/cap pitch was kept over long stretches), attempt 2's `skew_fpga` 0.3069 and `impedance_diff_error_fpga_B.Cu` 39.1583 (turns 16-18 and 39-42: geometry/length decisions made without knowing either the 5 mil budget or the accepted impedance band), and attempt 3's 35.64/35.52 mm lengths.
2. (E4) Name the routing facts that otherwise have to be excavated from the 5 MB board: exact target pad coordinates, B.Cu as the intended long-section layer with In6.Cu as its continuous GND reference, one through-via at each FPGA ball as the established topology, and the existing fixed GND return vias near those launches (including the via 1.0 mm from U1.A4/U1.A3). Targets attempt 3's `return_via_distance` 3.762/4.329 mm (turns 67-89: unnecessary second transitions at the capacitor end, away from any GND via) and the reference-plane/impedance investigations in all three attempts.
## Gold and starter
Fresh controls from the final code are in `control_grades.json`.

- Gold: passed, 37 checks, no errors.  FPGA length 31.2238/31.2454 mm (max
  35.0), coupled fraction 1.0 (min 0.80), skew 0.02165 mm (max 0.127),
  return-via distance 1.0 mm (max 2.5), reference gap 0.0 mm (max 0.25),
  FPGA B.Cu differential impedance error 25.3369 ohm (max 30), edge length
  4.95 mm (max 6.0), zero new DRC entries and zero target unconnected items.
- Starter: failed, 16 checks, no errors.  All four connectivity checks and
  both pair-geometry checks fail; `drc_unconnected` = 8.  `drc_new_errors` = 0
  because the starter is the baseline.
## Expected Kimi pass rate and why
About 1-2 of 3. The three baseline routes were all complete and DRC-clean; the failures were threshold/measurement misses rather than inability to route. Telling Kimi what 80% coupling, 5 mil skew, the 30-ohm gross-error band and the return-via rule actually mean lets it trade the same geometry it already built against the right targets. It still has to find a DRC-clean path through the clock/lane obstacles, keep P/N coupled and length matched, and meet impedance from its own geometry.
## Next step if it comes out 0/3 or 3/3
If 0/3, apply E5 (partial blackout that keeps the short BGA/via escapes and capacitor approaches, removing only the middle channel) on this same lane. If 3/3, remove the numerical measurement definitions from the prompt while keeping the named criteria, or move to a second neighbouring lane; do not tighten any limit.

---

# Authoring notes (copy of docs/AUTHORING_RULES.md as of 2026-12-08)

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

## Frontier breakers (12-04 to 12-06: CYNTHION-SLOT-1, CM4-SLOT-1, CM4-CSI0-3L, CM4-HDMI-SW)
Record as of 12-06: frontier models passed 12 of 13 attempts on Ergo's eight tasks (NANO-HDMI-1, CM4-CSI1-D0,
KINTEX-PCIE-TX0, KRIA-USB3-TX, JETSON-PCIE-1, CYNTHION-USBC-TARGET, CYNTHION-SLOT-1, CM4-SLOT-1). The one miss was
Fable running out of budget on CYNTHION-SLOT-1, where Astra, Opus high and Neon high all passed. Kimi failed at least one
attempt on every task it ran (it passed one of two on KINTEX-PCIE-TX0), and Muse failed every task it ran. So these tasks separate frontier from challenger models, but none breaks a frontier model. The
only frontier rule fails so far came from CM4-CSI0-3L's hidden pair spacing (rule 35).
35. The lever that broke frontier models is a hidden rule that gold already satisfies and that a clean, short,
    DRC-clean route breaks without looking wrong: pair-to-pair spacing on a multi-pair blackout (TI SPRAAR7: 30 mil
    between pairs, with a short allowance near the pads). On CM4-CSI0-3L it failed Opus high, Astra and a resumed
    Fable high; only one of four finished routes passed. Plane slots (CYNTHION-SLOT-1, CM4-SLOT-1) and a 1 mm keep-out
    from a buck switch node (CM4-HDMI-SW) failed nobody, because a single plot of the board shows them, or gold's
    route is far away anyway.
36. Survey before building: run a straight or naive route against the new check in code. Build the lever only if
    the naive route fails it and gold passes with margin. Report both numbers.
37. Measure what is physical: count copper that lies on top of other copper once, read arcs as arcs, and exempt the
    pad-escape region. CM4-HDMI-SW's first skew check double-counted 0.405 mm of stacked supplied copper; it failed a
    correctly matched route and passed gold only because gold had matched the double count.
38. Running out of budget is not a lever. Fable at high and xhigh ran out of the $8.25 budget in five runs on three
    breakers, mostly with nothing routed, then passed two of those tasks at 3x budget. Report budget stops apart from rule fails.
39. Start each new task from an open design not used before, and say why its target suits the lever: several
    long high-speed pairs routed side by side over more than one layer give spacing rules something to catch.
