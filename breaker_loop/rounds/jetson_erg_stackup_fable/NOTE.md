# Fable 5.2 xhigh on JETSON-ERG four lanes, stack-up variant (12-13)

Task: tasks/_ergo_night/jetson_erg_four_stackup (outer prepreg 0.086 mm, In3 Er 3.80, tiered impedance rule stated in
the prompt, rule 28 fan-out zones). Gold passes 227/227. Starter still had the blackout leak (stale GND fill voids).

Result: FAIL, 31 of 208 checks. 60 replies, $35.80 reported, 108 min, finished on its own.
- Pass: connectivity, DRC (no new violations), integrity, impedance tiers (e.g. 99.7 % within 1 %), coupling 98.5-99.1 %.
- In3 spacing (2h = 0.40 mm, hidden), all 8 module nets: lane to lane ~43 mm of samples below 0.40 (min 0.188 mm);
  beside PCIE1_CLK_N min 0.164 mm; beside PCIE1_TX0_N 0.295 mm. Fable's own report named 0.175 mm pair-to-pair and
  0.13 mm to other copper as "tight spots".
- Reference plane (> 0.30 mm unreferenced, hidden): 6 nets on B.Cu at the via/capacitor end (0.31-0.37 mm) and TX1_N on
  F.Cu (0.66 mm). TX2_P's In3 fail (0.48 mm) came from the stale starter fills: it clears after a refill (the grader reads
  saved fills, against master rule 16). Fable did not refill before saving.
- M.2 skew (0.1 % incl. vias, hidden): 2.7-4.0 um on 0.85 mm pairs. Fable: length and delay cannot both be zero across
  the layer change; it split the difference.
Board: run out/deliverable. Failure map data: scratchpad failmap/fable_stk1.json.
