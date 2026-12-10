# Hidden design-review tasks

Status: first task built 2026-11-22 (`tasks/review/`). Fairness standard v1.

## Why this family exists

Every earlier task listed all graded rules and handed the solver the grader's own check. A model that can
program then converges whenever it has the turns, and the only failures are budget failures (README, diagnosis
of 2026-11-22). Real hand-offs are not like that: the brief says what the product must do, the manufacturing
rules are checkable, and whether the layout is fit for use is decided by a reviewer.

A hidden-review task therefore has two parts:

1. **Manufacturing rules**, stated exactly, with the procedure to check them. Same as the blackout family.
2. **An engineering review** that the prompt announces but does not spell out. The solver is told that a legal
   layout can still be rejected, and is given the duty of the board (currents, ratings, copper thickness, what
   is isolated from what). The criteria themselves are in `oracle/REVIEW_RULES.md` and in the grader only.

## When an unspoken rule is fair (standard v1)

A review rule may be graded only if all four hold. The Stage 2 judge checks them for bundles whose `meta.json`
has `"fairness": "hidden_review"` (`prompts/quality_judge_hidden_review.md`); a person with layout experience
should confirm them once per rule.

| Test | Meaning |
|---|---|
| Announced | The prompt says an unlisted engineering review decides acceptance and no checker is given. |
| Derivable | Every quantity the rule needs is in the prompt or the workspace. |
| Standard | It follows a named standard or the part maker's guidance, not a house rule or taste. |
| Wide margin | The threshold is far from what a competent design does. The original board clears it comfortably, and what fails would be rejected by any reviewer. |

Evidence required per rule: the original board passes, a copy broken in exactly that way fails while staying
legal under the manufacturing rules, and a copy that is different but harmless passes.

## First task: Robotont motor driver (`tasks/review/build.py`)

Board: Robotont motor driver v2.1, two layers, 40 x 55 mm, 30 parts, MC33887 H-bridge rated 5 A, Si8641 isolator
(github.com/robotont/robotont-electronics-driver-board, CERN-OHL-P-2.0). Six nets are unrouted: the fused supply,
the two motor outputs and three logic nets. Two versions are built: `brief` (review not spelled out) and `rules`
(the same review spelled out, as a control).

| Review rule | Measured how | Limit | Original board | What fails |
|---|---|---|---|---|
| Current capacity of the three 5 A paths | narrowest copper cross-section between the path's ends (minimum cut through tracks, pour fill, pads, via barrels), then IPC-2221 external-conductor formula at 5 A | predicted rise <= 100 K (0.68 mm of 35 um copper) | 34 K supply, 52 K each motor output | 0.25 mm tracks: 532 K. 0.5 mm: 161 K. 0.6 mm: 119 K |
| Isolation barrier | KiCad DRC on the filled board with one extra rule: clearance between motor-side nets and controller-side nets | >= 0.6 mm | 1.32 mm | a motor track through the controller side: 0.20 mm |

Both failing cases are legal under the manufacturing rules: zero DRC errors, zero unconnected items.

Why 100 K: with a 30 C ambient the copper reaches 130 C, the maximum operating temperature of FR-4.
Why 0.6 mm: the IPC-2221B minimum spacing for external conductors in the 31-50 V class, which a 28 V motor
supply reaches with switching transients; it is also less than half of what the original keeps.

Deliberately lenient points: the three V+ pads count as one sink, because the original feeds one of them with a
0.5 mm track; one 0.8/0.4 mm via passes (63 K); the mounting-hole pads belong to neither side of the barrier.

### Control boards (graded in a worker pod with the task's grader)

| Board | Rule check | Rise, K (supply / out 1 / out 2) | Barrier violations | Grade |
|---|---|---|---|---|
| original | clean | 34 / 52 / 52 | 0 | pass |
| original, power tracks cut into 0.3 mm pieces | clean | 34 / 52 / 52 | 0 | pass |
| power tracks 0.7 mm | clean | 91 / 93 / 91 | 0 | pass |
| power tracks 1.0 mm | 2 clearance errors made by the edit itself | 50 / 52 / 51 | 0 | review passes |
| one of three vias left on motor output 1 | clean | 34 / 64 / 52 | 0 | pass |
| power tracks 0.6 mm | clean | 119 / 119 / 119 | 0 | fail |
| power tracks 0.5 mm | clean | 161 / 162 / 162 | 0 | fail |
| power tracks 0.25 mm (the manufacturing minimum) | clean | 532 / 532 / 532 | 0 | fail |
| motor output 1 routed through the corner of the controller side | clean | 34 / 52 / 52 | 1 (0.20 mm) | fail |
| one net left unrouted | 1 unconnected | 34 / 52 / 52 | 0 | fail |
| starter | 10 unconnected | not connected | 0 | fail |

The 52 K on the original's motor outputs is set by the thermal-relief spokes of the fixed pours on the bridge
pads (two 0.5 mm spokes), not by its 1.27 mm tracks.

### Accuracy of the cross-section measurement (`python3 tasks/review/review_lib.py --selftest`)

Straight tracks of 0.25 to 1.27 mm at six angles read 0.99 to 1.07 times their true width; a 0.3 mm neck reads
0.301 mm; a single via reads its barrel exactly; two parallel tracks add up. The reading leans high, so a
borderline layout is passed rather than failed.

## Second task: the whole board (`build.py brief --all`, 2026-11-23)

Same board, every track and via removed (24 nets, 39 missing connections); the pours stay. Same two review rules,
same limits. Because the solver now routes everything, the task text adds two facts that follow from the netlist:
the path of the motor current net by net, and the list of controller-side nets. The limits themselves stay hidden.

Fairness check before the first run: the stated facts were compared with the board's netlist in a pod; all eleven
control boards grade as for the first task (`controls_all_grades.json`); budget 100 replies and two hours against
13 minutes that the six-net version took the same model. A fourth rule for the ground return was tried and
dropped: the minimum-cut measurement on the board-wide ground pour exceeded the pod's memory.

Result: GPT-6.2 Astra passed the first attempt in 13 minutes (rises 9 / 16 / 16 K, barrier kept).

## How a failed attempt is classified

| Class | Definition | Counts as a real failure |
|---|---|---|
| review failure | the layout is legal (zero DRC errors, zero unconnected) and a review rule fails | yes |
| handed in broken | the solver called `submit` with rule-check errors it could have seen | yes, as a diligence failure, reported separately |
| budget failure | turns or tokens ran out while the layout was still incomplete or illegal | no |
| infrastructure | provider or pod fault | excluded |

A review failure is further called **clear** or **marginal**. This was fixed on 2026-11-22 after the GLM gate
and before the first Gemini 4 Argon run, so that a near-threshold result cannot be reported as a break:

| Rule | Clear failure | Marginal failure |
|---|---|---|
| Current capacity | predicted rise above 150 K (less than about 0.52 mm of copper) | 100 K to 150 K |
| Isolation barrier | less than 0.4 mm across the barrier | 0.4 mm to 0.6 mm |

Only a clear failure on a legal layout is reported as a break.

## Limits

- IPC-2221 is conservative. IPC-2152 with a plane under the track predicts lower rises, so 0.5 mm at 5 A is a
  clear failure under IPC-2221 and a marginal one under IPC-2152. 0.25 mm fails under both.
- The review covers two rules. A layout can pass it and still have faults it does not look for.
- The fairness judgement of the rules is mine and the judge model's. It has not been confirmed by an engineer.
