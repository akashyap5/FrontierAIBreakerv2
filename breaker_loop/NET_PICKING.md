# Net-picking strategies from the Thor loop (thor_pcie_r2)

## Net picking

Strategies are kept like levers.  `notes/NET_PICKING.md` does not exist, so P1 starts from the loop rule; P2-P5
are new.  Counts follow `notes/JETSON_BREAK_LEVERS.md`: a pick "holds" when the target is a dense/foreign-
traffic/clock/inner-layer/etc. group that broke a model, broken / used over graded runs.  Earlier targets were
measured on the boards available: JETSON-ERG-1 and JETSON-NETS-1 on the Orin gold boards, THOR-PCIE-1 on the
Thor starter board and its final grader (before this round, the three earlier targets were the context tasks).

- **P1: choose dense areas.**  Pick a group whose route runs through a dense, crowded part of the board.
  Record: aggregate 5/5; Fable 5.2 3/3 (xhigh 2/2, high 1/1); Astra 6.3 xhigh 1/1; Neon xhigh 1/1.
  Evidence: all four earlier targets (JETSON-ERG-1 TX, JETSON-NETS-1 RX+clock, THOR-PCIE-1 RX+clock) have
  hundreds of foreign signal nets in the route bounding box, and every one broke at least one model.  Density
  alone is not sufficient (MNT-NEXT-1 was sparse and passed), so P1 is necessary but not discriminating.
- **P2: choose a group with an in-blackout reference clock on an inner layer.**  Picks the long clock plus its
  data group where the clock is the longest route, changes layers, and sets a tier or spacing limit.  Record:
  aggregate 3/3; Fable 5.2 2/2 (high 1/1, xhigh 1/1); Astra 6.3 xhigh 1/1; Neon xhigh 1/1.  Evidence:
  JETSON-NETS-1 (clock worst 5% tier and skew; all three failed), THOR-PCIE-1 (clock worst 5/10% tiers and
  spacing; both failed on clock/broadside), and the original's clock is the tightest tier here.
- **P3: choose the other side of the same AC-coupling capacitors.**  Pick the still-unrouted module-side half
  of a link whose M.2 half or receive side already broke a model, leaving the finished half as foreign
  traffic.  Record: aggregate 2/2; Fable 5.2 1/1 (xhigh); Neon 1/1; Astra 6.3 xhigh 1/1.  Evidence:
  JETSON-ERG-1's module-side 16-net TX group broke Fable and Neon; JETSON-NETS-1's 10-net RX+clock group broke
  all three.  Both are capacitor-split groups.  This is the strategy used for the TX side here after
  THOR-PCIE-1 used the RX side of the same physical link (one prior target on this group).
- **P4: choose a route whose original has a near-1x hidden 2h spacing point.**  Pick the group whose gold's
  worst rule-18 ratio is closest to 1.0, so the original passes but a packed copy fails.  Record: aggregate
  4/4; Fable 5.2 2/2 (xhigh); Astra 6.3 xhigh 1/1; Neon 1/1.  Evidence: JETSON-NETS-1 worst 1.73, THOR-PCIE-1
  worst 1.141, this group's worst 1.0795/1.141; all broke on spacing/broadside or clock impedance.  Earlier
  Orin TX spacing (2.0547) still broke Fable, so the threshold for "near" is < 2.1.
- **P5: choose a short-outer-layer group plus a long inner-layer clock, not an all-inner bundle.**  Pick a
  group where data nets are short F.Cu/B.Cu routes and only the clock needs a long inner-layer section.  The
  data lanes are copyable-looking while the clock is the discriminator.  Record: aggregate 2/2; Fable 5.2
  1/1 (high, THOR-PCIE-1) and 1/1 (xhigh, JETSON-NETS-1); Astra 6.3 xhigh 1/1; Neon xhigh 1/1.  THOR-PCIE-1
  is the direct precedent: data RX passed both models, the clock failed both.

This round's pick combines **P1 + P2 + P3 + P4 + P5**: a dense M.2 corridor, an in-blackout In5 clock, the
module side of the same AC-coupled TX group whose receive side was THOR-PCIE-1, a near-1x original spacing
point, and short outer TX routes around one long inner clock.

