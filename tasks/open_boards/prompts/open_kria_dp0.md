# Route the GTR_DP0_M2C differential pair

Route a high-speed differential signal (DisplayPort main-link lane 0, `GTR_DP0_M2C`, transmitted by the Kria K26 SOM) from the SOM connector pads to the lane's AC-coupling capacitors on the provided board. The board stack-up and initial design have been provided to you; make sure you follow best practices for signal integrity.

## Files

- `starter/kria-k26-devboard.kicad_pcb` — the board with the GTR_DP0_M2C routing removed. Component placement is fixed and locked. All other nets, zones and planes are unchanged and must stay that way.
- `starter/kria-k26-devboard.kicad_pro` — the KiCad project (net classes).
- `starter/kria-k26-devboard.kicad_dru` — the design-rules file (the project has no custom rules; it is supplied so the project opens the same way).

The pair has two nets:

| Net | From | To |
|---|---|---|
| `/Display Port/GTR_DP0_M2C_P` | SOM connector J_SOM240_1, pad B57 (F.Cu) | AC-coupling capacitor C8, pad 1 (F.Cu) |
| `/Display Port/GTR_DP0_M2C_N` | SOM connector J_SOM240_1, pad B58 (F.Cu) | AC-coupling capacitor C9, pad 1 (F.Cu) |

Your task is to route both nets, on any suitable layers of the 8-layer stack-up, as a controlled-impedance differential pair. The capacitor-to-connector side of the lane and the other DisplayPort lanes remain routed; leave them and every other net, zone and plane unchanged.

## What is done

1. Both nets are routed as a single, unbroken copper connection between the endpoints listed above (no stubs, no dangling track, no unconnected pad).
2. DRC on the finished board does not report new errors caused by your routing (the supplied board already has unrelated DRC entries elsewhere; those are not your responsibility, but you must not add to them or leave your nets unconnected).
3. Acceptance is then decided by an engineering review of the routing whose criteria are not listed here; no checker for it is provided, and a layout can pass DRC and still be rejected.

## Deliverable

Edit a copy of the starter board named `kria-k26-devboard.kicad_pcb` and return it with its `.kicad_pro` and `.kicad_dru`. Only copper on the two target nets may differ from the starter; placement, zones and every other net must be unchanged.
