# Open boards for PCIE-1-style routing tasks: scout (12-03)

Rules applied: the licence must allow derivative use (no NC, no missing licence); the board file must open in the pod's
KiCad 9.0.2; the high-speed pairs must actually be routed in the published board. "Stack-up" says whether the
board file carries a real fabrication stack-up. This matters because the grader field-solves impedance from the file:
KiCad's default stack is an even split of FR4 and gives meaningless impedance values.

Surveys were run on the published files with `pair_survey`-style text parsing (scratch script
`survey_pairs.py`, any KiCad 5–9 format) and, for the chosen boards, with pcbnew on a pod.

## Outcome

Best board: **Antmicro CM4 baseboard**. It is KiCad 9 native, has a real fabrication stack-up with named impedance
classes, and is 31 MB, so it is safe on a 2 GB pod. Its PCIe pair passes the PCIe limit with no special allowances.
The one task is `tasks/open_cm4_nvme_rx0/`.
The scope changed to one task only after `tasks/open_kria_dp0/` had already been built and verified. That bundle is
left in place as an extra, pending a decision on whether to keep or delete it. It is weaker than CM4: the board was
converted from KiCad 7, it is 59 MB, the DisplayPort tolerance source is a TI guide, and its reference-plane limit
uses the x4 1.00 mm allowance.

## Candidates

| Board | Repo | Licence | Board file (opens in KiCad 9?) | HS pairs routed? | Stack-up in file | Verdict |
|---|---|---|---|---|---|---|
| Antmicro Jetson Nano baseboard | github.com/antmicro/jetson-nano-baseboard | Apache-2.0 | 20241229, KiCad 9 (yes) | yes: PCIe x4 + x1, HDMI TMDS x4, USB3 SS, 14+ CSI, eDP | **default even split** (7 x 0.1857 mm FR4, er 4.5) | passes the scout, but not used: Ergo's authoring run is building NANO-HDMI-1 on it (already cloned there by that session), and impedance on its file stack-up is not meaningful |
| Antmicro Jetson Xavier NX baseboard | github.com/antmicro/jetson-xavier-nx-baseboard | — | — | — | — | **repo does not exist** (GitHub 404); no other Xavier NX baseboard under antmicro/ |
| Antmicro Zynq video board | github.com/antmicro/zynq-video-board | Apache-2.0 | **Altium** (SchDoc + Gerbers), no KiCad board | n/a | n/a | fails: no KiCad file |
| Antmicro signal-integrity test board | github.com/antmicro/signal-integrity-test-board | Apache-2.0 | 20211014, KiCad 6 (yes) | only test coupons (`/DIFF_P/N`, 55 mm on F.Cu between SMA footprints J11–J14) | — | fails: test structures, no interface or standard |
| Raspberry Pi CM4 IO board | datasheets.raspberrypi.com/cm4io/CM4IO-KiCAD.zip | **none in the zip** | KiCad 6 (CM4IOv5) | (not surveyed) | — | excluded: no licence |
| Raspberry Pi CM5 IO board | datasheets.raspberrypi.com/cm5/… (KiCad zip URLs tried: 404) | — | — | — | — | not found |
| piotr-binkowski/kintex-pcie-board | github.com/piotr-binkowski/kintex-pcie-board | Apache-2.0 | 20211014, KiCad 6 (yes; saved once by 9.0.2) | yes: PCIe x8 (RX on F.Cu, TX via-in-pad -> B.Cu -> AC caps -> fingers), REFCLK, DDR2 | **default even split** (7 x 0.1857 mm FR4) | passes the scout. **Built, then dropped**: gold TX0 field-solves at 107.8 ohm on the file stack-up and fails PCIe 85 ohm +/-15 %. Fitting the limit to gold would break the rules (details below) |
| OrangeCrab | github.com/orangecrab-fpga/orangecrab-hardware (gregdavill/OrangeCrab redirects here) | CERN-OHL-1.2 (README; no root LICENSE) | 20171130, KiCad 5 (opens) | only USB 2.0 (30 mm) | — | fails: no high-speed interface pair |
| ButterStick | github.com/butterstick-fpga/butterstick-hardware (gregdavill/ButterStick redirects) | CERN-OHL-1.2 | r1.0: 20211014, KiCad 6 (yes) | yes: SYZYGY transceiver lanes, DDR3 CK/DQS, Gigabit MDI, USB | not checked | passes; SYZYGY lanes have no PCIe/USB/HDMI-class standard. Reserve |
| OLIMEX A64-OLinuXino | github.com/OLIMEX/OLINUXINO | **no licence file** (GitHub: none; README only says "permissive") | rev H: 20171130, KiCad 5 | yes: HDMI (41–45 mm), MIPI DSI (105–113 mm), USB | — | excluded: no licence file |
| OLIMEX RK3588-OLinuXino | github.com/OLIMEX/RK3588-OLinuXino | — | — | — | — | **repo does not exist** (404) |
| MNT Reform motherboard 3.0 | source.mnt.re/reform/reform (`reform2-motherboard30-pcb`) | CERN-OHL-S-2.0 (reciprocal; derivatives allowed) | 20240108, KiCad 8 (yes) | yes: HDMI (126 mm), USB3 SS (106–122 mm), PCIe (40–85 mm), DSI, ETH | **looks default** (5 x 0.274 mm FR4), no impedance net classes | passes the scout; impedance on its file stack-up is doubtful. Reserve |
| HackRF One | github.com/greatscottgadgets/hackrf | GPL-2.0 | 20211014, KiCad 6 | only analog baseband I/Q pairs (17–31 mm) | — | fails: no high-speed digital pair |
| Cynthion | github.com/greatscottgadgets/cynthion-hardware | CERN-OHL-P-2.0 | 20221018, KiCad 7 (yes) | USB 2.0 HS pairs (TARGET_C_D+/- 28 mm on F.Cu) | not checked | passes; USB 2.0 only, short. Reserve |
| ULX3S | github.com/emard/ulx3s | MIT-style (LICENSE.md: keep the logotypes on the silkscreen) | 20221018, KiCad 7 (yes) | USB 2.0 (~50 mm), GPDI (HDMI-like) only 5–7 mm to its caps | — | weak: GPDI pairs too short |
| **Antmicro CM4 baseboard** (not on the list) | github.com/antmicro/cm4-baseboard | Apache-2.0 | 20241229, KiCad 9 (native) | yes: NVMe PCIe x1, HDMI x4, CSI x2, DSI, ETH, USB | **real** (PR2116 / PR1080 / FR4-Improved, 6 layers) and named impedance classes (`90Ohm-diff_PCIe2.0`, `100Ohm-diff_HDMI`) | **chosen: CM4-NVME-RX0** |
| **Antmicro Kria K26 devboard** (not on the list) | github.com/antmicro/kria-k26-devboard | Apache-2.0 | 20221018, KiCad 7 (yes; saved once by 9.0.2, 54 -> 59 MB, 612 MB peak RSS on load) | yes: PS-GTR lanes (PCIe to M.2 Key E, DisplayPort x2, USB3 x2), REFCLKs, ETH, USB | **real** (PR2116 er 4.3 / IS400 er 3.9, 18 um inner copper, 8 layers) | **chosen: KRIA-DP0** |

Cloned (sparse, board folder only) into `third_party/open_boards/`: `cm4-baseboard`, `kria-k26-devboard` (+ `kicad9/`
conversion), `kintex-pcie-board` (+ `kicad9/`), `butterstick-hardware`, `cynthion-hardware`, `ulx3s`, `mnt-reform`
(motherboard 3.0 PCB files + LICENSES). `jetson-nano-baseboard/` was already there (cloned by another session).

## Best routed pairs per usable board

Copper length per leg (P/N), layers used, vias per leg, parts the nets touch.

**CM4 baseboard** (6 layers, real stack-up)

| Pair | mm (P/N) | Layers | Vias | Parts |
|---|---|---|---|---|
| `/Compute module/NVMe.RX0` (PCIe, 90 ohm class) | 34.3 / 34.3 | F, B | 1 / 1 | J202 (CM4 DF40), J501 (M.2 Key M) |
| `/Compute module/NVMe.TX0` | 36.6 / 36.6 | F, B | 1 / 1 | J202, J501 |
| `/Compute module/NVMe.CLK` | 34.6 / 34.6 | F, B | 1 / 1 | J202, J501 |
| `/Compute module/HDMI.D0` (100 ohm class) | 73.4 / 73.4 | F, B | 2 / 2 | J202, D707 (ESD, pad on the path), J702 |
| `/CSI/CSI1.D0` | 41.5 / 41.5 | F, B | 1 / 1 | J202, J601 |

**Kria K26 devboard** (8 layers, real stack-up)

| Pair | mm (P/N) | Layers | Vias | Parts |
|---|---|---|---|---|
| `/Display Port/GTR_DP0_M2C` (DP lane 0, SOM -> AC caps) | 49.5 / 49.5 | F, In6 | 2 / 2 | J_SOM240_1, C8, C9 |
| `/Display Port/GTR_DP1_M2C` | 49.5 / 49.5 | F, In6 | 2 / 2 | J_SOM240_1, C6, C7 |
| `/PCIE M2 key E /GTR_DP3_M2C` (PCIe, SOM -> caps -> M.2 E) | 77.1 / 77.1 + 1.6 | F, In2, B | 2 / 2 | J_SOM240_1, C233, C234, J12 |
| `/PCIE M2 key E /GTR_DP3_C2M` | 63.2 / 63.2 | F, In2, B | 2 / 2 | J12, J_SOM240_1 |
| `/USB/GTR_DP2_M2C` (USB3 to hub) | 45.3 / 45.3 | F, In4 | 2 / 2 | J_SOM240_1, C54, C55 |

**Kintex PCIe board** (8 layers, default stack-up)

| Pair | mm (P/N) | Layers | Vias | Parts |
|---|---|---|---|---|
| `PCIE_TX0` + `/PCIE_TX0_C` | 29.7 / 29.7 + 5.0 | B (via-in-pad at the BGA) | 1 / 1 | U1 (FFG676), C100, C101, J1 (x8 fingers) |
| `PCIE_RX7` | 50.9 / 50.9 | F | 0 | U1, J1 |
| `PCIE_RX0` | 37.5 / 37.5 | F | 0 | U1, J1 |
| `/REFCLK_C` | 27.4 / 27.4 | B | 0 | J1, C120, C121 |

**Jetson Nano baseboard** (default stack-up): `/Display/TMDS_D0..D2,CLK` 70.7 mm F/In3 2 vias (J15 -> AC caps);
`PCIE0_RX0..3` 66 mm B/F/In5 (J15 -> J8); `PCIE1_TX0` 30.5 mm (J15 -> J10); `/CSI/CSI_C_D0` 55.7 mm; `USBSS_RX6` 31 mm.
**MNT Reform mb 3.0** (default-looking stack-up): `HDMI_D0+/-` 125.8 mm F/In2 (U1 -> U22 -> J4); `USB1_TX` 106 mm
(U1 -> U15); `PCIE1_TX` 85 mm (U1 -> U11); `DSI_D3` 174 mm. **ButterStick r1.0**: `SYZYGY2.TX0..3` 27.8 mm F/In2
(U4 -> J5); `ETH_A..D` 24 mm.

## Why two built candidates were dropped (gold must pass a standard limit)

* **Kintex PCIE_TX0** (PCIe 85 ohm +/-15 %): gold's B.Cu microstrip (0.2032 mm / 0.2032 mm over 0.186 mm FR4)
  solves at a 107.8 ohm window mean, 22.8 ohm off (limit 12.75). The file stack-up is KiCad's default, so this says
  nothing about the real card. The grader also needed one fix for this board: a via-in-pad at a BGA ball now joins
  the pad (contact edge in the connectivity graph). The fix is kept in `grader_src/si_checks.py`.
* **Kria GTR_DP3_M2C** (PCIe to M.2 Key E, 85 ohm +/-15 %): gold's In2 stripline (0.109 / 0.146 mm,
  `impedance_ctrl` class, between 0.20 mm IS400 and 0.24 mm PR2116) solves at 106–110 ohm. Antmicro routed this
  PS-GTR lane to about 100 ohm, so the design target and PCIe's 85 ohm disagree. The board's DisplayPort lane uses the
  same trace class on In6 (0.12 / 0.20 mm) and solves at 90.5 ohm, inside DP's 100 ohm +/-15 %, so the task uses
  that lane instead.

Spec files for all four builds are in `specs/`. The bundles of the two dropped ones were deleted.
