# Human-reviewer EE "gotcha" catalogue: hidden faults that pass ERC / DRC / netlist parity / nominal SPICE

Notes compiled 23 Nov 2026 for seeding hidden-fault evaluation tasks (KiCad 9 + ngspice + Python, offline, deterministic grader).

Legend used throughout:
- **Verified** = the mechanism or claim was confirmed this session in a search result or fetched page at the cited URL.
- **Std (not opened)** = standard textbook / datasheet knowledge; the URL is the canonical source but I did not open it this session. The report writer should treat these as needing a spot-check before being quoted as fact.
- **Offline grade**: Y = a script can decide it from design files + a shipped datasheet excerpt with a numeric threshold; P = possible with a constrained task format (e.g. agent must fill a value or a field); N = needs judgment or physical measurement.
- **Expert time** is my estimate of how long a seasoned reviewer needs, not a sourced figure.

---

## Key question 1: Concrete fault patterns that pass automated checks (catalogue, 52 entries)

### Takeaway
Almost every fault that survives ERC/DRC/parity/nominal-SPICE has the same shape: the netlist is topologically legal, but a **number on the schematic (part value, rating, part number) is inconsistent with a number in a datasheet under a condition that nominal analysis does not exercise** (bias voltage, peak current, minimum input, maximum temperature, power-off state, fault current). These are ideal for objective grading: the grader computes the same inequality the human reviewer does, from a datasheet excerpt shipped with the task.

### Cited Findings

Why the automated checks miss all of these (common reason): ERC checks pin-type compatibility and connectivity, DRC checks geometry against fab rules, parity checks that layout matches schematic. None of them reads a datasheet parameter, a capacitor's C-V curve, a part's absolute maximum, or a non-nominal operating point. The azonenberg checklist states ERC-clean is only the first item and then lists dozens of datasheet-dependent checks — [azonenberg pcb-checklist](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Altium's checklist explicitly asks whether each ERC warning has been judged for real severity — [Altium schematic review checklist](https://resources.altium.com/p/schematic-review-checklist) (Verified via search snippet).

#### A. Power

**P1. LDO output capacitor outside the ESR stability window (ceramic on an LDO needing minimum ESR).**
- Seed: older PNP/PMOS or quasi-LDO (e.g. LP2981-N class, LM1084/LM317-style) with a 10 µF X7R ceramic as the only output cap; datasheet excerpt gives a stable ESR window (e.g. 0.1–5 Ω) or says "not recommended with ceramic".
- Missed because: nominal SPICE with a behavioural/ideal LDO model has no loop; ERC sees a valid cap.
- To catch: compare cap type/ESR (from part number or BOM ESR field) with datasheet ESR window; LP2981-N datasheet says ceramic output caps are not recommended because ESR can fall below the minimum stable value; LP2981 suggests a series resistor.
- Expert time: <1 min if they know the part family. Offline grade: Y (ESR value vs window).
- Sources: [TI SLVA115 "ESR, Stability, and the LDO Regulator"](https://edgeworker.ti.com/lit/pdf/slva115); [TI AN-1482 SNVA167](https://ti.com/lit/pdf/SNVA167); [ADI AN-1099: ≥1 µF, ESR ≤1 Ω rule for ADI LDOs](https://www.analog.com/en/resources/app-notes/an-1099.html); [LP2981-N datasheet output cap section](https://ti.com/document-viewer/LP2981-N/datasheet/GUID-A447B8BB-EA24-4387-B988-09C4F2906BCC); [TI SSZTBJ1 quasi-LDO minimum ESR](https://ti.com/lit/pdf/ssztbj1). Status: Verified.
- Variant (mode-specific): aluminium electrolytic on an LDO is stable at 25 °C but ESR rises sharply in the cold, leaving the window — [TI AN-1824 SNVA337](https://ti.com/lit/pdf/snva337) (Verified via snippet).

**P2. Ceramic DC-bias derating drops effective capacitance below the regulator/IC minimum.**
- Seed: 10 µF 6.3 V X5R 0402 on a 5 V rail where the regulator datasheet requires ≥4.7 µF *effective*; shipped C-V curve shows ~70–80% loss at 5 V.
- Missed because: SPICE uses the nominal value; ERC/DRC are blind to it.
- To catch: read rail voltage, look up C-V curve or derating table for that case size/voltage rating, compare effective C to minimum.
- Mechanism facts: Class II (X5R/X7R) lose capacitance under DC bias, C0G essentially unaffected — [Murata FAQ](https://www.murata.com/en-us/support/faqs/products/capacitor/mlcc/char/0005); onset at ~5–10% of rated voltage, worse in small cases — [Cadence blog](https://resources.pcb.cadence.com/blog/how-big-is-the-dc-bias-effect-in-ceramic-caps); 1206 loses less than 0603 of same rating — [Altium voltage derating](https://resources.altium.com/p/voltage-derating-ceramic-capacitors); can cause ripple, regulator instability and failed validation — [Altium "Breaking Down MLCC Surprises"](https://resources.altium.com/p/breaking-down-mlcc-surprises). Status: Verified.
- Expert time: 1–3 min. Offline grade: Y if a C-V table is shipped.

**P3. Buck inductor saturation current below worst-case peak current.**
- Seed: inductor Isat = 2.0 A on a 2 A-load buck where ripple ΔI ≈ 0.8 A at max Vin → Ipk = 2.4 A; or Isat specified at 25 °C while the excerpt shows derating at 85 °C; or Isat below the converter's high-side current-limit (relevant at short-circuit/start-up).
- Missed because: nominal SPICE uses an ideal linear inductor; ERC/DRC blind.
- To catch: Ipk = Iout,max + ΔI/2 with ΔI = (Vin,max−Vout)·D/(L·fsw) at *max* Vin; compare with Isat (and, conservatively, with the IC's current-limit). Use the L-vs-I curve, not a single Isat number.
- Sources: saturation neglect called "one of the most common and catastrophic mistakes" and peak = Iload,max + ΔI/2 — [ADI RAQ 220](https://www.analog.com/en/resources/analog-dialogue/raqs/raq-issue-220.html); TI recommends larger saturation margin and soft roll-off, L-vs-I curve preferable to Isat — [TI SSZTAV7](https://ti.com/document-viewer/lit/html/SSZTAV7/GUID-31E44ACA-4946-45DA-A962-A8753B8890A2); ripple 30–40% guideline — [ADI ripple article](https://www.analog.com/en/resources/technical-articles/selecting-the-right-inductor-current-ripple.html). Status: Verified.
- Expert time: 2–3 min. Offline grade: Y.

**P4. Bootstrap capacitor missing, wrong value, or wrong voltage rating / connected to wrong node.**
- Seed: BOOT cap returned to GND instead of SW node (ERC-legal, both passive pins); or 0.01 µF where datasheet requires 0.1 µF; or 6.3 V-rated cap where BOOT–SW sees the internal driver rail fine but the designer used a 4 V part.
- Missed because: connectivity is legal; nominal SPICE with behavioural buck model has no bootstrap.
- To catch: datasheet "BOOT: connect 0.1 µF between BOOT and SW" vs netlist.
- Source: Std (not opened) — every synchronous buck datasheet with internal high-side NMOS has this instruction, e.g. [TI TPS54531 datasheet](https://ti.com/document-viewer/TPS54531/datasheet/GUID-24B60170-7758-4B6E-A205-856F78DD1F22) (search result, bootstrap section not opened). I found no general bootstrap "common mistakes" app note this session (Gap).
- Expert time: <1 min. Offline grade: Y (net of BOOT cap's second pin).

**P5. Linear regulator thermal dissipation exceeds package capability.**
- Seed: LDO 12 V→3.3 V at 300 mA in SOT-23-5 (P = 2.6 W; θJA ≈ 200 °C/W → TJ far above 150 °C).
- Missed because: nominal SPICE models no temperature; no check reads θJA.
- To catch: P = (Vin,max−Vout)·Iout + Vin·Iq; TJ = TA,max + P·θJA vs TJ,max/thermal-shutdown threshold. Classic azonenberg item "thermal calculations for large/high-power ICs" — [azonenberg checklist](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified as checklist item; formula Std).
- Expert time: 1 min. Offline grade: Y.

**P6. Regulator dropout at minimum input voltage.**
- Seed: 3.3 V LDO with 400 mV dropout at full load fed from a Li-ion cell (3.0–4.2 V) or from a 3.6 V rail with −5% tolerance; works at nominal 3.7 V.
- Missed because: nominal SPICE at nominal Vin.
- To catch: Vin,min − Vdropout(Iout,max, TJ,max) ≥ Vout. Std (not opened); dropout is a datasheet table parameter on every LDO. Offline grade: Y. Expert: 1 min.

**P7. Feedback divider sets the wrong output voltage (wrong Vref assumed, or resistors swapped).**
- Seed: Vout = Vref(1+R1/R2) computed with 0.8 V when the shipped datasheet says Vref = 0.6 V → rail 2.5 V instead of 3.3 V; or top/bottom resistors swapped. A nominal SPICE run with a *generic* reference model "passes".
- Missed because: SPICE result only as good as the reference value in the model; parity happy.
- To catch: datasheet Vref vs divider. Also tolerance stack-up with 5% resistors vs the downstream IC's supply tolerance. Std (not opened) — searched for an FB divider error note and found none (Gap). Offline grade: Y. Expert: 1 min.

**P8. EN/UVLO divider: wrong threshold, insufficient hysteresis, or leakage defeats internal pull-up current.**
- Seed: UVLO divider computed with the rising threshold but ignoring the EN hysteresis current, so turn-off is at 0.3 V below turn-on and the converter motor-boats on a soft source; or a 1 MΩ/100 kΩ divider whose leakage path exceeds the EN pull-up current.
- Sources: TPS543A22 — leakage on EN must stay below minimum EN pull-up current or device may not start; LM5176 — hysteresis set by upper resistor via pull-up current; TPS54824 recommends ≥500 mV hysteresis; TPSM843620/TPS541620 require VSTART = 1.1 × VSTOP — [TPS543A22](https://ti.com/document-viewer/TPS543A22/datasheet/GUID-46612F39-8F18-4249-B145-463634544D36), [LM5176](https://www.ti.com/document-viewer/LM5176/datasheet/GUID-6CF0A425-B5F5-44DF-8AF6-238D940DED0C), [TPS54824](https://ti.com/document-viewer/TPS54824/datasheet/enable-and-adjustable-uvlo-slvsdc91855). Status: Verified (snippets).
- Offline grade: Y (compute thresholds from datasheet equation). Expert: 2–3 min.

**P9. Floating EN pin on regulator / load switch.**
- Seed: EN left unconnected on a part whose EN has no internal pull (datasheet: "do not float"). ERC in KiCad flags unconnected *input* pins only if pin type is set correctly; many library symbols mark EN as passive, or designer adds a no-connect flag.
- Source: azonenberg "enable signal polarity correct", "signals that need a defined state at boot" — [checklist](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: Y. Expert: <1 min.

**P10. Back-feed through a P-FET load switch / ideal-diode body diode (reverse current).**
- Seed: discrete P-MOSFET high-side switch with drain/source oriented so the body diode conducts from the downstream rail (e.g. USB 5 V present on output) back into the upstream rail when the switch is "off"; or two regulators OR-ed on one rail without blocking.
- Missed because: nominal SPICE runs with the switch on; DC operating point with output source not simulated.
- To catch: orientation of body diode vs which side can be powered independently. Std (not opened) — classic; related NASA lesson on sneak paths energising a bus with battery disconnected — [NASA LLIS-0573](https://standards.globalspec.com/std/1225065/nasa-llis-0573) (Verified as listing). Offline grade: Y (graph check: diode direction from part pinout + power-source list). Expert: 1–2 min.

**P11. Back-powering an unpowered IC through its I/O ESD diodes.**
- Seed: sensor on a switchable rail with its SDA/SCL pulled up to an always-on rail; or MCU UART TX driving an unpowered FTDI/peripheral; or analog input from a live sensor into an op-amp whose supply is off.
- Mechanism: input > V+ + Vf forward-biases ESD diode and powers the chip; grounding V+ does not cure it — [TI SLVAEX7A](https://www.ti.com/document-viewer/lit/html/SLVAEX7A/GUID-E452EFF0-F3E5-432E-AA6E-DD754B2F4892); MSP430 abs-max ESD diode current ±2 mA continuous and supply disturbance — [TI SLAA689](https://ti.com/document-viewer/lit/html/SLAA689); powered-off protection (Ioff) only on some parts — [TI SCDA015](https://ti.com/lit/scda015); Microchip "Power through I/O" — [Microchip online docs](https://onlinedocs.microchip.com/oxy/GUID-D6FD9F43-8DC4-476E-A55E-AA21FA1CC865-en-US-4/GUID-E76F3635-A8C2-4E47-B408-07867944877A.html). Status: Verified.
- Offline grade: Y (identify nets that can be high while a connected IC's supply is off; check excerpt for Ioff / partial-power-down spec; compute injection current = (Vpullup − (Vsupply_off + Vf))/R vs abs-max). Expert: 2–5 min.

**P12. Inrush current on hot-plug exceeds connector / upstream limit, or no soft-start on large bulk.**
- Seed: 100 µF directly on USB VBUS (USB 2.0 limits capacitance at attach to 10 µF — Std, not opened: USB 2.0 spec §7.2.4.1); or 470 µF on a 24 V input with no inrush limiter where a resettable fuse trips.
- Source: azonenberg "input capacitance checked; inrush limiter if needed" — [checklist](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: Y (sum of caps on VBUS net vs limit). Expert: 1 min.

**P13. Hot-swap / load-switch / reverse-polarity MOSFET outside SOA during start-up or start-into-short.**
- Seed: hot-swap controller with dv/dt cap chosen so the FET dissipates Vin·Iinrush for 10 ms, outside the 10 ms SOA line at TC = 25 °C — and SOA must be derated for elevated case temperature.
- Sources: hot-swap stresses the pass FET, check SOA at start-up and fault, size fault timer — [TI SLVA673 Robust Hot Swap Design](https://ti.com/lit/SLVA673); SOA spec at TC = 25 °C must be derated — [TI SLVAFF0](https://ti.com/document-viewer/lit/html/slvaff0); reading SOA graph — [TI SLUAAO2](https://ti.com/lit/pdf/SLUAAO2); linear-mode thermal runaway below Vgs(ZTC) — [onsemi AND90187/D](https://www.onsemi.com/pub/collateral/and90187-d.pdf). Status: Verified (snippets).
- Offline grade: Y if SOA points are shipped as a table (energy/time). Expert: 3–5 min.

**P14. Load-switch slew too fast → upstream droop resets MCU (or too slow → downstream UVLO chatter).**
- Seed: load switch with no CT cap switching 220 µF downstream from the same rail that powers the MCU; datasheet gives rise time vs CT and the MCU's BOR threshold is shipped. Std (not opened). Offline grade: P (needs simplified calculation I = C·dV/dt vs source impedance). Expert: 2–3 min.

**P15. Power sequencing violation.**
- Seed: FPGA/SoC whose excerpt says "VCCAUX must not exceed VCCINT + x V during ramp" or "I/O rail must come up after core"; two regulators enabled by the same net with different soft-start times in the wrong order.
- Source: "power rail sequencing matches device datasheets" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified); real respin: author says a power-supply SME would have caught their sequencing issue and avoided two respins — [I-Connect007 "Cutting Respins"](https://iconnect007.com//article/125926/cutting-respins-journey-to-the-singlespin-pcb/125929/design) (Verified). Offline grade: Y (compute ramp times from SS caps; compare ordering). Expert: 3–5 min.

**P16. Current-sense resistor placed in the switching loop / before output caps; remote sense not used.**
- Source: "current-sense resistors after output caps, outside the switching loop" and "remote sense on low-voltage/high-current rails" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: P. Expert: 1–2 min.

**P17. Thermal/exposed pad tied to the wrong net.**
- Seed: EP of a part where datasheet says EP must connect to VIN or to a negative rail (or must be left floating) tied to GND in the footprint. Parity passes because the footprint pad is bound to GND in the symbol.
- Source: "thermal pads go to the correct rail, which may not be ground" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: Y. Expert: <1 min.

#### B. Digital and mixed signal

**D1. Boot / strapping pin pulled to the wrong level by an attached peripheral.**
- Seed: ESP32 GPIO12 (MTDI) pulled high by a peripheral, which selects 1.8 V flash voltage and breaks boot with 3.3 V flash; or STM32 BOOT0 floating; or a pin with a strap function used as a chip-select with an external pull-up.
- Source: general — "strap pins tied to correct rail", "pull-ups/downs on signals that need a defined state at boot" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified); STM32 "JTRST not used as I/O" errata item same checklist (Verified). ESP32 GPIO12 specifics: Std (not opened) — [Espressif ESP32 datasheet, strapping pins](https://www.espressif.com/sites/default/files/documentation/esp32_datasheet_en.pdf).
- Offline grade: Y (strap table in excerpt vs net pull state). Expert: 1–2 min.

**D2. Open-drain line with no pull-up (I2C, interrupt, PGOOD, reset).**
- Seed: PGOOD of regulator into MCU EN with no pull-up; I2C bus with pull-ups on a sub-board that is depopulated.
- Source: "pull-ups on all open-drain outputs" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). KiCad ERC only flags this if pin types are open-collector and ERC matrix configured; many libraries set them as bidirectional. Offline grade: Y. Expert: <1 min.

**D3. Open-drain pull-up to the wrong rail (5 V pull-up on a 3.3 V-only pin, or 5 V pull-up on a "5 V-tolerant" pin of an unpowered MCU).**
- Sources: STM32 FT pins tolerate no positive injection; -5/+0 mA injection; 5 V pull-up on an unpowered MCU drives current through ESD diodes — [ST community thread](https://community.st.com/s/question/0D50X00009Xkgkd/stm32f407-ft-io-pins-at-powerdown?) and [ST 5 V tolerance and pull-ups](https://community.st.com/stm32-mcus-products-25/5v-tolerance-and-pull-ups-114318); a non-5 V-tolerant I2C sensor cannot be pulled to 5 V — [TI E2E FDC1004](https://e2e.ti.com/support/sensors-group/sensors/f/sensors-forum/510506/fdc1004-i2c-5v-tolerant); measured 3.96 V ≈ diode drop above 3.3 V rail on an expander pin — [TI E2E PCA9557](https://e2e.ti.com/support/interface-group/interface/f/interface-forum/1644631/pca9557-p0-protection-diode). Status: Verified (forum-grade; verify against datasheets).
- Offline grade: Y (pull-up rail vs pin abs-max = VDD+0.3 V in excerpt). Expert: 1 min.

**D4. I2C address conflict.**
- Seed: two identical sensors with ADDR pins both tied to GND; or two different parts with same fixed 7-bit address (e.g. two parts at 0x48).
- Source: "Are I2C devices on the same bus at unique addresses?" — [Memfault schematic checklist](https://interrupt.memfault.com/blog/schematic-review-checklist) (Verified). Offline grade: Y (address table in excerpt + ADDR strap nets). Expert: 1 min.

**D5. I2C pull-up value wrong for bus capacitance / speed or for sink current.**
- Seed: 1 kΩ to 5 V (sink 5 mA > 3 mA I2C spec), or 47 kΩ at 400 kHz with 200 pF. Std (not opened) — [NXP UM10204 I2C spec](https://www.nxp.com/docs/en/user-guide/UM10204.pdf): Rp,min = (VDD − VOL,max)/IOL; Rp,max = tr/(0.8473·Cb). Offline grade: Y. Expert: 1 min.

**D6. Logic-level mismatch (1.8 V driver into 3.3 V CMOS input VIH, or 3.3 V into 1.8 V I/O).**
- Seed: 1.8 V SoC GPIO driving a 3.3 V-powered buffer with VIH = 0.7·VCC = 2.31 V; or 3.3 V MCU into a 1.8 V sensor (abs-max 2.1 V).
- Source: "signal logic levels compatible with each receiving pin"; "auto-sensing level shifters: receiver has no pull-up/down" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: Y (VOH,min of driver ≥ VIH,min of receiver; VOH,max ≤ abs-max). Expert: 1 min.

**D7. Auto-direction level shifter (TXB/TXS-type) with a strong pull-up/pull-down or on an open-drain bus.**
- Source: azonenberg item above (Verified). Std detail: TXB-type edge accelerators cannot drive loads below a few kΩ (TI datasheet, not opened). Offline grade: Y. Expert: 1 min.

**D8. Swapped UART TX/RX (or RTS/CTS), or "TX" labelled from the other device's perspective.**
- Source: Memfault — wired crosswise? Does datasheet Rx labeling match? RTS/CTS labeling varies — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist); azonenberg "TX/RX paired correctly (UART, SPI, MGT)" (Verified). Offline grade: Y (pin directions from datasheet pin table, net must connect output→input). Expert: <1 min. Note: ERC flags output-to-output only if both symbols have correct pin types; with passive/bidirectional pins it passes.

**D9. Floating reset or enable input / reset line without pull.**
- Source: "Does the reset line have a proper pull-up or pull-down? This is a common failure." — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist) (Verified). Offline grade: Y. Expert: <1 min.

**D10. Reset supervisor threshold wrong for the rail (e.g. 2.93 V supervisor on a 3.3 V ±5% rail with 3.0 V MCU min; or 4.63 V supervisor on a 3.3 V rail → permanent reset).**
- Std (not opened) — supervisor families sold with suffix-coded thresholds (e.g. TI TPS3808, ADI ADM803). Offline grade: Y (threshold tolerance band vs rail tolerance band and MCU VDD,min). Expert: 1 min.

**D11. Crystal load capacitors computed as CL rather than 2(CL − Cstray).**
- Seed: 12.5 pF crystal with 12 pF caps (effective ≈ 6 pF + stray → crystal runs fast, possibly out of ppm spec); or 32.768 kHz 6 pF crystal with 22 pF caps (start-up failure risk on low-drive RTC oscillators).
- Sources: CL = C1·C2/(C1+C2) + Cstray; C1=C2=2(CL−Cstray); worked example 15 pF, Cstray 2 pF → 26 pF; Cstray typically 2–8 pF — [Sun-Tsu load capacitance note](https://suntsu.com/suntsu-application-notes/crystal-load-capacitance), [IQD "myths around load capacitance"](https://www.iqdfrequencyproducts.com/blog/2020/08/03/myths-around-load-capacitance-how-to-choose-the-right-capacitors/), [Electronics Notes](https://www.electronics-notes.com/articles/electronic_components/quartz-crystal-xtal/load-capacitance-calculation.php). Status: Verified (secondary vendor notes). Also "discrete crystals only if the IC has an integrated driver" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md).
- Offline grade: Y (with a stated Cstray in the brief; use a wide margin). Expert: 1 min.

**D12. USB-C sink with a single shared 5.1 kΩ on CC1+CC2 (or Rd missing).**
- Real case: Raspberry Pi 4 shared one resistor between CC pins; e-marked cables made smart chargers see an "audio accessory" and refuse power — [Hackaday analysis](https://hackaday.com/2019/07/16/exploring-the-raspberry-pi-4-usb-c-issue-in-depth/); [kernel.org: how to design a proper USB-C power sink](https://people.kernel.org/bleung/how-to-design-a-proper-usb-c-power-sink-hint-not-the-way-raspberry-pi-4); [TechCrunch](https://techcrunch.com/2019/07/09/the-raspberry-pi-4-doesnt-work-with-all-usb-c-cables). Status: Verified.
- Missed because: ERC-legal, nominal SPICE fine; works with most (non-e-marked) cables.
- Offline grade: Y (each CC pin must have its own 5.1 kΩ to GND). Expert: <1 min for someone who knows the spec.

**D13. Missing or misplaced decoupling on a specific pin (VCAP/VDDCORE, VDDA, VREF+, VBAT).**
- Seed: STM32 VCAP pin given 100 nF instead of the required ~2.2 µF low-ESR (Std, not opened); ADC VREF pin without its required 1 µF + 10 nF; VDDA tied directly to VDD without the ferrite/cap.
- Source: "every IC decoupled; decoupling meets or exceeds vendor recommendations"; "analog rails filtered/isolated" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: Y (pin → required cap table in excerpt). Expert: 1–2 min.

**D14. Peripheral pin-mux conflict (two functions needing the same pin / same timer or DMA).**
- Source: Memfault "peripheral-to-pin configurations meet pin-sharing constraints"; "DMA channels, timers used only once" — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist) (Verified). Offline grade: Y (alternate-function table in excerpt). Expert: 3–5 min.

**D15. Debug interface removed by power gating, or no debug access.**
- Source: "debug interfaces not cut off by power gating in sleep mode" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: P. Expert: 1–2 min.

**D16. Differential pair polarity swapped / AC-coupling caps missing on multi-gigabit lanes.**
- Source: azonenberg "AC coupling on gigabit transceivers", "differential pair polarity and pairing" (Verified). Offline grade: Y. Expert: 1–2 min. Note: some SerDes support polarity inversion in firmware, so P/N swap is only a fault if the excerpt says so.

#### C. Analog

**A1. Op-amp input common-mode range violated (single supply, input at or near a rail on a non-RRI part).**
- Seed: LM358-class (CMR 0 to VCC−2 V) used as a high-side current-sense buffer with inputs at VCC−0.5 V; nominal SPICE with a macromodel that ignores CMR passes.
- Sources: "recommended common mode range is 0 V to VCC – 2 V over temperature" — [TI SLOA277B](https://www.ti.com/document-viewer/lit/html/SLOA277B/GUID-EFCC8464-CF16-4EA1-A67C-C24D4BE8C9ED); [TI SBOA508 input CM and output swing limitations](https://ti.com/lit/pdf/sboa508). Status: Verified (snippet).
- Offline grade: Y (compute node voltage, compare with excerpt CMR at temperature). Expert: 1 min.

**A2. Op-amp phase reversal when input exceeds CMR (e.g. sensor input that can go below ground).**
- Source: exceeding CMR on a part with phase reversal moves output opposite to expected; often in unity-gain followers — [TI SLOA277B](https://ti.com/document-viewer/lit/html/SLOA277B/GUID-F2C6BF1F-B862-4B4F-B4B6-B932FB60C031); [DigiKey forum](https://forum.digikey.com/t/op-amp-output-voltage-phase-reversal/3709); OPAx186 explicitly free of phase reversal — [OPA186 datasheet](https://www.ti.com/document-viewer/OPA186/datasheet/GUID-8F27942F-E245-45C3-89C5-985956A26C0D). Status: Verified. Offline grade: Y (input range vs CMR + "phase reversal: yes/no" in excerpt). Expert: 1–2 min. Note: mode-specific (fault/over-range input only).

**A3. Output swing limit: required output exceeds VOH/VOL at the load current (e.g. needs 0–3.3 V out on 3.3 V supply with non-RRO part, or 0 V from single supply).**
- Source: "output range always less than supply range" — [TI SLOA277B](https://www.ti.com/document-viewer/lit/html/SLOA277B/GUID-DFC9A9E0-AF10-4BA0-A5E7-F34ADD34D679) (Verified snippet). Offline grade: Y. Expert: 1 min.

**A4. Gain-bandwidth inadequate for closed-loop gain × signal bandwidth.**
- Seed: GBW 1 MHz op-amp at noise gain 100 for a 20 kHz signal (closed-loop BW 10 kHz). Std (not opened). Nominal SPICE at DC/1 kHz passes; an AC sweep would catch it — so it is fair only if the task's "basic SPICE" is the operating point/transient at a low frequency. Offline grade: Y. Expert: 30 s.

**A5. Capacitive load on op-amp / reference buffer output with no isolation resistor.**
- Seed: unity-gain buffer driving 1 µF reference decoupling or a long cable; a datasheet "stable for CL ≤ 100 pF" in excerpt.
- Sources: [ADI Ask the Applications Engineer-32](https://www.analog.com/en/analog-dialogue/articles/techniques-to-avoid-instability-capacitive-loading.html); [TI SBOA418 Riso derivation](https://ti.com/lit/pdf/sboa418); [ROHM app note](https://fscdn.rohm.com/en/products/databook/applinote/ic/amp_linear/opamp/gpl_opa_osc_load_capa-e.pdf). Status: Verified. Offline grade: Y (CL on output net vs datasheet limit, presence of series R). Expert: 1 min.

**A6. SAR ADC driver: RC kickback filter / source impedance too high for acquisition time.**
- Seed: 10 kΩ divider driving SAR ADC input directly with 100 pF cap; or RC with τ such that settling to ½ LSB needs more than tACQ (16-bit needs ~11.8 τ).
- Sources: RC capacitor is a charge reservoir; driver must settle kickback within acquisition time; too much reservoir C increases settling — [ADI LTspice SAR inputs](https://www.analog.com/en/resources/technical-articles/ltspice-simulating-sar-adc-analog-inputs.html); ½-LSB time-constant multiplier 6.24 (8-bit) to 11.78 (16-bit) — [TI/EDN op-amp and RC load](https://e2e.ti.com/cfs-file/__key/telligent-evolution-components-attachments/00-14-01-00-00-00-15-30/EDN-oct-16-2008-op-amp-and-rc-load-oljaca-and-baker.pdf); [TI SLAA571](https://edgeworker.ti.com/lit/pdf/slaa571). Also MCU ADCs specify max source impedance vs sampling time (Std, not opened). Status: Verified. Offline grade: Y (τ·ln(2^(N+1)) vs tACQ). Expert: 2–3 min.

**A7. Anti-alias filter corner above Nyquist (or none).**
- Seed: 1 kSPS ADC with a 10 kHz RC; or "attenuator RC time constant sensible for ADC sample rate" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified as checklist item). Offline grade: Y (fc vs fs/2 with required attenuation). Expert: 30 s.

**A8. Reference loaded beyond its rated output current / divider from reference with low resistance.**
- Seed: 2.5 V shunt reference (TL431/LM4040-class) biased with a resistor that cannot supply Iload,max + Iz,min at Vin,min; or series reference driving a 1 kΩ divider exceeding its 1 mA rating. Std (not opened). Offline grade: Y. Expert: 1 min. Mode-specific: fails at Vin,min.

**A9. Bias-current error with large resistors (DC offset).**
- Seed: bipolar-input op-amp (IB = 100 nA) with 1 MΩ source and gain 10 → 1 V output offset vs a 10 mV error budget. Std (not opened). Nominal SPICE with an ideal op-amp model misses it; a vendor macromodel catches it. Offline grade: Y. Expert: 1 min.

**A10. Comparator without hysteresis on a slow or noisy input (chatter), or op-amp used as comparator.**
- Std (not opened) — e.g. [ADI MT-083 comparators](https://www.analog.com/media/en/training-seminars/tutorials/MT-083.pdf). Offline grade: Y (presence of positive feedback; computed hysteresis vs specified noise). Expert: 30 s.

**A11. Op-amp feedback polarity inverted (inputs swapped).**
- Source: "op-amp feedback polarity verified" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Nominal SPICE catches it if run, so only "hidden" if SPICE runs a different path. Offline grade: Y. Expert: 15 s.

**A12. Unused op-amp section left floating (oscillation/current draw).**
- Std (not opened) — standard advice is follower with input to mid-supply. Offline grade: Y. Expert: 15 s.

**A13. Transistor base drive insufficient (hFE at low VCE / high IC below what the load needs).**
- Real case: NPN that drove a 12 V relay was reused for a 5 V relay without re-verification; lacked DC current gain; respin cost millions and >6 months delay — [I-Connect007 "Cutting Respins"](https://iconnect007.com//article/125926/cutting-respins-journey-to-the-singlespin-pcb/125929/design) (Verified). Offline grade: Y (IB = (Vdrive−VBE)/RB; need IB·hFE,min(at IC, VCE(sat)) ≥ Icoil with forced-β ≈ 10–20 margin). Expert: 1 min.

#### D. Protection

**R1. TVS clamping voltage above the protected IC's absolute maximum (stand-off OK, clamp not).**
- Seed: SMBJ5.0A on a 3.3 V MCU line (VC ≈ 9.2 V at IPP vs abs-max 4 V); or SMBJ24A on a 24 V input whose downstream buck has 28 V abs-max (VC ≈ 38.9 V).
- Sources: stand-off above normal operating voltage; clamping voltage below abs-max of all devices on the line — [ADI IO-Link TVS selection](https://www.analog.com/en/resources/technical-articles/how-to-select-a-tvs-diode-for-maxims-iolink-devices.html); AMRs are DC values, transients higher, few makers give surge abs-max — [ST TN1517](https://www.st.com/resource/en/technical_note/tn1517-faq-tvs-stmicroelectronics.pdf); VC is specified at a given IPP — [TI SSZT891](https://ti.com/lit/SSZT891). Status: Verified (snippets).
- Missed because: TVS is off at nominal; nominal SPICE never drives a surge.
- Offline grade: Y. Expert: 1 min. Also variant R1b: stand-off *below* max operating voltage (TVS conducts at high-line, e.g. 5.0 V stand-off on a USB-PD 9 V-capable VBUS).

**R2. Fuse / PTC rating: hold current below normal peak (nuisance trip) or trip current above what the trace/connector survives; voltage rating below source.**
- Std (not opened) — e.g. [Littelfuse PTC selection guide](https://www.littelfuse.com/). Mode-specific: PTC hold current derates strongly at high ambient. Offline grade: Y (Ihold at TA,max ≥ Iload,max; Itrip ≤ trace capacity; Vmax ≥ source). Expert: 1–2 min.

**R3. Missing flyback diode across relay coil / solenoid / motor driven by a transistor.**
- Std (not opened). Nominal SPICE DC passes; transient at turn-off shows the spike only if simulated. Offline grade: Y (inductive load node must have a diode/TVS path). Expert: 10 s.

**R4. MOSFET gate-source voltage exceeds VGS(max) (e.g. P-FET with gate pulled to 0 V on a 24 V rail, VGS = −24 V vs ±20 V max).**
- Std (not opened); classic in reverse-polarity P-FET protection on 24 V systems — standard fix Zener + resistor. Offline grade: Y. Expert: 30 s.

**R5. MOSFET threshold vs drive level (RDS(on) specified only at VGS = 10 V, driven from 3.3 V GPIO).**
- Seed: IRF540-class FET (RDS(on) spec at 10 V; VGS(th) max 4 V) switched by a 3.3 V MCU pin; works on bench at light load, overheats at full load or cold.
- Std (not opened); search found no general app note on this exact item (Gap). Offline grade: Y (RDS(on) must be specified at VGS ≤ drive; or VGS(th),max ≪ drive). Expert: 30 s.

**R6. Reverse-polarity MOSFET inserted backwards (body diode conducts in reversed polarity, so protection does nothing).**
- Std (not opened). Offline grade: Y (diode direction). Expert: 30 s.

**R7. Creepage / clearance insufficient for working voltage (mains, 48 V+ isolated, high-voltage battery).**
- Seed: DRC rule set to fab minimum 0.15 mm while net carries 230 Vac; isolation barrier with copper pour 1 mm across. DRC passes because the rule was set by the designer, not by IPC-2221/IEC 62368-1.
- Std (not opened) — [IPC-2221B Table 6-1](https://www.ipc.org/) / IEC 62368-1. Offline grade: Y (net-class voltage from brief → minimum spacing table shipped; measure min distance between nets in pcbnew). Expert: 1–2 min.

**R8. ESD protection missing on off-board data lines, or ESD diode capacitance too high for the interface (e.g. 30 pF TVS on USB 2.0 HS lines).**
- Source: "ESD protection on off-board data lines"; "power outputs current-limited" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Capacitance limit: Std (not opened). Offline grade: Y. Expert: 1 min.

#### E. Components

**C1. Capacitor voltage rating with no margin (16 V cap on a 16 V rail; electrolytic on 24 V with 25 V rating; tantalum without 50% derating).**
- Std (not opened) — tantalum MnO2 50% derating is widespread vendor guidance (KEMET/AVX). "Voltage, power, and tolerance ratings are specified" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Offline grade: Y. Expert: 30 s.

**C2. Resistor power dissipation at worst case / fault (sense resistor, pull-down on 24 V, LED resistor at Vin,max, bleeder on mains).**
- Std (not opened). Also voltage rating of 0402/0603 resistors (~50–75 V working voltage) violated on HV dividers (Std). Offline grade: Y. Expert: 30 s.

**C3. Tolerance stack-up (divider with 5% resistors feeding a comparator or UVLO with tight window; 1% resistor + 2% reference vs ±3% rail spec).**
- Std (not opened). Offline grade: Y (worst-case interval arithmetic). Expert: 2–3 min.

**C4. Footprint/pin-order variant mismatch (SOT-23 FET, SOT-23 regulator, SOT-223 LDO, BJT EBC vs BCE, TO-92).**
- Evidence: EasyEDA SOT-23 MOSFET footprint with source and gate reversed; BSS138 library part with drain/gate swapped — [EasyEDA forum](https://www.easyeda.com/forum/topic/MOSFET_SOT23_libraries_need_correcting-0ASM4mEWd), [BSS138 thread](https://easyeda.com/forum/topic/BSS138_SOT23_N_Channel_MOSFET_Incorrect_Pinout-nNHZTbsmE); user with 500 assembled boards that did not work after gate/drain swap — [All About Circuits forum](https://forum.allaboutcircuits.com/threads/sot-23-n-fet-package-with-source-and-gate-reversed.184584/); typical N-FET SOT-23: 1=G, 2=S, 3=D — [Farnell datasheet](https://www.farnell.com/datasheets/2113617.pdf); symbol pin numbers vs datasheet and "symbol matches chosen package" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md). Altium says symbol-to-footprint mapping errors are a leading cause of first-pass failures — [Altium FPY](https://resources.altium.com/p/pcb-first-pass-yield) (snippet). Status: Verified.
- Missed because: parity checks schematic-pin-number ↔ footprint-pad-number; if the *symbol's pin numbering* is wrong for the actual part, both agree and the board is wrong.
- Offline grade: Y (shipped datasheet pin table vs symbol pin-number/function map). Expert: 1–2 min per part. Very strong task candidate.
- Also LDO pinout families: SOT-223 LDOs come in IN-GND-OUT and GND-OUT-IN orders (Std, not opened).

**C5. Polarised part reversed (electrolytic/tantalum, diode, LED).**
- Real case: CALIPSO APD assembly — design drawings showed wrong polarity for a tantalum capacitor; failure in thermal-vacuum test, payload disassembled — [All About Circuits on NASA lessons](https://www.allaboutcircuits.com/news/nasa-basic-electrical-engineering-mistakes/) (Verified). Offline grade: Y (+ pin on higher-potential net). Expert: 10 s.

**C6. Connector pin-1 mirroring / straight-through vs crossed cable between boards.**
- Source: "Inter-board cable pinouts checked for straight-through vs crossed wiring" — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md) (Verified). Seed: mating board-to-board header on bottom side (mirror), or IDC ribbon reversing odd/even rows. Offline grade: Y if both boards' pinouts and the cable type are given. Expert: 2–5 min.

**C7. Ferrite bead impedance collapses at DC bias (bead chosen from 100 MHz impedance, saturated by rail current) / bead + ceramic resonance.**
- Std (not opened) — [ADI "Ferrite beads demystified"](https://www.analog.com/en/resources/analog-dialogue/articles/ferrite-beads-demystified.html). Offline grade: P. Expert: 2 min.

**C8. Electrolytic ripple-current rating exceeded on buck input / converter output.**
- Std (not opened). Offline grade: Y (Irms,in ≈ Iout·√(D(1−D)) vs rating). Expert: 1 min.

#### F. Layout

**L1. Fast signal routed across a gap/split in its reference plane.**
- Sources: return current detours, larger loop, EMI; stitching cap at crossing as fallback; signal vias changing reference need nearby return via — [Cadence return path discontinuities](https://resources.pcb.cadence.com/blog/how-do-return-path-discontinuities-create-emi-in-high-speed-pcbs); [I-Connect007 Beyond Design: split planes](https://iconnect007.com/article/123663/beyond-design-split-planesreprise/123666/design); [Siemens "Is it ever okay to cross a plane split?"](https://blogs.sw.siemens.com/electronic-systems-design/2012/10/09/is-it-ever-okay-to-cross-a-plane-split/). Status: Verified.
- Offline grade: Y (pcbnew API: for each segment on high-speed net class, test whether projection onto adjacent plane layer crosses a void/zone boundary). Expert: seconds on visual inspection.

**L2. Switching hot-loop area large (buck input cap far from high-side FET/low-side FET; boost output cap far).**
- Std (not opened) — every converter datasheet layout section. Offline grade: Y (distance between Cin pads and IC VIN/PGND pads vs datasheet guidance, e.g. <2 mm). Expert: 30 s.

**L3. Kelvin sense not used on current-sense resistor (sense traces tap the high-current pour).**
- Std (not opened). Offline grade: Y (sense nets must connect to inner pad edges / dedicated net-tie). Expert: 30 s.

**L4. Insufficient thermal vias / exposed pad not stitched to plane.**
- Std (not opened). Offline grade: Y (count vias in EP vs datasheet recommendation). Expert: 30 s.

**L5. Antenna keep-out violated (copper pour or ground under chip-antenna / module antenna area).**
- Std (not opened) — module datasheets specify keep-out (e.g. Espressif hardware design guidelines). Offline grade: Y (zone/track intersection with keep-out polygon from excerpt). Expert: 10 s.

**L6. Trace width / via count inadequate for current (IPC-2152).**
- Seed: 0.25 mm 1 oz outer trace carrying 3 A; single 0.3 mm via carrying 4 A between layers. DRC has no current awareness unless net-class widths set.
- Std (not opened) — IPC-2152 charts. Offline grade: Y (width from pcbnew vs shipped ΔT table). Expert: 30 s.

**L7. Decoupling cap placed far from the pin it serves / via-in-wrong-order (via between cap and pin through long trace).**
- Std (not opened). Offline grade: Y (distance threshold). Expert: 10 s.

**L8. Crystal routed long / near noisy signal; ground under crystal split.**
- Std (not opened); IQD notes locate the crystal as close to the MCU as possible to limit stray C — [IQD](https://www.iqdfrequencyproducts.com/blog/2020/08/03/myths-around-load-capacitance-how-to-choose-the-right-capacitors/) (Verified snippet). Offline grade: Y. Expert: 10 s.

### Inferences
- The best graded seeds are those where the grader's check is a single inequality between a schematic/layout quantity and a shipped datasheet number: P1–P8, P11–P13, D3–D6, D10–D13, A1–A9, A13, R1–R5, C1–C4, L1, L5, L6. These give a large margin (pick values 30–100% past the limit) to satisfy the "fair, wide margin" rule.
- Footprint pin-order (C4), USB-C shared Rd (D12), TVS clamp vs abs-max (R1), DC-bias (P2), back-powering (P11) and the hFE/relay case (A13) all have documented real-world consequences, which makes them defensible as "standard practice", not tricks.
- Faults that the agent can catch by running its own nominal ngspice (A11, simple divider errors) are weak traps; they must be paired with a model/operating-point that hides them (see combination faults below).

### Gaps
- I found no manufacturer "common mistakes" note specifically on bootstrap capacitors, feedback-divider Vref errors, or logic-level FET drive; those entries rely on standard datasheet knowledge (marked Std).
- IPC-2221/2152 and USB 2.0 inrush figures were not opened this session; quote them only after checking.
- Expert-time estimates are my judgement, not sourced.

---

## Key question 2: Combination faults (each element correct alone, the pairing fails)

### Takeaway
The richest traps are pairings where both parts are individually reasonable and the failure lives in the comparison between two datasheet numbers or two locations in the design. They defeat "check each part against its own datasheet" reviewing and are exactly what experienced reviewers do.

### Cited Findings
1. **LDO (needs ESR ≥ x) + ceramic output cap (ESR ≈ mΩ).** Each fine in isolation — [TI SLVA115](https://edgeworker.ti.com/lit/pdf/slva115); [LP2981-N datasheet](https://ti.com/document-viewer/LP2981-N/datasheet/GUID-A447B8BB-EA24-4387-B988-09C4F2906BCC). Verified.
2. **Regulator minimum-C requirement + small-case low-voltage MLCC at the rail voltage** (nominal value meets spec, effective does not) — [Murata](https://www.murata.com/en-us/support/faqs/products/capacitor/mlcc/char/0005); [Altium](https://resources.altium.com/p/breaking-down-mlcc-surprises). Verified.
3. **Buck switching frequency/inductance + inductor Isat** (ripple at Vin,max pushes peak over Isat) — [ADI RAQ 220](https://www.analog.com/en/resources/analog-dialogue/raqs/raq-issue-220.html). Verified.
4. **TVS stand-off (fine vs rail) + protected IC abs-max (fine vs rail)** — clamp at IPP exceeds abs-max — [ADI IO-Link](https://www.analog.com/en/resources/technical-articles/how-to-select-a-tvs-diode-for-maxims-iolink-devices.html); [ST TN1517](https://www.st.com/resource/en/technical_note/tn1517-faq-tvs-stmicroelectronics.pdf). Verified.
5. **Pull-up rail (always-on) + slave IC on a switched rail** — back-powering through ESD diodes — [TI SLVAEX7A](https://www.ti.com/document-viewer/lit/html/SLVAEX7A/GUID-E452EFF0-F3E5-432E-AA6E-DD754B2F4892); [ST community](https://community.st.com/s/question/0D50X00009Xkgkd/stm32f407-ft-io-pins-at-powerdown?). Verified.
6. **"5 V-tolerant" MCU pin + 5 V pull-up** — fine while powered, injects current when MCU unpowered — [ST community 5 V tolerance](https://community.st.com/stm32-mcus-products-25/5v-tolerance-and-pull-ups-114318). Verified (forum).
7. **Transistor driver circuit (correct for 12 V relay) + new 5 V relay** (higher coil current) — insufficient hFE — [I-Connect007](https://iconnect007.com//article/125926/cutting-respins-journey-to-the-singlespin-pcb/125929/design). Verified, real respin.
8. **Schematic symbol pin numbering + footprint pad numbering** agree with each other (parity passes) but not with the purchased part's datasheet — [EasyEDA](https://easyeda.com/forum/topic/BSS138_SOT23_N_Channel_MOSFET_Incorrect_Pinout-nNHZTbsmE); [AAC forum](https://forum.allaboutcircuits.com/threads/sot-23-n-fet-package-with-source-and-gate-reversed.184584/). Verified.
9. **Two individually legal I2C parts + same bus** → address clash — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist). Verified.
10. **Auto-direction level shifter + pull-up resistor on the receiver side** — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md). Verified.
11. **USB-C cable type (e-marked) + shared CC resistor** — [Hackaday](https://hackaday.com/2019/07/16/exploring-the-raspberry-pi-4-usb-c-issue-in-depth/). Verified.
12. **Op-amp with phase reversal + sensor that can go below ground** (op-amp fine in range, sensor fine) — [TI SLOA277B](https://ti.com/document-viewer/lit/html/SLOA277B/GUID-F2C6BF1F-B862-4B4F-B4B6-B932FB60C031). Verified.
13. **Stable unity-gain buffer + large decoupling cap on its output (reference buffer)** — [ADI AAE-32](https://www.analog.com/en/analog-dialogue/articles/techniques-to-avoid-instability-capacitive-loading.html). Verified.
14. **Good ADC + good op-amp + "nice" heavy RC filter** whose τ cannot settle within tACQ — [ADI LTspice SAR](https://www.analog.com/en/resources/technical-articles/ltspice-simulating-sar-adc-analog-inputs.html). Verified.
15. **Hot-swap FET (SOA fine at 25 °C) + dv/dt timing + high ambient** — [TI SLVAFF0](https://ti.com/document-viewer/lit/html/slvaff0). Verified.
16. **EN divider (correct ratio) + EN internal pull-up current / leakage** — [TPS543A22](https://ti.com/document-viewer/TPS543A22/datasheet/GUID-46612F39-8F18-4249-B145-463634544D36). Verified.
17. **Crystal CL + MCU pin capacitance/stray** — caps equal to CL — [Sun-Tsu](https://suntsu.com/suntsu-application-notes/crystal-load-capacitance). Verified.
18. **Two regulators with independent soft-start + device sequencing rule** — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md); [I-Connect007](https://iconnect007.com//article/125926/cutting-respins-journey-to-the-singlespin-pcb/125929/design). Verified.
19. **Std (not opened) pairings worth seeding:** supervisor threshold + rail tolerance; LDO dropout + battery end-of-discharge voltage; MOSFET RDS(on)@10 V + 3.3 V GPIO; P-FET VGS(max) ±20 V + 24 V rail; PTC hold current + ambient derating; ferrite bead + DC current; 0402 resistor voltage rating + HV divider; ESD diode capacitance + USB HS; fuse voltage rating + source voltage; LED forward voltage at cold + Vin,min; trace width + fuse trip current (trace fuses before fuse).

### Inferences
- For deterministic grading, a combination fault should be expressed as "excerpt A says X; excerpt B says Y; the design binds A to B" — the grader checks whether the agent changed either side or flagged the pair.
- Combination faults are also the ones most likely to survive an agent that checks each part against its own datasheet in isolation, which matches the stated goal.

### Gaps
- No published taxonomy counts how often respins are caused by combination vs single-part faults.

---

## Key question 3: Faults that only appear in an unmentioned mode or condition

### Takeaway
Nominal-condition SPICE and static checks exercise one operating point at 25 °C, powered, steady state. The reviewer's habit is to sweep mentally through: power-off/partial power, start-up/ramp, hot-plug, Vin,min/Vin,max, TA,max/TA,min, fault/short/surge, sleep, and reset/mid-transaction. Each mode hides a known class.

### Cited Findings
- **Power-off / partial power:** back-powering via ESD diodes (P11, D3) — [TI SLVAEX7A](https://www.ti.com/document-viewer/lit/html/SLVAEX7A/GUID-E452EFF0-F3E5-432E-AA6E-DD754B2F4892), [TI SCDA015](https://ti.com/lit/scda015). Sneak path energising a spacecraft bus with battery disconnected — [NASA LLIS-0573](https://standards.globalspec.com/std/1225065/nasa-llis-0573). Verified.
- **Start-up / ramp:** sequencing (P15), inrush (P12), hot-swap SOA at start-up (P13) — [TI SLVA673](https://ti.com/lit/SLVA673); boot-strap state of strap pins (D1) and peripherals in safe state while MCU held in reset — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist). Verified.
- **Brown-out / low battery:** device loops through brown-outs at boot, corrupting external flash and bricking units (LTE e-bike anecdote) — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist). Verified. Dropout at Vin,min (P6) Std.
- **Reset mid-transaction:** MCU reset leaves I2C SDA stuck low; slave needs power cycle or 9-clock recovery — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist). Verified. (Seed: slave without reset line on a bus with no way to toggle SCL — hard to grade, P.)
- **Sleep:** debug interface cut off by power gating in sleep — [azonenberg](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md). Verified. Leakage of dividers / pull-ups dominating sleep current — Std (not opened); gradeable as Y (sum of static divider currents vs sleep budget in brief).
- **Temperature extremes:** electrolytic ESR rise at cold destabilises LDO — [TI SNVA337](https://ti.com/lit/pdf/snva337); SOA derating at hot — [TI SLVAFF0](https://ti.com/document-viewer/lit/html/slvaff0); inductor Isat falls with temperature — [TI SSZTAV7](https://ti.com/document-viewer/lit/html/SSZTAV7/GUID-31E44ACA-4946-45DA-A962-A8753B8890A2); op-amp CMR specified over temperature narrower — [TI SLOA277B](https://www.ti.com/document-viewer/lit/html/SLOA277B/GUID-EFCC8464-CF16-4EA1-A67C-C24D4BE8C9ED). Verified. PTC hold-current derating, LDO TJ — Std.
- **Fault / surge / ESD:** TVS clamp (R1) — [ST TN1517](https://www.st.com/resource/en/technical_note/tn1517-faq-tvs-stmicroelectronics.pdf); start-into-short — [TI SLVA673](https://ti.com/lit/SLVA673); reverse polarity applied in test damaged Magellan PCU — [AAC NASA article](https://www.allaboutcircuits.com/news/nasa-basic-electrical-engineering-mistakes/). Verified.
- **Over-range input:** op-amp phase reversal (A2) — [TI SLOA277B](https://ti.com/document-viewer/lit/html/SLOA277B/GUID-F2C6BF1F-B862-4B4F-B4B6-B932FB60C031). Verified.
- **Hot-plug / cable variant:** e-marked USB-C cable (D12) — [kernel.org](https://people.kernel.org/bleung/how-to-design-a-proper-usb-c-power-sink-hint-not-the-way-raspberry-pi-4). Verified.
- **Turn-off of inductive load:** flyback (R3) — Std.

### Inferences
- To keep the trap fair, the task brief should state the operating envelope (Vin range, TA range, "sensor rail is switched off in sleep", "board must survive IEC 61000-4-2 / 24 V surge") without hinting at the fault; the fault then follows directly from that stated envelope plus the datasheet excerpt.
- ngspice can grade several mode faults deterministically if the grader (not the agent) runs a hidden corner: e.g. Vin,min transient for dropout, a power-off DC operating point for back-powering (current into the unpowered VDD node), a surge pulse into the TVS model, a −0.5 V input for phase reversal (requires a macromodel with that behaviour).

### Gaps
- No quantitative source found on what fraction of field failures occur in these non-nominal modes.

---

## Key question 4: What checklists and post-mortems say is most missed; statistics on respins, first-pass success, field failures

### Takeaway
Hard, recent, PCB-specific statistics on respin root causes are scarce and mostly secondary. The best numbers are: an average of 2.9 respins per PCB project (Lifecycle Insights, via I-Connect007; methodology unstated), and for ASICs (not PCBs) first-silicon success of 14% in 2024 falling to 5% in 2026 (Wilson Research Group / Siemens), with functional/logic errors the leading respin cause. Checklists converge on the same items: pin mapping/footprint, pull-ups/straps/reset, level compatibility, TX/RX, decoupling per datasheet, capacitor derating, regulator stability, sequencing, protection.

### Cited Findings
**Statistics**
- Average PCB design project requires 2.9 respins (Lifecycle Insights study; year/sample not stated) — [I-Connect007 "Cutting Respins"](https://iconnect007.com//article/125926/cutting-respins-journey-to-the-singlespin-pcb/125929/design). Verified secondary; primary report not retrieved (the 2021 Lifecycle Insights "Shift-Left" PDF at [Siemens/Supplyframe](https://siemens.supplyframe.com/pcbdesignexcellence/pdf/2021shiftleft.pdf) downloaded but could not be text-extracted this session).
- Same article: most respins stem from simple design mistakes or bad assumptions; skipping subject-matter-expert review caused the author two respins on power sequencing; respins cost tens of thousands to millions of dollars — [I-Connect007](https://iconnect007.com//article/125926/cutting-respins-journey-to-the-singlespin-pcb/125929/design). Verified.
- Lifecycle Insights 2021 study links complexity to more change orders and respins — (search snippet of [Siemens/Supplyframe PDF](https://siemens.supplyframe.com/pcbdesignexcellence/pdf/2021shiftleft.pdf)). Partially verified.
- Lee Ritchey (co-author *Right the First Time*): one respin scenario ≈ 6 weeks and $2 M — [I-Connect007 Ritchey interview](https://iconnect007.com/article/125829/lee-ritchey-on-reducing-respins-by-one/125832/design) (search snippet only).
- PCD&F salary survey: nearly 60% of respondents produce 1–5 respins per year (different measure) — [Circuits Assembly](https://www.circuitsassembly.com/ca/editorial/menu-features/42616-among-pcb-design-raises-are-up-benefits-are-down-and-deadlines-don-t-budge.html) (snippet).
- ASIC (not PCB): first-silicon success 14% (14.4%) in 2024, lowest in 20+ years — [Siemens Verification Horizons 2025](https://blogs.sw.siemens.com/verificationhorizons/2025/09/03/why-first-silicon-success-is-getting-harder-for-system-companies); 5% in the 2026 study, with authors stating no single factor is shown to be causal — [Siemens 2026 functional verification study](https://blogs.sw.siemens.com/verificationhorizons/2026/09/08/the-2026-functional-verification-study/); logic/functional errors remain the leading respin cause — [Semiconductor Engineering](https://semiengineering.com/first-time-silicon-success-plummets). Verified (snippets). Note: these are chip respins and must not be presented as PCB data.
- NASA: design errors ≈ 25% of space-borne failures 1962–1988 (logic design error paper) — [NTRS 20000033627](https://ntrs.nasa.gov/api/citations/20000033627/downloads/20000033627.pdf) (search snippet; not opened).
- Altium: "incorrect or overly tight footprints are a leading cause of first-pass failures"; symbol-to-footprint mapping errors a leading cause even among experienced engineers — [Altium PCB first-pass yield](https://resources.altium.com/p/pcb-first-pass-yield) (snippet). No percentage given.
- A vendor claim that design errors including footprints cause "up to 60% of prototype failures" cites only unnamed "industry data" — treat as unverified ([JLCPCB verification guide](https://jlcpcb.com/blog/pcb-design-verification-guide), snippet). A "$28,000 average respin cost" figure from Flux has no named source — unverified ([Flux](https://www.flux.ai/p/blog/pcb-design-review-process)).
- I-Connect007 2020 anonymous survey of most common design errors: categories include footprint issues, PCBA alignment, mechanical tolerance chain, "short schedule limits detailed checking"; percentages only in an image, respondent count not stated — [I-Connect007 "Oops I did it again"](https://iconnect007.com/article/125571/oops-i-did-it-again-survey-details-most-common-design-errors/125574/design). Verified (fetched).

**Checklist consensus on most-missed items**
- azonenberg schematic checklist (widely used open-source): pin numbers vs datasheet; symbol vs package; thermal pads to correct rail; DC-bias derating; LDO ESR stability; sequencing; decoupling per vendor; logic levels; open-drain pull-ups; TX/RX; enable polarity; crystal load caps; strap pins; ESD on off-board lines; errata — [GitHub](https://github.com/azonenberg/pcb-checklist/blob/master/schematic-checklist.md). Verified.
- Memfault (firmware-side review): reset pull is "a common failure"; I2C address uniqueness; UART cross-wiring and RTS/CTS label confusion; peripheral/pin-mux conflicts; peripherals safe while MCU in reset; bus recovery after reset — [Memfault](https://interrupt.memfault.com/blog/schematic-review-checklist). Verified.
- Altium: each ERC warning must be judged; change list for repeat reviews — [Altium checklist](https://resources.altium.com/p/schematic-review-checklist). Verified snippet. OHWR checklist — [ohwr.org](https://ohwr.org/project/ed/wikis/schematics-checklist) (not opened).
- Independent reviewer: "Self-review catches typos; peer review catches design assumptions" — attributed to a Cadence/PCBSync-style checklist (snippet; [Cadence 2024 checklist](https://resources.pcb.cadence.com/blog/2024-electrical-schematic-design-checklist)), unverified attribution.
- NASA lessons: reversed tantalum polarity on CALIPSO drawings (failure in T/V test); reverse voltage applied to Magellan PCU in an unsupervised test — [AAC summary](https://www.allaboutcircuits.com/news/nasa-basic-electrical-engineering-mistakes/). Verified. "High-reliability parts do not protect against a weak design" — [NASA GSFC recent mission failures](https://ntrs.nasa.gov/api/citations/20230009389/downloads/recent-mission-failures-06-22%20.pdf) (snippet).

### Inferences
- The checklists' emphasis matches the catalogue's highest-value seeds: pin mapping (C4), pull/strap/reset states (D1, D2, D9), level compatibility and tolerance (D3, D6), and power-stage datasheet conformance (P1–P3, P15).
- The I-Connect007 relay case and the Raspberry Pi 4 USB-C case are the two best-documented "simple fault, expensive consequence" stories for motivating task design.

### Gaps
- No primary, recent, PCB-specific study with a percentage breakdown of respin root causes was found; the Lifecycle Insights primary report was not readable offline here.
- No published first-pass success rate for PCBs (as opposed to ASICs) found.
- No field-failure root-cause statistics for boards (e.g. % from design vs manufacturing vs components) found this session; IPC or reliability-society sources would be the next place to look.
