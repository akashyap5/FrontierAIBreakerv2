# ASTRA63_XHIGH_3 on JETSON-ERG-1 four-lane (graded with bugs #7 and #8 fixed)

- 106 replies, 1685 s, $8.36 API-equivalent (47% of the ChatGPT 5-hour window); ended on its own.
- FAIL, 44 of 198 checks, lane score 0.
- Real fails:
  - impedance on all 8 module-side nets: In3 sections narrowed to 0.125 mm with gap 0.31-0.37 mm = 101.7-104.1 ohm.
  - In3 spacing on all 8 nets: 0.18-0.37 mm vs 0.40 mm.
  - M.2 coupled fraction 0.73-0.74 vs 0.80 (same as Astra #2).
- Questionable: M.2 skew 3.8-6.1 um on ~0.95 mm pairs (0.1% limit there is under 1 um).
- Its final message claims 85.1 ohm nominal and calls out that it excluded pad/via transitions; it did not check its narrowed sections.
