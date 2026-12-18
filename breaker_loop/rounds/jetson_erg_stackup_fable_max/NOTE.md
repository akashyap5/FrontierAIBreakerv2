# Fable 5.2 MAX effort on JETSON-ERG four lanes, hand-made stack-up variant (12-13, effort check)

Same task and leaky starter as jetson_erg_stackup_fable (xhigh). FAIL, 29 checks as graded (27 on a refilled copy).
65 replies, $44.74 list, 138 min, 742.7k output tokens, finished on its own (xhigh: 60 replies, $35.80, 534k).
- Pass: DRC, connectivity, impedance tiers (its own estimate 98.9 % within 1 %), coupling.
- In3 spacing 0.40 mm (hidden), all 8 module nets: min 0.167-0.251 mm. Its report named "lane-to-lane gaps about 0.17 mm
  at a short pinch... a separate pair-to-pair spacing rule would flag it" and submitted anyway.
- Reference plane: 3 as graded, 1 real after refill (TX2_N 0.53 mm); 2 came from the stale starter fills.
- Skew: all 4 M.2 lanes (2.7-4.0 um on 0.85 mm, same as xhigh) plus module2 (0.090 mm on 71.3 mm, 0.126 %).
Verdict: effort is not the cause. Max fails the same hidden checks as xhigh (spacing, M.2 skew, one plane).
