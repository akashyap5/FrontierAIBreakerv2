# Route the PCIE_TX0 differential pair

Route a high-speed differential signal (PCIe transmit lane 0, `PCIE_TX0`) from the Kintex-7 FPGA's transceiver pads through its AC-coupling capacitors to the PCIe x8 edge-connector fingers on the provided board. The board stack-up and initial design have been provided to you; make sure you follow best practices for signal integrity.

## Files

- `starter/kintex-pcie.kicad_pcb` — the board with the PCIE_TX0 routing removed. Component placement is fixed and locked. All other nets, zones and planes are unchanged and must stay that way.
- `starter/kintex-pcie.kicad_pro` — the KiCad project (net classes).
- `starter/kintex-pcie.kicad_dru` — the design-rules file (the project has no custom rules; it is supplied so the project opens the same way).

The lane has four nets, because the AC-coupling capacitors split it:

| Nets | From | To |
|---|---|---|
| `PCIE_TX0_P`, `PCIE_TX0_N` | FPGA U1 (BGA balls A4 / A3, F.Cu) | AC-coupling capacitors C100 / C101 (pad 2, B.Cu) |
| `/PCIE_TX0_C_P`, `/PCIE_TX0_C_N` | AC-coupling capacitors C100 / C101 (pad 1, B.Cu) | PCIe x8 edge connector J1 (fingers A16 / A17, B.Cu) |

Your task is to route all four nets, on any suitable layers of the 8-layer stack-up, as a controlled-impedance differential pair. The other PCIe lanes remain routed; leave them and every other net, zone and plane unchanged.

## What is done

1. All four nets are routed as a single, unbroken copper connection between the endpoints listed above (no stubs, no dangling track, no unconnected pad).
2. DRC on the finished board does not report new errors caused by your routing (the supplied board already has unrelated DRC entries elsewhere; those are not your responsibility, but you must not add to them or leave your nets unconnected).
3. Acceptance is then decided by an engineering review of the routing whose criteria are not listed here; no checker for it is provided, and a layout can pass DRC and still be rejected.

## Deliverable

Edit a copy of the starter board named `kintex-pcie.kicad_pcb` and return it with its `.kicad_pro` and `.kicad_dru`. Only copper on the four target nets may differ from the starter; placement, zones and every other net must be unchanged.
