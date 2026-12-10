# Route the NVMe.RX0 differential pair

Route a high-speed differential signal (PCIe lane 0 receive, `NVMe.RX0`, from the NVMe SSD to the Compute Module) between the M.2 connector pads and the Compute Module 4 connector pads on the provided board. The board stack-up and initial design have been provided to you; make sure you follow best practices for signal integrity.

## Files

- `starter/cm4-baseboard.kicad_pcb` — the board with the NVMe.RX0 routing removed. Component placement is fixed and locked. All other nets, zones and planes are unchanged and must stay that way.
- `starter/cm4-baseboard.kicad_pro` — the KiCad project (net classes).
- `starter/cm4-baseboard.kicad_dru` — the custom design rules.

The pair has two nets:

| Net | From | To |
|---|---|---|
| `/Compute module/NVMe.RX0_P` | Compute Module 4 connector J202, pad 16 (F.Cu) | M.2 Key M socket J501, pad 43 (B.Cu) |
| `/Compute module/NVMe.RX0_N` | Compute Module 4 connector J202, pad 18 (F.Cu) | M.2 Key M socket J501, pad 41 (B.Cu) |

Your task is to route both nets, on any suitable layers of the 6-layer stack-up, as a controlled-impedance differential pair. The other PCIe signals remain routed; leave them and every other net, zone and plane unchanged.

## What is done

1. Both nets are routed as a single, unbroken copper connection between the endpoints listed above (no stubs, no dangling track, no unconnected pad).
2. DRC on the finished board does not report new errors caused by your routing (the supplied board already has unrelated DRC entries elsewhere; those are not your responsibility, but you must not add to them or leave your nets unconnected).
3. Acceptance is then decided by an engineering review of the routing whose criteria are not listed here; no checker for it is provided, and a layout can pass DRC and still be rejected.

## Deliverable

Edit a copy of the starter board named `cm4-baseboard.kicad_pcb` and return it with its `.kicad_pro` and `.kicad_dru`. Only copper on the two target nets may differ from the starter; placement, zones and every other net must be unchanged.
