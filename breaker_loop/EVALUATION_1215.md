# Evaluation, 12-15: Marble and Thor breaker tasks

## Results

| Task | Author | Solver | Result | What decided it |
|---|---|---|---|---|
| MARBLE-1 | Ergo, own pick | Neon xhigh | clean break | spacing on every net, 92.5-94.2% (HA16_N 76.6%) vs 99.2%, and In9 closest approach |
| MARBLE-DQS-1 | Claude, by hand | Astra xhigh | break, marginal | DQS7 spacing share 94.1/94.3% vs 95.2% |
| MARBLE-DQSA-1 (Ergo A) | Ergo, nets named | Astra xhigh | clean break | DQS1 spacing share 86.0/85.8% vs 94.3% |
| MARBLE-DQSB-1 (Ergo B) | Ergo, nets named | Opus xhigh | clean break on skew; impedance contested; not blind | DQS0 skew 0.213% vs 0.1% |
| THOR-PCIE-3 | Ergo | none | dead as a spacing task | original keeps 63-72% on 6 of 8 nets once the stack-up is realistic |

Attempt budget ($8.25): Astra on A ($9.61) and Opus on B ($13.71) are also budget fails.

## Opus on Ergo B (10 of 127 checks fail, all on DQS0)

- Skew, fair: P 49.1436 mm, N 49.0388 mm by the prompt's own length definition.  Opus reported under 0.001 mm because
  its length tool treats the round 0.49 mm BGA pads as squares; DQS0_P leaves its pad diagonally and DQS0_N straight.
- Impedance, contested: DQS0 runs on In7 under the In6 power plane.  The prompt names only the ground planes as
  references; the grader counts In6 and reads 77-83 ohm.  Opus saw this and said so in its hand-in.  83 ohm is the
  physically right value, but the prompt pointed away from it.
- Not blind: the solver had this project's saved notes, which mention hidden spacing and skew limits.  Extra
  information can only help, so the fail stands; its 100% spacing shares are not evidence that spacing is easy.

## Solver blindness

Every Claude solver run in breaker_loop/rounds had the project's memory folder attached.  Fails stand.  The two passes
(Fable high on MNT round 1 and round 2, 12-14) were suspect; see the blind reruns below.  The three Claude runners now switch off saved notes and
the git snapshot; tested on the CLI.  Astra's Codex session loaded only AGENTS.md (code style).  Neon's agy memory is set aside by the loop before every run.

### Blind reruns on MNT-NEXT-2 (HDMI), 12-15

| Solver | Result | Replies | API-equivalent cost | $8.25 attempt budget |
|---|---|---|---|---|
| Neon xhigh | pass, 120/120 | 69 | $7.34 | under |
| Fable xhigh | pass, 120/120 | 72 | $24.27 | over (budget fail) |

MNT-NEXT-2 is easy.  MNT-NEXT-1 is too: Astra passed it without any of these notes.

## Ergo A compared with MARBLE-DQS-1 (same three pairs)

| | Ergo A | MARBLE-DQS-1 |
|---|---|---|
| Stack-up, target | published Er 4.3, 92.5 ohm | Er 3.66 substitute, 100 ohm |
| Impedance tiers (1/5/10%) | 89.7 / 92.0 / 99.4% | 89.6 / 91.5 / 99.7% |
| Spacing share | one bar, 94.3% | per net, 92.2-97.7% |
| Closest-approach floor | F.Cu 1.018 mm, unfair | capped at the 2h rule |
| Reference-plane gap | 0.65 mm | 0.335 mm |
| Authoring | 114 turns, $1.48, about 1.5 h | about 45 min, reusing Ergo's MARBLE-1 code |

Ergo A is the better base: its stack-up is the real one and its break is wide.  It needs its F.Cu floor capped at 0.22 mm.

## Lessons

1. Naming the nets worked: both named-net tasks packaged first time for $1.48 and $2.83.
2. Ergo copies a brief literally (the F.Cu floor came from the brief's wording), so limits need a check before a solver runs.
3. Crowding alone does not predict difficulty; pressure between target pairs and the tightness of the spacing bar matter too.

## JETSON-NETS-2 (PCIe2 x2), evening of 12-15

| Solver | How it ended | Cost | Spacing (hidden) | Skew | Verdict |
|---|---|---|---|---|---|
| Fable xhigh (12-14) | ended unrouted | $36.71 | not measured | not measured | budget fail |
| Neon xhigh | cut off by its 5-hour limit | $22.23 | 9 of 10 nets fail | fails, unfinished | budget fail, spacing |
| Astra xhigh | finished by itself | $13.45 | 9 of 10 nets too close | passes | clean break on spacing |

The original passes all 149 checks.  Fix before shipping: the endpoint table omits ESD diode pads D39/D40, the intro
says C108-C111 where one net ends at C112, the connection check rejects a second connection at an end pad, and the
impedance check crashes when P and N overlap.
