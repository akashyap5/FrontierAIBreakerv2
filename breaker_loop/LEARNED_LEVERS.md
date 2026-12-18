# Learned levers: what makes PCB routing hard for frontier models

## Why CM4-STK-1 was easy

The old task still required real work: 10 nets, J202 -> ESD -> J701, a rebuilt 0.11 mm-PR2116 outer stack-up, 100-ohm differential routing, DRC, planes and return vias. Fable 5.2 did that work. Its old grade was **136/138 checks passing**: all 10 nets connected, 0 target/new DRC errors, every length below 60 mm, and impedance shares of **98.52-100% / 99.16-100% / 100%** in the 1/5/10% tiers versus limits of 90.9/94.4/98.8%. Four data pairs were matched to **0.00074-0.00754 mm** (0.00194-0.01938%).

The missing requirement was **across-lane timing**. Fable routed five independent pairs: lengths ran from **33.1725 mm (CLK_P) to 39.6578 mm (D3_P)**, a **6.48529 mm** spread, while the clock took the short direct route (33.1725/33.3188 mm) and D2 was only 35.5226/35.5260 mm. Nothing in CM4-STK-1 rejected that.

The only two old failures were the clock-pair checks: **0.14628 mm**, or **0.43904%**, against 0.1%. That was not a clean discriminator because the prompt did not fix the length convention: centre-to-centre, both clock legs read **34.0332 mm**. Thus the old result combined a strong but bus-unmatched layout with a disputable clock verdict. The answer key was already bus-matched (38.9509-38.9717 mm), but the grader never asked.

## What is different now

- **Added a bus-level rule-22 check.** The spread of all ten pad-to-pad track-plus-via lengths must be <= **0.1% of the longest net**; incomplete nets fail rather than bypass it. *Expected failure mechanism:* the previous board's per-pair tuning is exactly the trap: its 6.48529 mm spread is **163x** the 0.03966 mm budget. A global common-length target and tuning of all 10 nets is now necessary; local serpentine fixes can disturb coupling, spacing and impedance. No reference coordinate or target length is exposed. *Why the original passes:* unchanged copper gives **0.02078 mm** spread against **0.03897 mm** (53.3% of budget used), with **140/140** checks passing.
- **Stated the length convention in acceptance item 4.** Length is track outside pads/via lands plus each via barrel; the same code path measures pair and bus skew. *Expected failure mechanism:* this removes the centre-to-centre defence and makes the short clock pair's P/N error actionable: the old board is **0.14628 mm / 0.43904%** versus a **0.03332 mm / 0.1%** limit, 4.39x over. *Why the original passes:* its worst pair is CLK at **0.00724 mm / 0.01859%** versus **0.03897 mm / 0.1%**; D0-D3 are 0.00150-0.00386 mm.
- **Regenerated the prompt, controls and documentation around those two changes.** `build.py`, `task_prompt.md`, `oracle_grade.py`, `MAX_BUS_SKEW_FRACTION = 0.001`, and the reports now agree; original/starter copper, blackout and stack-up are unchanged. The final old-board control fails exactly four checks: two inter-lane checks plus the two CLK checks. This is measured regression evidence, not yet a fresh H-1 run.

## Lever table

| lever | task | what it asks | original's margin | expected effect | result |
|---|---|---|---|---|---|
| Whole-link blackout | H-1, retained | Rebuild 10 nets/355 removed objects through D701-D703; no finished sister lane to copy | 10/10 complete; 38.9509-38.9717 mm vs 60 mm; 0 new/target DRC errors | Necessary base difficulty, but old Fable already passed connectivity/DRC: not sufficient alone | untested |
| Bus-level inter-lane matching | H-1, new | All ten lengths within 0.1% of longest (~39 um here) | 0.02078/0.03897 mm; 46.7% headroom | Main trap for pair-at-a-time decomposition; old board misses by 163x | untested |
| Explicit pad-edge + via-barrel timing convention | H-1, new fairness measure | Measure finished copper the same way for pair and bus checks | Worst pair CLK: 0.00724/0.03897 mm; 0.01859% vs 0.1% | Closes the old clock-measurement escape; old board fails by 4.39x | untested |
| Authored stack-up + tiered impedance | H-1, retained | Recover controlled 100-ohm geometry on 0.11 mm PR2116, Er 4.2; meet 90.9/94.4/98.8% tiers | Worst net 90.931/94.474/98.874%: only +0.031/+0.074/+0.074 pp | Still costly, but old Fable's >=98.52% at 1% shows it is beatable; may bind after length tuning | untested |
| Crowded escape + coupled geometry + 2x-dielectric spacing | H-1, retained | Keep P/N coupled while escaping J202/J701/ESD and tuning lengths | Worst coupled fraction 0.9593 vs 0.85; min gap 0.1798 vs 0.10 mm; worst spacing ratio 1.47728 (D2_P) | Tuning can trade timing against coupling/spacing; D2_P has the least relative spacing headroom | untested |
| Continuous reference + return vias | H-1, retained | No unsupported interval >0.30 mm; a same-span GND via at every signal via | 0.0 mm unsupported on every net; original GND vias 0.577-0.594 mm away | Independent failure mode if added tuning/vias cross a void or omit stitching | untested |

## Open questions

1. **Does fresh Fable H-1 fail the same way?** A 33-40 mm outlier pattern like the control (6.48529 mm spread) would confirm pair-at-a-time decomposition; a near-miss below 0.039 mm would show it understood the rule but lacked tuning precision.
2. **Which constraint binds after bus tuning?** Record inter-lane spread alongside CLK skew and the worst impedance tiers. The original has only **0.031 pp** margin at the 1% tier (CLK_P), so a timing pass bought with fan-out/serpentines may fail impedance instead; also check D2_P's 1.47728 spacing ratio.
3. **Is the prompt doing the work?** If fresh Fable passes with margin near the original's 0.02078 mm, the explicit rule made the task learnable rather than hard. If it fails only `inter_lane_skew`, the lever is isolated; failures in DRC/reference/return vias would show useful constraint interaction.
4. **Does the lever transfer?** The next interface (CSI, HDMI or PCIe) should show whether 0.1% group matching is a general frontier failure or specific to this 10-net DSI geometry. Keep the original-feasibility control before adding more blackout or tighter tiers.
## Results
- CM4-STK-H-1, Fable 5.2 xhigh (12-14; 56 replies, $31.44, 115 min, submitted): FAIL, 138/140.
  - Bus-level inter-lane matching (stated in the prompt): passed easily, spread 0.00066 mm against 0.04038 mm.
    A stated number became a tuning target, as open question 3 feared: this lever alone did not break Fable.
  - Failed only the retained hidden spacing rule (2 x dielectric height, 0.22 mm on F.Cu): DSI.D3_N at 0.151 mm
    from Net-(D204-A), a slow push-button line (S202, 100 k / 100 nF, ESD diode, MOSFET gate). The original keeps
    at least 1.48 x h everywhere. The user ruled it a fail (rule as written; the original meets it).
  - Impedance tiers, coupling, reference plane, return vias, DRC: all passed.
- CM4-STK-H-1, Neon xhigh via agy (12-14; 87 replies, $9.72 list, 46 min, finished on its own): FAIL, 7 checks.
  - D1_P and D1_N each double back on themselves on F.Cu near (92.4, 163.3-163.6): an arc ends, a 0.044 mm
    segment runs back, the next arc turns back over it. KiCad sees the nets connected (DRC clean), but the grader's
    one-unbranched-chain check fails both, so D1 pair geometry and the bus-skew check cannot be measured.
  - Spacing, impedance, coupling, reference plane and the other pairs' skew passed. Not the spacing lever: Neon
    failed on construction, not on a hidden limit.
- JETSON-ERG stack-up task (PCIe0 x4 TX, 16 nets, Ergo's recovered FR408HR stack-up), Fable 5.2 xhigh (12-14):
  FAIL, 34 of 216 checks: hidden 2 x dielectric spacing between lanes (16 checks, B5), continuous reference plane
  on 8 nets (B6) and 0.1% intra-pair skew on 5 pairs (B4). The original passes all three on the recovered stack-up.
- JETSON-NETS-1 (Ergo, PCIe0 x4 RX + reference clock, 10 nets), all xhigh (12-14), every model FAIL:
  - Fable 5.2: 20 of 148 (hand-graded; ended its own session at $51.55 of $60). In3 spacing 0.158-0.163 mm vs
    0.40 mm (B6), clock N leg 0.297 mm on In5, intra-pair skew RX2 0.42%, RX3 0.47%, CLK 0.12% vs 0.1% (B3/B4).
  - Astra: 18 of 148. In3 spacing only, 0.13-0.36 mm vs 0.40 mm on 9 nets (B6); everything else passed.
  - Neon: 12 of 148. In3 spacing 0.165-0.186 mm (B6) and RX2 skew 0.124% (B4).
  - Pattern: all three packed the four lanes into a tight In3 bundle; the original spreads them. The hidden
    2 x dielectric spacing rule on a thick inner core (0.20 mm -> 0.40 mm) is the lever that breaks the frontier;
    stated limits (impedance tiers) were met by everyone.
- Neon xhigh on JETSON-NETS-2: cut off at 18:43 by agy's 5-hour quota (429), not finished by the model; the loop recorded FAIL. 202 replies, $22.23, 125 min: over the $8.25 attempt budget, so a budget fail. Board as left: all 10 nets connected, 0 new DRC errors, every impedance tier met; 30 of 150 checks fail: skew on all 5 pairs (0.83-2.63% vs 0.1%, it was just starting length matching), reference plane on TX1_N and CLK_P, hidden 2 x dielectric spacing on 9 of 10 nets (ratios 0.38-0.83). Session and board saved in rounds/jetson_nets2_neon/checkpoints/neon_xhigh/quota_cut_20261215-1843; the pod is gone.
- Astra 6.3 xhigh on JETSON-NETS-2: FAIL, finished on its own (163 turns, $13.45 API-eq, 31 min; over the $8.25 attempt budget). 21 of 103 checks. Clean part: hidden 2 x dielectric spacing on In5.Cu; an independent operator measurement finds 9 of 10 nets too close, for 1.1-7.1 mm of trunk, worst 0.126 mm vs 0.40 mm. Skew (worst 0.0011%) and impedance passed where measured. CONTESTED: RX0/RX1 'pad J11.x has 2 copper connections' (6 checks, plus drc_unconnected): KiCad shows nothing unconnected; the grader rejects a second connection at an end pad, probably the ESD-diode branch. Do not count it. Reference plane fail on CLK_P (0.48 vs 0.30).
- JETSON-NETS-2 (PCIe2 x2 to a board-to-board connector), Fable 5.2 xhigh: FAIL, unrouted (ended its own session
  at $36.71); says nothing about a lever.
- MNT-NEXT-1 (Ergo, MNT Reform Next motherboard, Gigabit Ethernet MDI A-D, 8 nets, 90 ohm, ~80 mm), Astra xhigh
  (12-14; 59 replies, $3.88, 14 min): PASS 120/120, confirmed by an operator re-grade. Wide margins: worst spacing
  ratio 3.40 x the 2 x dielectric rule (B5), skew <= 0.08 um of 80 um (B3), 100% of checked length within 1% of
  90 ohm (B4), reference plane and return vias clean. The levers carried over from NETS-1 did not bind here:
  6-layer board with room around the route, and a 125 MBd link with no neighbouring high-speed lanes to crowd.
- THOR-PCIE-1 (Ergo, Jetson AGX Thor baseboard, PCIe Gen5 x4 RX + reference clock, 10 nets, 85 ohm), Fable 5.2
  high (12-14; 70 replies over two parts, $24.37, resumed after the /usr/bin/time watchdog false positive; ended
  its own session): FAIL 140/146 by operator hand-grade with Ergo's grader. Only the clock failed:
  - B5/B10 (stated tiers on Thor's recovered stack-up): clock at 82.5 ohm along all 32 mm, 1% share 0-0.13% vs
    93.5%. Fable's own solver gave 85.0 ohm by referencing the wrong plane; the stated stack-up decides.
  - B7 (hidden broadside rule): clock on In4.Cu directly over /Expansion connector/CAN0.DIN on In5.Cu, 0.145 mm
    apart.
  - The four data lanes passed everything, including hidden spacing (>= 0.67 mm from the TX pairs) and 0.1% skew.
    B11 bit as Ergo intended: the clock, with the most layer changes, is where it broke.
- MNT-NEXT-1, Fable 5.2 high (12-14; 36 replies, $8.56, 27 min): PASS 120/120, operator re-grade agrees. Worst
  spacing ratio 2.07 x the rule, skew 0, 100% within 1% of 90 ohm. With Astra's pass this task does not break the
  frontier: the NETS-1 levers need a crowded corridor of neighbouring high-speed lanes, which this route lacks.
- THOR-PCIE-1, Astra xhigh (12-14; 149 replies, $10.09, 32 min): FAIL 136/148. Same move as Fable: RX0 and RX2
  routed on In4.Cu (a mixed "jumper" layer with power pour) directly over CAN signals on In5.Cu, 0.12-0.15 mm
  apart: broadside rule 20 fails (B7), and impedance 83.8 ohm vs 85 +/-1% (B5).
  - Lever that broke both models: free inner layer In4 next to an In5 signal layer. Both saw In4 as open space;
    neither checked what runs on the adjacent layer. The original keeps the clock on In5 and RX on F.Cu/B.Cu.
  - Contest note: the prompt's stack-up table does not say which layers are ground references, and the grader
    solves In4 as a stripline between In3 (GND) and In5 (signal). Both models computed about 85 ohm with other
    reference assumptions, so the impedance failures on In4 are contestable; the broadside failures are not.
  - Next authoring: state the reference planes (GND on In1/In3/In6/In8) in the prompt so impedance on every
    layer is unambiguous; keep broadside and spacing hidden.

## MNT-NEXT-2 (HDMI TMDS 3 data + clock, MNT Reform Next, Ergo round 2) - Fable 5.2 high PASS 120/120 (12-14)

Same nine levers as MNT-NEXT-1 on a tighter target (original clock spacing 1.34x, original 1% impedance share 97.55%
against a 97.5% tier, pair order reversed between U1 and J18). Fable passed with margin on every check: worst spacing
1.63x, coupling 98%, skew 0, impedance 100%, 55 replies, $18.09 (over the $8.25 attempt budget). It reversed the pair
order with staggered through vias on B.Cu/F.Cu, added 6 GND vias at the layer changes, and stayed off inner layers.
Lesson: a 4-pair interface with a tight original is not enough when the route can stay on outer layers next to solid
ground; the levers Fable fails on bind only where it is forced onto inner signal layers or into long shared corridors.

## Strategy to evaluate: bends for complexity (12-17)

Idea: choose routes that must turn often in little free space. Straight routes across open space have been easy
(MNT-NEXT-1 and MNT-NEXT-2, 58-65% free space, every model passed). This is an option, not a rule: judge whether it
fits the board and nets in front of you, and say in your notes why you used it or not.

How to measure it on the original route:
- Bends per cm: a turn over 15 degrees, or an arc, counts as one. The Thor tasks below had 6.5-8.4 per cm.
- Free space: the share of the area between the two ends, on the layers the original uses, where one more pair could
  fit with normal clearance. Count every pour, ground or power, as free: KiCad clears pours around new traces. The
  Thor tasks had 27-45%; the tasks that broke models since JETSON-NETS-1 had 36-50%.
- Bends that keep the two traces of a pair, or the pairs of a bus, matched count only if the task grades that matching
  and the solver prompt states the limit.

What it gave on the Thor baseboard (12-17; Ergo was told the area and picked the nets; hidden 2 x dielectric spacing
kept, widths and gaps not printed):
- THOR-NETS-1, camera 1: Neon xhigh passed (lowest spacing share 95.4% against 95%). Astra xhigh failed on hidden
  spacing only (93.8%).
- THOR-NETS-2, camera 0: Fable xhigh contested. Its only miss was P/N length in one pair, 0.149% against 0.1%, a
  limit graded but not stated in the prompt. It met hidden spacing (97.4% or better). State every limit you grade.
- THOR-NETS-3, DisplayPort 2: Astra xhigh, contested (half a break): hidden spacing only, one trace at 90.0% against 95% (original
  95.46%).
- No model failed for want of making the bends. Read it as: bends in tight space make spacing and matching harder to
  hold, not as a lever on its own. Untested: the same nets without this selection, as a comparison.

## Required in new tasks: economical routing, length flag (user, 12-18)

Add this line to every solver prompt you write, as its own requirement:

> Don't detour the routes you choose more than necessary; be economical with trace length. You will be graded on this.

Grade it hidden (the prompt gives no number):
- Measure each target net pad edge to pad edge plus via barrels, the convention the skew checks use.
- Compare per bus: the longest net of each matched group (each single pair, if not matched) against the original's
  same group. More than 5% longer raises a `length_review_*` flag. Shorter is always fine.
- The flag is not a hard fail. Report it as its own check with `"review": true`, the measured and original lengths
  and the ratio; an expert rules pass or fail on it. Other checks fail as usual.
- The original passes by construction; record its lengths in the calibration report.
Why: models passed open-board tasks (MNT-NEXT-2, Fable and Neon) with routes about 11% longer than the original
that strand board area. A careful engineer routes economically without hand-holding.
