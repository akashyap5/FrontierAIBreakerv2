# Picking a breaker target group (draft 12-15, to refine with the user)

What we learned from the Thor and Marble rounds about which net groups make hard tasks.  Ergo's own
strategies (P1-P5) are in `NET_PICKING.md`; this file is the operator's measured version.

## 1. Measure every candidate group before choosing

For each differential group on the board, measure on the original routing:

| Measure | How | Why |
|---|---|---|
| Length per net, layers, via count | track and via copper of the group | long inner routes with layer changes leave more to get wrong |
| Foreign crowding | share of each net's length with a signal track within 1.0 mm on the same layer, counting only copper that stays in the starter (not GND, not the partner, not any other target net); length-weighted average | the solver must thread between copper it cannot move |
| Gold pass | the final grader's checks on the original: skew, spacing share, closest approach, reference plane, impedance tiers | a solution must exist |

Screen on a cached extract of tracks, vias and pads near the route (sample at 0.05-0.1 mm); run the
full grader only on the two or three best candidates.

## 2. Rank

1. Gold passes every check (spacing tiers at 95% or more of each net's checked length).  Skew may be tiered
   too (user, 12-15): a pair whose original exceeds 0.1% gets its own limit, the original's skew rounded up
   to the next 0.01%, and only up to 0.3% of the pair length; above that the pair is not eligible.
2. Foreign crowding about 45% or more.  Evidence so far:

   | Task | Crowding | Result |
   |---|---|---|
   | THOR-PCIE-1 (M.2 RX + clock) | 52% | broke Fable and Astra |
   | THOR-PCIE-2 (M.2 TX + clock) | 47% | broke Neon |
   | THOR-PCIE-3 (expansion PCIe, discarded) | 33% | Astra passed in 26 min |
   | MARBLE-1 (FMC2 HA bus) | about 24% | Neon running (easier-task run) |
   | MARBLE-DQS-1 (DDR3 DQS0/1/7, hand-made) | about 62% | Astra running |

3. Then prefer long inner-layer sections with layer changes, a spacing share between 95% and 99% (tight
   but met), and a clock or strobe that is the longest route (P2, P5).

## 3. Avoid

- Self-packed buses: high crowding only from the other target pairs, which the blackout removes
  (MARBLE-1's HA bus: 96-100% counting each other, 24% against starter copper).
- Roomy expansion or connector links (THOR-PCIE-3).
- Groups whose original misses the target impedance on most of its length: the impedance tiers collapse
  to 0% and test nothing; never tune Er or thickness to fix this.
- Tuning the stack-up to make a check pass on the original.

## 4. Grader checks to review before any solver run

- Closest-approach floors must not exceed the layer's 2h requirement.  Ergo A (MARBLE-DQSA-1) set an F.Cu floor of
  1.018 mm (the original's outer-layer gap) against a 0.22 mm rule; MARBLE-1 set In7 at 0.265 mm against 0.22 mm.
- The share measure should match across graders: the same DQS7 route scored 94.1% on MARBLE-DQS-1's grader and 100%
  on Ergo A's.
- Breaks on a hidden limit count only if they survive the corrected limits.
- The prompt must name every plane the impedance check counts, power planes included.  Ergo B's prompt lists only the
  five ground planes, but its grader also counts In6 (power) above In7; Opus sized DQS0 without In6 and failed.
- "Package ok" in the loop log does not mean the original passes: read the calibration list (THOR-PCIE-3, 12-15).
- A realistic stack-up comes first, then eligibility: THOR-PCIE-3's DP1 met the 95% spacing bar only on a PTFE stack-up.

## 5. Open questions

- Is 45% the right crowding bar?  Only five data points so far.
- Does crowding predict difficulty for every model, or mostly for Astra?
