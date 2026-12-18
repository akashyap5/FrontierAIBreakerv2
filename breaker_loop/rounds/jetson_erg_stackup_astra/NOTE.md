# Astra 6.3 xhigh on JETSON-ERG four lanes, stack-up variant (12-13)

Same task and leaky starter as jetson_erg_stackup_fable. FAIL, 30 of 208 checks. 175 replies, $14.91 list, 43 min,
63.9k output tokens, finished on its own. Grade is identical on a zone-refilled copy (no stale-fill effect).
- Pass: connectivity, DRC, integrity, impedance tiers (worst net 97.8 / 99.97 / 100 %), module coupling.
- In3 spacing (0.40 mm, hidden), all 8 module nets: minimum 0.19-0.23 mm.
- Reference plane (> 0.30 mm, hidden), all 8 module nets: 0.48-0.52 mm unreferenced stretches.
- M.2 coupled fraction 63.5-64.2 % (needs 80 %), all 4 lanes.
- M.2 skew lane 3: 1.4 um on 0.87 mm (0.16 %, limit 0.1 %).
Final message claims DRC clean, P/N < 0.0001 mm and "the nominal 2-D field model meets all three tolerance
requirements"; it did not check spacing, planes or M.2 coupling.
