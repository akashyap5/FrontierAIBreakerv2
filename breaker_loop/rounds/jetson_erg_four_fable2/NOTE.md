# FABLE_XHIGH_2 on JETSON-ERG-1 four-lane (graded with bugs #7 and #8 fixed)

- 74 replies, $35.77, 7341 s; ended on its own.
- FAIL, 24 of 212 checks, lane score 0.
- Passes: connectivity, DRC, skew (max 0.014 mm), coupled fraction (>= 0.979), In3 spacing, M.2-side impedance (84.8 ohm).
- Fails:
  - impedance on all 8 module-side nets: 6 In3 sections at w 0.135 / gap ~0.36 mm = 100.8 ohm.
    These are Fable's own skew-tuning bumps on the N track; its final message says its solver put them near 100 ohm.
  - reference_plane on all 8 module-side nets: 0.497 mm unreferenced against a 0.3 mm limit.
    This is the B.Cu stretch from the last via to the AC capacitor (x ~127.2-127.6 mm), over the starter's
    capacitor-pad voids. (Corrected: an earlier version said the J15 side.)
    Other boards in this round passed this check, so the via could have been placed closer.
    Whether fan-out stretches over pad voids get an exemption is still the user's open policy question.
