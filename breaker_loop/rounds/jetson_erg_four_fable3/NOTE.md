# FABLE_XHIGH_3 on JETSON-ERG-1 four-lane (graded with bugs #7 and #8 fixed)

- 82 replies, $47.15, 9863 s; ended on its own.
- FAIL, 29 checks, lane score 0.
- Real fails:
  - impedance on all 8 module-side nets: 6 In3 skew-tuning sections at w 0.14 / gap ~0.355 mm = 99.1-99.4 ohm.
  - spacing on TX2_N: 0.252 mm on In3 to a foreign track (needs 0.40); Fable's message admits this.
- Marginal or questionable:
  - reference_plane on TX0_P/N 0.306 mm and TX2_P 0.344 mm vs 0.3 mm (pad-void stretch; fan-out exemption still open).
  - skew on all four M.2 pairs: 2.8-4.2 um on ~0.92 mm pairs. The 0.1% rule makes the limit ~0.9 um there,
    which no real design would need; this fail exists only because the pairs are so short.
- Even dropping the questionable checks, impedance fails every lane, so the verdict stays FAIL.
