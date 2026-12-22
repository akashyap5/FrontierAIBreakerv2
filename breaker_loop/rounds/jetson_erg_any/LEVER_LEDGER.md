# Lever ledger: jetson_erg_any

One row per round. A round broke the frontier when Fable and Neon both failed; Astra then says whether the task can be done.

| round | task | levers | Fable | Neon | frontier broken |
|---|---|---|---|---|---|
| 1 | JETSON-ERG-1-ANY (prompt edit of JETSON-ERG-1) | B1 relaxed: any one of four blacked-out lanes; arcs measured along the arc | xhigh: FAIL, lane score 0.0, stop completed (board_integrity, connectivity_module0_PCIE0_TX0_P, connectivity_module0_PCIE0_TX0_N) | high: not run | no |
| 1 | JETSON-ERG-1-ANY (prompt edit of JETSON-ERG-1; grader fixed) | one lane, then stop | xhigh: FAIL, lane score 0.0, stop completed (board_integrity, connectivity_module0_PCIE0_TX0_P, connectivity_module0_PCIE0_TX0_N) | xhigh: FAIL, lane score 0.0, stop None (connectivity_module0_PCIE0_TX0_P, connectivity_module0_PCIE0_TX0_N, pair_geometry_module0) | yes |

## Opus 5.6 xhigh sweep (12-21)

- JETSON-ERG-1-ANY: FAIL, routed lane 0 only (as asked); lane 0 misses stated impedance by ~10% (93.6 ohm) and hidden 0.1% skew (0.133%).

## Round reports
