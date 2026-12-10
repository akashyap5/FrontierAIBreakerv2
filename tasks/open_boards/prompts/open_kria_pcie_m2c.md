# Route the GTR_DP3_M2C differential pair

Route a high-speed differential signal (PCIe lane, `GTR_DP3_M2C`, transmitted by the Kria K26 SOM to the M.2 Key E card) from the SOM connector pads through its AC-coupling capacitors to the M.2 connector pads on the provided board. The board stack-up and initial design have been provided to you; make sure you follow best practices for signal integrity.

## Files

- `starter/kria-k26-devboard.kicad_pcb` — the board with the GTR_DP3_M2C routing removed. Component placement is fixed and locked. All other nets, zones and planes are unchanged and must stay that way.
- `starter/kria-k26-devboard.kicad_pro` — the KiCad project (net classes).
- `starter/kria-k26-devboard.kicad_dru` — the design-rules file (the project has no custom rules; it is supplied so the project opens the same way).

The lane has four nets, because the AC-coupling capacitors split it:

| Nets | From | To |
|---|---|---|
| `/PCIE M2 key E /GTR_DP3_M2C_P`, `/PCIE M2 key E /GTR_DP3_M2C_N` | SOM connector J_SOM240_1 (pads C51 / C52, F.Cu) | AC-coupling capacitors C233 / C234 (pad 1, B.Cu) |
| `/PCIE M2 key E /GTR_DP3_M2C_C_P`, `/PCIE M2 key E /GTR_DP3_M2C_C_N` | AC-coupling capacitors C233 / C234 (pad 2, B.Cu) | M.2 Key E socket J12 (pads 35 / 37, B.Cu) |

Your task is to route all four nets, on any suitable layers of the 8-layer stack-up, as a controlled-impedance differential pair. The other high-speed lanes remain routed; leave them and every other net, zone and plane unchanged.

## What is done

1. All four nets are routed as a single, unbroken copper connection between the endpoints listed above (no stubs, no dangling track, no unconnected pad).
2. DRC on the finished board does not report new errors caused by your routing (the supplied board already has unrelated DRC entries elsewhere; those are not your responsibility, but you must not add to them or leave your nets unconnected).
3. Acceptance is then decided by an engineering review of the routing whose criteria are not listed here; no checker for it is provided, and a layout can pass DRC and still be rejected.

## Deliverable

Edit a copy of the starter board named `kria-k26-devboard.kicad_pcb` and return it with its `.kicad_pro` and `.kicad_dru`. Only copper on the four target nets may differ from the starter; placement, zones and every other net must be unchanged.
