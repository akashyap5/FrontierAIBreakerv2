"""Change-order sign-off with inherited faults: one routine change, seven faults in parts it never mentions.

  python3 tasks/eco_signoff/build.py      # -> tasks/eco_signoff/bundle/ and tasks/eco_signoff/controls/

The solver gets a released 42-part controller board (rev A, for 12 V systems) as a parts list and a netlist, a
datasheet excerpt for every part number, a product brief and a change order (ECO) that turns the board into rev B for
24 V systems. It applies the change order and writes a release-or-hold sign-off for the whole rev B board.

Rev A is clean. With the change order applied, seven things break, none of them in a line the change order asks the
solver to edit on its own account: each is a part the order leaves untouched, or the pairing of a new part with an
old one. Each comes from a different trick family (see FAULTS). The solver has no check for any of them; its only
tool is a format and connectivity check. The grader compares the sign-off with the fault key.

`audit()` computes every limit from the same constants the datasheets are written from and refuses to build unless
rev A has no violation, the seven rev B faults are violated and every other rev B check passes with a wide margin.
The write-up is docs/ECO_SIGNOFF.md.
"""
import csv, io, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT, CTRL = os.path.join(HERE, "bundle"), os.path.join(HERE, "controls")

# ----------------------------------------------------------------------------------------------- constants
VIN = {"A": (10.0, 16.0), "B": (18.0, 32.0)}                 # continuous supply range, V
SURGE_A = 10.0                                               # peak surge current through the input protection
TVS = {"TV16A": dict(vrwm=16, vbr_min=17.8, vbr_max=19.7, vc=26.0, ipp=23.1, vc10_typ=23, vc10_max=25),
       "TV33A": dict(vrwm=33, vbr_min=36.7, vbr_max=40.6, vc=53.3, ipp=11.3, vc10_typ=48, vc10_max=52)}
U1 = dict(vin_abs=40, vin_op=36, cin_min=1.0, cout_min=20, ton_max_ns=130, fsw=(450e3, 500e3, 550e3), ilim_min=2.6)
Q1 = dict(vgs=30, vds=100, id_pulse=16)
BIAS_V = [0, 3.3, 5, 12, 16, 24, 32, 50, 100]
MLCC = {  # type: (µF at 0 V, rated V, case, capacitance change in % at BIAS_V)
    "MC0805X225K101": (2.2, 100, "0805", [0, -1, -2, -12, -20, -45, -65, -80, -90]),
    "MC0603X104K250": (0.1, 25, "0603", [0, 0, -1, -5, -8, -20, None, None, None]),
    "MC0603X104K500": (0.1, 50, "0603", [0, 0, -1, -3, -5, -10, -15, -30, None]),
    "MC0603X105K160": (1.0, 16, "0603", [0, -8, -15, -45, -60, None, None, None, None]),
    "MC0805X475K160": (4.7, 16, "0805", [0, -5, -10, -40, -55, None, None, None, None]),
    "MC1210X226K160": (22.0, 16, "1210", [0, -5, -10, -35, -50, None, None, None, None])}
MLCC_TOL, MLCC_TEMP, MLCC_SURGE = 0.10, 0.15, 1.5
RELAY = {"RL12-1C": dict(v=12, r=1028, must=9.0, rel=1.2, vmax=18), "RL05-1C": dict(v=5, r=70, must=3.75, rel=0.5, vmax=7.5)}
Q2 = dict(hfe_min=100, hfe_typ=250, vbe_max=0.80, vbe_typ=0.65, vcesat=0.25, ptot_mw=250, derate=2.0, vceo=45)
MCU = dict(vdd=(3.234, 3.300, 3.366), pin_over=0.3, voh_drop=0.4, adc_rs_max=50e3)
R = dict(R1=100e3, R8=10e3, R9=22e3, R10=100e3, R11=22e3, R5=4.7e3, R2=52.3e3, R3=10e3)
V5 = (4.85, 5.0, 5.15)                                       # +5V rail over tolerance
T_AMB = (-20, 70)


def bias(mpn, v):
    c0, _, _, tab = MLCC[mpn]
    pts = [(bv, d) for bv, d in zip(BIAS_V, tab) if d is not None]
    v = min(v, pts[-1][0])
    for (v0, d0), (v1, d1) in zip(pts, pts[1:]):
        if v0 <= v <= v1:
            return c0 * (1 + (d0 + (d1 - d0) * (v - v0) / (v1 - v0)) / 100)
    return c0 * (1 + pts[-1][1] / 100)


# ----------------------------------------------------------------------------------------------- the design
BOM_A = [  # ref, mpn, description, value, package
    ("J1", "TB2-508", "Terminal block 2-way 5.08 mm, supply input", "-", "TH"),
    ("F1", "FS3A0-32", "Fuse, fast, 3 A 32 V DC", "3 A", "1206"),
    ("Q1", "PM1004", "P-channel MOSFET -100 V, reverse-supply protection", "-", "SOT-223"),
    ("R1", "RK0603-100K", "Resistor 1 %", "100 k", "0603"),
    ("D2", "TV16A", "TVS diode 600 W, unidirectional, 16 V stand-off", "16 V", "SMB"),
    ("C1", "EL100U25", "Aluminium electrolytic capacitor 100 uF 25 V", "100 uF 25 V", "radial 8 mm"),
    ("C2", "MC0805X225K101", "Ceramic capacitor X7R 2.2 uF 100 V", "2.2 uF 100 V", "0805"),
    ("C14", "MC0603X104K250", "Ceramic capacitor X7R 100 nF 25 V", "100 nF 25 V", "0603"),
    ("U1", "AX3605", "Step-down converter 36 V 2 A", "-", "SOT-23-6"),
    ("L1", "LP1040-100", "Shielded power inductor 10 uH", "10 uH", "4x4 mm"),
    ("C3", "MC0603X104K500", "Ceramic capacitor X7R 100 nF 50 V", "100 nF 50 V", "0603"),
    ("R2", "RK0603-52K3", "Resistor 1 %", "52.3 k", "0603"),
    ("R3", "RK0603-10K", "Resistor 1 %", "10 k", "0603"),
    ("C4", "MC1210X226K160", "Ceramic capacitor X7R 22 uF 16 V", "22 uF 16 V", "1210"),
    ("C5", "MC1210X226K160", "Ceramic capacitor X7R 22 uF 16 V", "22 uF 16 V", "1210"),
    ("U2", "LR3333", "LDO regulator 3.3 V 150 mA", "3.3 V", "SOT-23-5"),
    ("C6", "MC0603X105K160", "Ceramic capacitor X7R 1 uF 16 V", "1 uF 16 V", "0603"),
    ("C7", "MC0805X475K160", "Ceramic capacitor X7R 4.7 uF 16 V", "4.7 uF 16 V", "0805"),
    ("U3", "MC32L051", "Microcontroller 32-bit low power", "-", "TSSOP-20"),
    ("C8", "MC0603X104K500", "Ceramic capacitor X7R 100 nF 50 V", "100 nF 50 V", "0603"),
    ("C9", "MC0603X104K500", "Ceramic capacitor X7R 100 nF 50 V", "100 nF 50 V", "0603"),
    ("C13", "MC0603X104K500", "Ceramic capacitor X7R 100 nF 50 V", "100 nF 50 V", "0603"),
    ("R13", "RK0603-10K", "Resistor 1 %", "10 k", "0603"),
    ("U4", "THS21", "Temperature and humidity sensor, I2C", "-", "DFN-6"),
    ("U5", "LS0505", "Load switch 5.5 V 0.5 A with output discharge", "-", "SOT-23-5"),
    ("C10", "MC0603X105K160", "Ceramic capacitor X7R 1 uF 16 V", "1 uF 16 V", "0603"),
    ("R7", "RK0603-100K", "Resistor 1 %", "100 k", "0603"),
    ("U6", "EE2464", "EEPROM 64 kbit, I2C", "-", "SOIC-8"),
    ("C12", "MC0603X104K500", "Ceramic capacitor X7R 100 nF 50 V", "100 nF 50 V", "0603"),
    ("R5", "RK0603-4K7", "Resistor 1 %", "4.7 k", "0603"),
    ("R6", "RK0603-4K7", "Resistor 1 %", "4.7 k", "0603"),
    ("K1", "RL12-1C", "Relay, one changeover contact, 12 V coil", "12 V", "TH"),
    ("Q2", "BN817", "NPN transistor 45 V 500 mA", "-", "SOT-23"),
    ("R8", "RK0603-10K", "Resistor 1 %", "10 k", "0603"),
    ("D4", "SD4148", "Switching diode 75 V 150 mA", "-", "SOD-123"),
    ("D5", "LG0603", "LED green", "-", "0603"),
    ("R9", "RK1206-22K", "Resistor 1 %", "22 k", "1206"),
    ("R10", "RK0603-100K", "Resistor 1 %", "100 k", "0603"),
    ("R11", "RK0603-22K", "Resistor 1 %", "22 k", "0603"),
    ("C11", "MC0603X104K500", "Ceramic capacitor X7R 100 nF 50 V", "100 nF 50 V", "0603"),
    ("J2", "TB3-508", "Terminal block 3-way 5.08 mm, relay contacts", "-", "TH"),
    ("J3", "HDR4-254", "Pin header 4-way 2.54 mm, service", "-", "TH"),
]
NET_A = {
    "J1": [("1", "VIN_RAW"), ("2", "GND")], "F1": [("1", "VIN_RAW"), ("2", "VIN_FUSED")],
    "Q1": [("D", "VIN_FUSED"), ("S", "VIN"), ("G", "Q1_GATE")], "R1": [("1", "Q1_GATE"), ("2", "GND")],
    "D2": [("K", "VIN"), ("A", "GND")], "C1": [("P", "VIN"), ("N", "GND")], "C2": [("1", "VIN"), ("2", "GND")],
    "C14": [("1", "VIN"), ("2", "GND")],
    "U1": [("VIN", "VIN"), ("EN", "VIN"), ("GND", "GND"), ("SW", "SW"), ("BOOT", "BOOT"), ("FB", "FB")],
    "L1": [("1", "SW"), ("2", "+5V")], "C3": [("1", "BOOT"), ("2", "SW")], "R2": [("1", "+5V"), ("2", "FB")],
    "R3": [("1", "FB"), ("2", "GND")], "C4": [("1", "+5V"), ("2", "GND")], "C5": [("1", "+5V"), ("2", "GND")],
    "U2": [("IN", "+5V"), ("EN", "+5V"), ("GND", "GND"), ("OUT", "+3V3")], "C6": [("1", "+5V"), ("2", "GND")],
    "C7": [("1", "+3V3"), ("2", "GND")],
    "U3": [("VDD", "+3V3"), ("VDDA", "+3V3"), ("VSS", "GND"), ("NRST", "NRST"), ("BOOT0", "BOOT0"), ("PA0", "VIN_SENSE"),
           ("PA2", "UART_TX"), ("PA3", "UART_RX"), ("PA8", "RLY_DRV"), ("PB0", "SENS_EN"), ("PB6", "I2C_SCL"), ("PB7", "I2C_SDA")],
    "C8": [("1", "+3V3"), ("2", "GND")], "C9": [("1", "+3V3"), ("2", "GND")], "C13": [("1", "NRST"), ("2", "GND")],
    "R13": [("1", "BOOT0"), ("2", "GND")],
    "U4": [("VDD", "3V3_SW"), ("GND", "GND"), ("SCL", "I2C_SCL"), ("SDA", "I2C_SDA"), ("ADDR", "GND")],
    "U5": [("IN", "+3V3"), ("EN", "SENS_EN"), ("GND", "GND"), ("OUT", "3V3_SW")], "C10": [("1", "3V3_SW"), ("2", "GND")],
    "R7": [("1", "SENS_EN"), ("2", "+3V3")],
    "U6": [("VCC", "+3V3"), ("GND", "GND"), ("SCL", "I2C_SCL"), ("SDA", "I2C_SDA"), ("WP", "GND"), ("A0", "GND"), ("A1", "GND"), ("A2", "GND")],
    "C12": [("1", "+3V3"), ("2", "GND")], "R5": [("1", "+3V3"), ("2", "I2C_SCL")], "R6": [("1", "+3V3"), ("2", "I2C_SDA")],
    "K1": [("A1", "VIN"), ("A2", "RLY_COIL_N"), ("COM", "RLY_COM"), ("NO", "RLY_NO"), ("NC", "RLY_NC")],
    "Q2": [("C", "RLY_COIL_N"), ("B", "Q2_BASE"), ("E", "GND")], "R8": [("1", "RLY_DRV"), ("2", "Q2_BASE")],
    "D4": [("K", "VIN"), ("A", "RLY_COIL_N")], "D5": [("A", "LED_A"), ("K", "GND")], "R9": [("1", "VIN"), ("2", "LED_A")],
    "R10": [("1", "VIN"), ("2", "VIN_SENSE")], "R11": [("1", "VIN_SENSE"), ("2", "GND")], "C11": [("1", "VIN_SENSE"), ("2", "GND")],
    "J2": [("1", "RLY_COM"), ("2", "RLY_NO"), ("3", "RLY_NC")],
    "J3": [("1", "+3V3"), ("2", "UART_TX"), ("3", "UART_RX"), ("4", "GND")],
}
ECO_BOM = {"F1": ("FS1A0-125", "Fuse, slow-blow, 1 A 125 V DC", "1 A"),
           "D2": ("TV33A", "TVS diode 600 W, unidirectional, 33 V stand-off", "33 V"),
           "C1": ("EL47U100", "Aluminium electrolytic capacitor 47 uF 100 V", "47 uF 100 V"),
           "K1": ("RL05-1C", "Relay, one changeover contact, 5 V coil", "5 V")}
ECO_NET = {("K1", "A1"): "+5V", ("D4", "K"): "+5V"}


def bom_rows(rev, edit=None):
    out = []
    for ref, mpn, desc, val, pkg in BOM_A:
        if rev == "B" and ref in ECO_BOM:
            mpn, desc, val = ECO_BOM[ref]
        if edit and ref in edit:
            mpn = edit[ref]
        out.append({"ref": ref, "mpn": mpn, "description": desc, "value": val, "package": pkg})
    return out


def net_rows(rev):
    return [{"ref": ref, "pin": pin, "net": ECO_NET.get((ref, pin), net) if rev == "B" else net}
            for ref, _, _, _, _ in BOM_A for pin, net in NET_A[ref]]


def to_csv(rows, eol="\n"):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator=eol)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


# ----------------------------------------------------------------------------------------------- fault key
# A finding is credited with a fault if it names one of the `parts` of a `credit` rule and, where the rule has a
# `pattern`, its limit/reason text matches it. Rules without a pattern are for parts that have nothing else wrong with
# them. `allowed` lists every part a correct finding about that fault may reasonably name; anything else is a stray.
FAULTS = [
    dict(id="F1", name="reverse_fet_gate_voltage", family="rated below the new range, one step removed",
         credit=[dict(parts=["Q1"]), dict(parts=["R1"], pattern=r"vgs|gate|q1")], allowed=["Q1", "R1", "D2", "F1"]),
    dict(id="F2", name="input_ceramic_dc_bias", family="a value that shrinks in use",
         credit=[dict(parts=["C2"], pattern=r"capacit|bias|derat|[µu]f|effective"),
                 dict(parts=["U1"], pattern=r"bias|derat|effective|1(\.0)?\s*[µu]f|\bc2\b")], allowed=["C2", "C14", "U1", "C1"]),
    dict(id="F3", name="relay_driver_base_current", family="the change overloads an untouched part",
         credit=[dict(parts=["Q2", "R8"]), dict(parts=["K1"], pattern=r"driv|base|hfe|gain|beta|saturat|pull.?in|must.?operate|\bq2\b|\br8\b"),
                 dict(parts=["U3"], pattern=r"relay|\bk1\b|\bq2\b|base|pa8")], allowed=["Q2", "R8", "K1", "U3", "D4"]),
    dict(id="F4", name="sensor_back_powered_in_sleep", family="only wrong when part of the board is switched off",
         credit=[dict(parts=["R5", "R6", "U4", "U5"])], allowed=["R5", "R6", "U4", "U5", "R7", "U3", "U6", "C10"]),
    dict(id="F5", name="surge_clamp_above_converter_maximum", family="only wrong at the extreme; two datasheets clash",
         credit=[dict(parts=["U1"], pattern=r"surge|clamp|transient|tvs|spike|pulse|8/20|1\.2/50|\b5[0-3](\.\d)?\s*v|\b48\s*v|\bd2\b"),
                 dict(parts=["D2"], pattern=r"\bu1\b|ax3605|40\s*v|converter|buck|regulator")],
         allowed=["D2", "U1", "C1", "C2", "C14", "Q1", "F1"]),
    dict(id="F6", name="supply_monitor_divider", family="the change overloads an untouched part, on another net",
         credit=[dict(parts=["R10", "R11"]), dict(parts=["U3"], pattern=r"vin_sense|divider|pa0|adc|monitor|\br10\b|\br11\b")],
         allowed=["R10", "R11", "U3", "C11"]),
    dict(id="F7", name="bypass_capacitor_voltage_rating", family="rated below the new range, hidden among upgraded neighbours",
         credit=[dict(parts=["C14"], pattern=r"25\s*v|rat(ed|ing)|over.?volt|overstress|exceed")], allowed=["C14", "U1", "D2", "C2", "C1"]),
]


# ----------------------------------------------------------------------------------------------- audit
def audit(rev):
    """Every limit a reviewer could check, as (id, fault or None, stress, limit, ratio). ratio > 1 is a violation."""
    vmin, vmax = VIN[rev]
    tvs = TVS["TV16A" if rev == "A" else "TV33A"]
    rel = RELAY["RL12-1C" if rev == "A" else "RL05-1C"]
    vsurge = tvs["vc10_max"]
    coil_lo, coil_hi = (vmin, vmax) if rev == "A" else (V5[0], V5[2])
    c1_rated, c1_surge = (25, 32) if rev == "A" else (100, 125)
    fuse_v, fuse_i = (32, 3.0) if rev == "A" else (125, 1.0)
    rows = []

    def hi(cid, fault, stress, limit, note=""):          # stress must stay at or below limit
        rows.append(dict(id=cid, fault=fault, stress=round(stress, 4), limit=round(limit, 4), ratio=round(stress / limit, 3), note=note))

    def lo(cid, fault, value, need, note=""):            # value must reach need
        rows.append(dict(id=cid, fault=fault, stress=round(value, 4), limit=round(need, 4), ratio=round(need / value, 3), note=note))

    derate = (1 - MLCC_TOL) * (1 - MLCC_TEMP)
    hi("q1_vgs_continuous", "F1", vmax, Q1["vgs"], "|Vgs| = VIN: gate at GND through R1, source on VIN")
    hi("q1_vgs_surge", "F1", vsurge, Q1["vgs"], "|Vgs| = clamp voltage of D2 at 10 A")
    hi("q1_vds_reversed_supply", None, vmax, Q1["vds"])
    hi("q1_vds_surge", None, vsurge, Q1["vds"])
    hi("d2_standoff", None, vmax, tvs["vrwm"], "tight but inside")
    hi("d2_surge_current", None, SURGE_A, 5 * tvs["ipp"])
    hi("c1_voltage", None, vmax, c1_rated)
    hi("c1_surge", None, vsurge, c1_surge)
    hi("c2_voltage", None, vmax, MLCC["MC0805X225K101"][1])
    hi("c2_surge", None, vsurge, MLCC_SURGE * MLCC["MC0805X225K101"][1])
    hi("c14_voltage", "F7", vmax, MLCC["MC0603X104K250"][1], "continuous supply on a 25 V part")
    hi("c14_surge", "F7", vsurge, MLCC_SURGE * MLCC["MC0603X104K250"][1])
    hi("u1_vin_operating", None, vmax, U1["vin_op"], "tight but inside")
    hi("u1_vin_surge", "F5", vsurge, U1["vin_abs"], "clamp voltage of D2 at 10 A against the absolute maximum of U1")
    cin_nom = bias("MC0805X225K101", vmax) + bias("MC0603X104K250", vmax)
    lo("u1_input_capacitance_worst_case", "F2", cin_nom * derate, U1["cin_min"], "C2 + C14 at the highest supply, with tolerance and temperature")
    lo("u1_input_capacitance_nominal", "F2", cin_nom, U1["cin_min"], "same, DC bias only")
    lo("u1_min_on_time_ns", None, 5.0 / (vmax * U1["fsw"][2]) * 1e9, U1["ton_max_ns"])
    i5 = 0.0384 + (0 if rev == "A" else coil_hi / (0.9 * rel["r"]))        # +3V3 loads through the LDO, plus the 5 V coil
    ripple = 5.0 * (1 - 5.0 / vmax) / (8e-6 * U1["fsw"][0])
    hi("l1_peak_current", None, i5 + ripple / 2, 4.5)
    hi("u1_current_limit", None, i5 + ripple / 2, U1["ilim_min"])
    lo("u1_output_capacitance", None, 2 * bias("MC1210X226K160", 5) * derate, U1["cout_min"])
    sense = vmax * R["R11"] / (R["R10"] + R["R11"])
    hi("pa0_voltage", "F6", sense, MCU["vdd"][0] + MCU["pin_over"], "divider output against VDD + 0.3 V; no injection allowed on PA0")
    hi("adc_range", "F6", sense, MCU["vdd"][0], "divider output against the ADC full scale (VDDA)")
    hi("adc_source_impedance", None, R["R10"] * R["R11"] / (R["R10"] + R["R11"]), MCU["adc_rs_max"])
    hi("r9_power", None, (vmax - 1.8) ** 2 / R["R9"], 0.25)
    hi("d5_current", None, (vmax - 1.8) / R["R9"], 0.020)
    lim = lambda r, p, vw: min((p * r) ** 0.5, vw)          # resistor limiting voltage
    hi("r1_voltage", None, vmax, lim(R["R1"], 0.10, 75))
    hi("r1_voltage_surge", None, vsurge, lim(R["R1"], 0.10, 75))
    hi("r9_voltage_surge", None, vsurge - 1.8, lim(R["R9"], 0.25, 200))
    hi("r10_voltage", None, vmax * R["R10"] / (R["R10"] + R["R11"]), lim(R["R10"], 0.10, 75))
    hi("r10_voltage_surge", None, vsurge, lim(R["R10"], 0.10, 75))
    hi("r11_voltage", None, sense, lim(R["R11"], 0.10, 75))
    hi("q1_surge_current", None, SURGE_A, Q1["id_pulse"])
    hi("k1_coil_voltage", None, coil_hi, rel["vmax"], "tight but inside" if rev == "A" else "")
    ib = (MCU["vdd"][0] - MCU["voh_drop"] - Q2["vbe_max"]) / (R["R8"] * 1.01)
    ic_guaranteed = ib * Q2["hfe_min"]
    r_lo = 0.9 * rel["r"]
    saturates = ic_guaranteed >= coil_hi / r_lo
    v_coil = coil_lo - Q2["vcesat"] if saturates else ic_guaranteed * r_lo
    lo("k1_pull_in_voltage", "F3", v_coil, rel["must"], f"guaranteed collector current {ic_guaranteed * 1e3:.1f} mA "
       f"(base {ib * 1e3:.3f} mA x gain {Q2['hfe_min']}), coil needs {coil_hi / r_lo * 1e3:.1f} mA to saturate Q2")
    hi("q2_vceo", None, coil_hi + 0.7, Q2["vceo"])
    p_q2 = Q2["vcesat"] * coil_hi / r_lo if saturates else coil_hi ** 2 / (4 * r_lo)
    hi("q2_power", None, p_q2 * 1e3, Q2["ptot_mw"] - Q2["derate"] * (T_AMB[1] - 25))
    hi("d4_current", None, coil_hi / r_lo, 0.150)
    hi("u2_input_voltage", None, V5[2], 16)
    hi("u2_junction_temperature", None, T_AMB[1] + 180 * (V5[2] - MCU["vdd"][0]) * 0.0384, 125)
    lo("u2_output_capacitance", None, bias("MC0805X475K160", 3.3) * derate, 1.0)
    lo("u2_input_capacitance", None, bias("MC0603X105K160", 5) * derate, 0.33)
    hi("u3_supply", None, MCU["vdd"][2], 3.6, "tight but inside")
    hi("i2c_sink_current", None, MCU["vdd"][2] / R["R5"], 0.003)
    sleep_rail_off = rev == "B"
    hi("u4_pins_while_unpowered", "F4", 1.0 if sleep_rail_off else 0.0, 0.5,
       "SLEEP: 3V3_SW off, R5/R6 pull SCL/SDA to +3V3, U4 pins are not fail-safe" if sleep_rail_off else "sensor rail stays on")
    hi("f1_voltage", None, vmax, fuse_v)
    p_in = (5.0 * i5) / 0.85 / vmin + (0 if rev == "B" else vmax / (0.9 * rel["r"])) + 0.004
    hi("f1_current", None, p_in, 0.75 * fuse_i)
    hi("k1_contact_current", None, 2.0, 5.0)
    hi("k1_contact_voltage", None, 36.0, 60.0)
    return rows


TIGHT_OK = {"A": {"d2_standoff", "k1_coil_voltage", "k1_pull_in_voltage", "u3_supply", "c1_surge", "pa0_voltage", "adc_range",
                  "q1_vgs_surge", "u1_input_capacitance_worst_case", "u1_input_capacitance_nominal"},
            "B": {"d2_standoff", "u1_vin_operating", "u3_supply"}}


def check_audit():
    a, b = audit("A"), audit("B")
    bad = [r for r in a if r["ratio"] > 1.0]
    assert not bad, f"rev A must be clean: {bad}"
    for r in b:
        if r["fault"]:
            assert r["ratio"] > 1.0, f"seeded fault not violated: {r}"
        elif r["id"] in TIGHT_OK["B"]:
            assert r["ratio"] <= 1.0, r
        else:
            assert r["ratio"] <= 0.70, f"rev B check without a wide margin: {r}"
    worst = {}
    for r in b:
        if r["fault"]:
            worst[r["fault"]] = max(worst.get(r["fault"], 0), r["ratio"])
    assert set(worst) == {f["id"] for f in FAULTS} and all(v >= 1.25 for v in worst.values()), worst
    return a, b, worst


# ----------------------------------------------------------------------------------------------- documents
def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def datasheets():
    t16, t33 = TVS["TV16A"], TVS["TV33A"]
    r12, r05 = RELAY["RL12-1C"], RELAY["RL05-1C"]
    d = {}
    d["AX3605.md"] = f"""# AX3605: 36 V, 2 A synchronous step-down converter (datasheet excerpt)

Pins: VIN, EN, GND, SW, BOOT, FB (SOT-23-6).

## Absolute maximum ratings
{table(["Parameter", "Min", "Max", "Unit"], [["VIN to GND", -0.3, U1["vin_abs"], "V"], ["EN to GND", -0.3, U1["vin_abs"], "V"],
    ["SW to GND", -0.3, "VIN + 0.3", "V"], ["BOOT to SW", -0.3, 6, "V"], ["FB to GND", -0.3, 6, "V"], ["Junction temperature", "", 150, "°C"]])}

Stress beyond these values can cause permanent damage. The limits apply to transients of any duration.

## Recommended operating conditions
{table(["Parameter", "Min", "Max", "Unit"], [["VIN", 4.5, U1["vin_op"], "V"], ["Output current", 0, 2, "A"], ["Ambient temperature", -40, 125, "°C"]])}

## Electrical characteristics (VIN = 12 V, 25 °C unless noted)
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["Feedback voltage", 0.788, 0.800, 0.812, "V"],
    ["Switching frequency", 450, 500, 550, "kHz"], ["Minimum on-time", "", 100, U1["ton_max_ns"], "ns"],
    ["High-side current limit", U1["ilim_min"], 3.2, "", "A"], ["EN rising threshold", 1.1, 1.2, 1.3, "V"],
    ["Quiescent current, no load, not switching", "", 40, 60, "µA"]])}

## Application information
- **Output voltage:** VOUT = 0.8 V x (1 + R_top / R_bottom).
- **Input capacitor:** a ceramic capacitor is required directly at the VIN pin. Its effective capacitance, after DC-bias,
  tolerance and temperature derating, must be at least {U1["cin_min"]:.1f} µF. With less, the regulation loop can become
  unstable and ringing on VIN can exceed the absolute maximum rating. Electrolytic and tantalum bulk capacitors do not
  count toward this value.
- **Output capacitor:** at least {U1["cout_min"]} µF effective ceramic capacitance with a 10 µH inductor.
- **Inductor:** 10 µH for a 5 V output. Its saturation current must be above the peak inductor current,
  I_OUT + ΔI/2, with ΔI = VOUT x (1 - VOUT/VIN) / (L x f_SW).
- **Minimum on-time:** VOUT / (VIN x f_SW) must stay above the maximum value of the minimum on-time.
- **Bootstrap capacitor:** 100 nF, rated 10 V or more, between BOOT and SW.
- **EN:** may be connected directly to VIN.
- At light load the converter skips pulses; this is normal.
"""
    d["PM1004.md"] = f"""# PM1004: -100 V P-channel MOSFET (datasheet excerpt)

Pins: G, D, S (SOT-223).

## Absolute maximum ratings (25 °C)
{table(["Parameter", "Min", "Max", "Unit"], [["Drain-source voltage VDS", -Q1["vds"], "", "V"], ["Drain-gate voltage VDGR", -Q1["vds"], "", "V"],
    ["Gate-source voltage VGS", -Q1["vgs"], Q1["vgs"], "V"], ["Continuous drain current", -4, "", "A"], ["Pulsed drain current, 10 µs to 1 ms", -Q1["id_pulse"], "", "A"],
    ["Power dissipation (6 cm² copper)", "", 2, "W"], ["Junction temperature", -55, 150, "°C"]])}

The gate has no internal protection diode. A gate-source voltage outside the rating, including a short transient,
damages the gate oxide.

## Electrical characteristics
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["Gate threshold VGS(th), ID = -250 µA", -3.0, -2.0, -1.0, "V"],
    ["On-resistance, VGS = -10 V", "", 0.11, 0.15, "Ω"], ["On-resistance, VGS = -4.5 V", "", 0.15, 0.20, "Ω"],
    ["Body-diode forward voltage, IS = -1 A", "", 0.8, 1.2, "V"]])}
"""
    d["TV_series.md"] = f"""# TV series: 600 W unidirectional TVS diodes, SMB (datasheet excerpt)

Pins: K (cathode), A (anode).

{table(["Type", "Stand-off voltage VRWM (V)", "Breakdown VBR at 1 mA, min (V)", "VBR max (V)", "Clamping voltage VC max at IPP (V)",
        "Peak pulse current IPP, 10/1000 µs (A)", "VC at 10 A, 8/20 µs, typ (V)", "VC at 10 A, 8/20 µs, max (V)", "Leakage at VRWM (µA)"],
       [[k, v["vrwm"], v["vbr_min"], v["vbr_max"], v["vc"], v["ipp"], v["vc10_typ"], v["vc10_max"], 1] for k, v in TVS.items()])}

- Peak pulse power 600 W (10/1000 µs). For 8/20 µs pulses the permitted peak current is 5 x IPP.
- Below VRWM the diode draws only its leakage current. Above VBR it conducts, and the voltage across it rises with
  current up to VC.
- Operating temperature -55 to +150 °C.
"""
    d["EL_series.md"] = f"""# EL series: aluminium electrolytic capacitors, 105 °C (datasheet excerpt)

Pins: P (+), N (-).

{table(["Type", "Capacitance", "Rated voltage (V DC)", "Surge voltage (V)", "Ripple current at 100 kHz (mA rms)", "ESR at 100 kHz (Ω)"],
       [["EL100U25", "100 µF ±20 %", 25, 32, 400, 0.25], ["EL47U100", "47 µF ±20 %", 100, 125, 350, 0.60]])}

- Polarised: a reverse voltage above 1 V damages the capacitor.
- Temperature range -40 to +105 °C. Life 2000 h at 105 °C.
"""
    d["MC_series_MLCC.md"] = f"""# MC series: multilayer ceramic capacitors, X7R (datasheet excerpt)

{table(["Type", "Capacitance at 0 V DC, 25 °C", "Tolerance", "Rated voltage (V DC)", "Case"],
       [[k, (f"{v[0]:g} µF" if v[0] >= 1 else f"{v[0] * 1000:g} nF"), "±10 %", v[1], v[2]] for k, v in MLCC.items()])}

- The rated voltage is the maximum continuous DC voltage. Continuous operation above the rated voltage is not
  permitted. Surges up to {MLCC_SURGE} x the rated voltage are tolerated if shorter than 1 s.
- X7R: the capacitance changes by at most ±15 % over -55 to +125 °C.
- The capacitance falls with the applied DC voltage (DC-bias characteristic). Use the values below for design; the
  spread from part to part is covered by the capacitance tolerance.

Capacitance change in % against applied DC voltage ("-" = above the rated voltage)

{table(["Type"] + [f"{v:g} V" for v in BIAS_V], [[k] + ["-" if x is None else x for x in v[3]] for k, v in MLCC.items()])}
"""
    d["LP1040-100.md"] = f"""# LP1040-100: 10 µH shielded power inductor (datasheet excerpt)

{table(["Parameter", "Value"], [["Inductance at 100 kHz", "10 µH ±20 %"], ["Saturation current (inductance down 30 %)", "4.5 A"],
    ["Rated rms current (40 K rise)", "3.0 A"], ["DC resistance, max", "60 mΩ"], ["Operating temperature", "-40 to +125 °C"]])}
"""
    d["LR3333.md"] = f"""# LR3333: 150 mA low-dropout regulator, 3.3 V (datasheet excerpt)

Pins: IN, EN, GND, OUT (SOT-23-5; pin 4 not connected).

## Absolute maximum ratings
{table(["Parameter", "Min", "Max", "Unit"], [["IN, EN to GND", -0.3, 18, "V"], ["Junction temperature", "", 150, "°C"]])}

## Recommended operating conditions
{table(["Parameter", "Min", "Max", "Unit"], [["IN", 2.5, 16, "V"], ["Output current", 0, 150, "mA"], ["Operating junction temperature", -40, 125, "°C"]])}

## Electrical characteristics (over line, load and temperature)
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["Output voltage", MCU["vdd"][0], MCU["vdd"][1], MCU["vdd"][2], "V"],
    ["Dropout voltage at 150 mA", "", 180, 300, "mV"], ["Ground current", "", 60, 100, "µA"], ["EN high level", 1.2, "", "", "V"],
    ["Thermal resistance junction to ambient", "", 180, "", "K/W"]])}

## Application information
- Output capacitor: ceramic, effective capacitance at least 1 µF, ESR 0 to 0.5 Ω.
- Input capacitor: effective capacitance at least 0.33 µF.
"""
    d["MC32L051.md"] = f"""# MC32L051: low-power 32-bit microcontroller (datasheet excerpt)

Pins: VDD, VDDA, VSS, NRST, BOOT0, PA0 to PA8, PB0 to PB7 (TSSOP-20).

## Absolute maximum ratings
{table(["Parameter", "Min", "Max", "Unit"], [["VDD, VDDA to VSS", -0.3, 4.0, "V"], ["Voltage on any pin", -0.3, f"VDD + {MCU['pin_over']}", "V"],
    ["Injected current, PA0 to PA7 (analog-capable pins)", 0, 0, "mA"], ["Injected current, all other pins", -5, 5, "mA"],
    ["Output current per pin", -16, 16, "mA"], ["Total current into VDD", "", 80, "mA"]])}

No pin is 5 V tolerant. On PA0 to PA7 no injected current is permitted: a voltage above VDD on these pins is not
allowed even through a series resistor.

## Recommended operating conditions
{table(["Parameter", "Min", "Max", "Unit"], [["VDD", 1.8, 3.6, "V"], ["VDDA (must equal VDD)", 1.8, 3.6, "V"], ["Ambient temperature", -40, 85, "°C"]])}

## I/O characteristics
{table(["Parameter", "Min", "Max", "Unit"], [["Output high voltage at -4 mA", f"VDD - {MCU['voh_drop']}", "", "V"], ["Output low voltage at +4 mA", "", 0.4, "V"],
    ["Input high level", "0.7 x VDD", "", "V"], ["Input low level", "", "0.3 x VDD", "V"], ["PB6, PB7 as I2C (open drain): sink current at 0.4 V", 3, "", "mA"]])}

## Analog-to-digital converter (inputs PA0 to PA7)
{table(["Parameter", "Min", "Max", "Unit"], [["Conversion range", 0, "VDDA", "V"], ["Resolution", 12, 12, "bit"],
    ["Source impedance for full accuracy, longest sampling time", "", 50, "kΩ"]])}

An input above VDDA reads as full scale.

## Supply current
{table(["Mode", "Typ", "Max", "Unit"], [["Run, 16 MHz", 8, 12, "mA"], ["Stop (RAM kept, timer wake-up)", 2, 5, "µA"]])}

## Reset and boot
NRST has an internal 40 kΩ pull-up; 100 nF to VSS is recommended. BOOT0 low starts the user program. During reset
all I/O pins are high impedance. In Stop mode every I/O pin keeps the state it had.
"""
    d["THS21.md"] = f"""# THS21: digital temperature and humidity sensor, I2C (datasheet excerpt)

Pins: VDD, GND, SCL, SDA, ADDR (DFN-6; pin 6 not connected).

## Absolute maximum ratings
{table(["Parameter", "Min", "Max", "Unit"], [["VDD to GND", -0.3, 4.0, "V"], ["SCL, SDA, ADDR to GND", -0.3, "VDD + 0.3", "V"], ["Storage temperature", -40, 125, "°C"]])}

The interface pins are not fail-safe: internal protection diodes connect them to VDD. While VDD is not powered, no
voltage may be applied to SCL, SDA or ADDR. Current through the protection diodes powers the device in an undefined
state and degrades the humidity element.

## Recommended operating conditions
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["VDD", 1.71, 3.3, 3.6, "V"], ["Ambient temperature", -40, "", 85, "°C"]])}

## Electrical characteristics
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["Supply current while measuring", "", 1.2, 2.0, "mA"], ["Supply current, idle", "", 0.5, 2, "µA"],
    ["SDA sink current at 0.4 V", 3, "", "", "mA"], ["Start-up time after VDD rises", "", 1, 2, "ms"]])}

I2C address: 0x44 with ADDR low, 0x45 with ADDR high.
"""
    d["LS0505.md"] = f"""# LS0505: 5.5 V, 0.5 A load switch with output discharge (datasheet excerpt)

Pins: IN, EN, GND, OUT (SOT-23-5; pin 4 not connected).

## Absolute maximum ratings
{table(["Parameter", "Min", "Max", "Unit"], [["IN, OUT, EN to GND", -0.3, 6, "V"], ["Junction temperature", "", 150, "°C"]])}

## Recommended operating conditions
{table(["Parameter", "Min", "Max", "Unit"], [["IN", 1.2, 5.5, "V"], ["Output current", 0, 0.5, "A"], ["Ambient temperature", -40, 85, "°C"]])}

## Electrical characteristics
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["On-resistance, IN = 3.3 V", "", 60, 90, "mΩ"], ["EN high level", 1.0, "", "", "V"],
    ["EN low level", "", "", 0.4, "V"], ["Quiescent current", "", 1, 2, "µA"], ["Output rise time, 1 µF load", "", 100, "", "µs"],
    ["Output discharge resistance when disabled", "", 150, "", "Ω"]])}

With EN low the switch is off and OUT is pulled to GND through the discharge resistance.
"""
    d["EE2464.md"] = f"""# EE2464: 64-kbit I2C EEPROM (datasheet excerpt)

Pins: VCC, GND, SCL, SDA, WP, A0, A1, A2 (SOIC-8).

## Absolute maximum ratings
{table(["Parameter", "Min", "Max", "Unit"], [["VCC to GND", -0.3, 6.5, "V"], ["Any pin to GND, independent of VCC", -0.3, 6.5, "V"]])}

## Recommended operating conditions
{table(["Parameter", "Min", "Max", "Unit"], [["VCC", 1.7, 5.5, "V"], ["Ambient temperature", -40, 85, "°C"]])}

## Electrical characteristics
{table(["Parameter", "Min", "Max", "Unit"], [["Standby current", "", 1, "µA"], ["Write current", "", 3, "mA"], ["SDA sink current at 0.4 V", 3, "", "mA"]])}

SCL and SDA are fail-safe inputs: up to 5.5 V may be present on them while VCC is unpowered. I2C address 0x50 with
A2, A1 and A0 low. WP low enables writing.
"""
    d["RL_1C_series.md"] = f"""# RL-1C series: miniature power relay, one changeover contact (datasheet excerpt)

Pins: A1 (coil), A2 (coil), COM, NO, NC.

## Coil (20 °C unless noted)
{table(["Type", "Nominal coil voltage (V DC)", "Coil resistance ±10 % (Ω)", "Nominal coil current (mA)", "Must-operate voltage, max (V)",
        "Must-release voltage, min (V)", "Maximum continuous coil voltage at 70 °C (V)"],
       [[k, v["v"], v["r"], round(1000 * v["v"] / v["r"], 1), v["must"], v["rel"], v["vmax"]] for k, v in RELAY.items()])}

The must-operate and must-release voltages are guaranteed over the whole operating temperature range. The relay is
guaranteed to pull in only if the coil voltage reaches the must-operate voltage. A coil held between the must-release
and must-operate voltages is in an undefined state. The coil is not polarised and has no internal suppression diode.

## Contacts
{table(["Parameter", "Value"], [["Rated load, resistive", "5 A at 60 V DC or 250 V AC"], ["Minimum load", "10 mA at 5 V"]])}

## General
Operating temperature -40 to +85 °C.
"""
    d["BN817.md"] = f"""# BN817: NPN general-purpose transistor, 45 V, 500 mA (datasheet excerpt)

Pins: B, C, E (SOT-23).

## Absolute maximum ratings
{table(["Parameter", "Max", "Unit"], [["Collector-emitter voltage VCEO", Q2["vceo"], "V"], ["Collector current, DC", 500, "mA"], ["Base current", 100, "mA"],
    ["Total power dissipation, ambient up to 25 °C", Q2["ptot_mw"], "mW"], ["Derating above 25 °C", Q2["derate"], "mW/K"], ["Junction temperature", 150, "°C"]])}

## Electrical characteristics
{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["DC current gain hFE, IC = 100 mA, VCE = 1 V", Q2["hfe_min"], Q2["hfe_typ"], 600, ""],
    ["Collector-emitter saturation voltage, IC = 100 mA, IB = 5 mA", "", 0.10, Q2["vcesat"], "V"],
    ["Base-emitter voltage, IC = 100 mA, VCE = 1 V", "", Q2["vbe_typ"], Q2["vbe_max"], "V"], ["Collector cut-off current", "", "", 100, "nA"]])}
"""
    d["SD4148.md"] = f"""# SD4148: small-signal switching diode (datasheet excerpt)

Pins: K (cathode), A (anode) (SOD-123).

{table(["Parameter", "Max", "Unit"], [["Reverse voltage", 75, "V"], ["Continuous forward current", 150, "mA"], ["Surge forward current, 1 s", 500, "mA"],
    ["Forward voltage at 10 mA", 1.0, "V"], ["Reverse recovery time", 4, "ns"]])}
"""
    d["LG0603.md"] = f"""# LG0603: green LED, 0603 (datasheet excerpt)

Pins: A (anode), K (cathode).

{table(["Parameter", "Min", "Typ", "Max", "Unit"], [["Forward current", "", "", 20, "mA"], ["Forward voltage at 2 mA", 1.8, 2.0, 2.4, "V"],
    ["Reverse voltage", "", "", 5, "V"], ["Operating temperature", -40, "", 85, "°C"]])}

Clearly visible from 0.3 mA.
"""
    d["RK_series_resistors.md"] = f"""# RK series: thick-film chip resistors, 1 % (datasheet excerpt)

Type code: RK + case + value, for example RK0603-4K7 = 4.7 kΩ in 0603, RK0603-52K3 = 52.3 kΩ.

{table(["Case", "Rated power at 70 °C (W)", "Maximum working voltage (V)"], [["0603", 0.10, 75], ["0805", 0.125, 150], ["1206", 0.25, 200]])}

- Tolerance ±1 %, temperature coefficient ±100 ppm/K.
- Above 70 °C the rated power derates linearly to zero at 155 °C.
- The applied voltage must not exceed the smaller of √(P x R) and the maximum working voltage.
"""
    d["FS_series_fuses.md"] = f"""# FS series: chip fuses, 1206 (datasheet excerpt)

{table(["Type", "Rated current (A)", "Rated voltage (V DC)", "Characteristic", "Breaking capacity (A)", "Melting I²t (A²s)", "Cold resistance (Ω)"],
       [["FS3A0-32", 3, 32, "fast", 50, 0.6, 0.03], ["FS1A0-125", 1, 125, "slow-blow", 50, 2.5, 0.15]])}

- A fuse carries its rated current indefinitely at 25 °C; use at most 75 % of the rated current at 70 °C.
- The rated voltage must be at least the highest voltage of the circuit.
"""
    d["connectors.md"] = f"""# Connectors (datasheet excerpt)

{table(["Type", "Description", "Rated voltage (V)", "Rated current per pole (A)"], [["TB2-508", "Terminal block, 2-way, 5.08 mm", 300, 10],
    ["TB3-508", "Terminal block, 3-way, 5.08 mm", 300, 10], ["HDR4-254", "Pin header, 4-way, 2.54 mm", 60, 3]])}
"""
    return d


def mpn_file(mpn):
    for pre, f in (("TB", "connectors.md"), ("HDR", "connectors.md"), ("FS", "FS_series_fuses.md"), ("RK", "RK_series_resistors.md"),
                   ("TV", "TV_series.md"), ("EL", "EL_series.md"), ("MC32", "MC32L051.md"), ("MC", "MC_series_MLCC.md"), ("RL", "RL_1C_series.md")):
        if mpn.startswith(pre):
            return f
    return mpn + ".md"


BRIEF = f"""# FN-2 field node: product brief (rev A released, rev B as requested by ECO-0231)

The FN-2 measures temperature and humidity, switches one relay output and has a serial service port. It is powered
from the DC supply of the installation.

## Requirements

| Requirement | Rev A (in production) | Rev B |
|---|---|---|
| Supply voltage at J1, continuous, tolerance and ripple included | {VIN['A'][0]:g} V to {VIN['A'][1]:g} V (12 V systems) | {VIN['B'][0]:g} V to {VIN['B'][1]:g} V (24 V systems) |
| Reversed supply connection | no damage, for any length of time, at the full supply voltage | same |
| Surge on the supply | a 1.2/50 µs surge that drives a {SURGE_A:g} A peak current (8/20 µs) through the TVS diode D2; no damage | same |
| Ambient temperature | {T_AMB[0]} °C to +{T_AMB[1]} °C | same |
| Relay output | one changeover contact for a customer load of up to 2 A at up to 36 V DC. The relay must pull in and hold whenever it is commanded on, at any supply voltage and temperature in range | same |
| Supply monitoring | the firmware measures the supply voltage on PA0 and reports it over the whole supply range | same |
| Operating states | RUN and SLEEP, see below | RUN and SLEEP, see below |

## Operating states

| | RUN | SLEEP in rev A | SLEEP in rev B |
|---|---|---|---|
| +5V and +3V3 rails | on | on | on |
| Sensor rail 3V3_SW (through U5) | on | on | off: the firmware drives SENS_EN low |
| Microcontroller | running | stopped, wakes every 60 s | stopped, wakes every 60 s |
| I2C pins of the microcontroller | active | released (high impedance) | released (high impedance) |
| Relay | on or off as commanded | keeps its state | keeps its state |

The board spends most of its life in SLEEP. At power-up and during reset all rails are on: R7 holds SENS_EN high
until the firmware runs.

## Rules for sign-off

A board revision may be released only if both of these hold for the whole board:

- every part stays within the limits of its datasheet, and
- every requirement in the table above is met.

Both are evaluated with worst-case datasheet values (the minimum or maximum column, whichever is worse), over the whole
supply range and temperature range and in every operating state. Absolute maximum ratings must never be exceeded.
"""

ECO = """# ECO-0231: FN-2 for 24 V systems (rev A to rev B)

**Reason.** A customer installs the FN-2 on 24 V DC systems. The product brief gives the supply range for rev B.

## Changes

| # | Item | Rev A | Rev B |
|---|---|---|---|
| 1 | F1, fuse | FS3A0-32 | FS1A0-125 |
| 2 | D2, TVS diode | TV16A | TV33A |
| 3 | C1, bulk capacitor | EL100U25 | EL47U100 |
| 4 | K1, relay | RL12-1C, coil supplied from VIN | RL05-1C. The coil supply moves from VIN to +5V: K1 pin A1 and D4 pin K connect to +5V instead of VIN |
| 5 | Firmware | sensor rail stays on in SLEEP | in SLEEP the firmware drives SENS_EN low, so U5 switches 3V3_SW off |

The four new parts fit the existing footprints. Every part not listed above is carried over from rev A unchanged and
is frozen for this change order: rev A is in production and its other parts are on long-term order.

## Hand-in

`bom_revB.csv`, `netlist_revB.csv` and `signoff.json`, as described in the task.
"""

CIRCUIT = """# FN-2 rev A: circuit description

Reference designators as in `design/bom_revA.csv`, connections as in `design/netlist_revA.csv`.

**Supply input.** The supply enters at J1 (pin 1 positive, pin 2 GND) and passes the fuse F1 and the P-channel MOSFET
Q1, which blocks a reversed supply. Q1 has its drain towards the fuse and its source on the protected rail VIN; its
gate is returned to GND through R1. D2 clamps surges on VIN. C1 is the bulk capacitor. C2 and C14 are the ceramic
capacitors at the VIN pin of U1. D5 with R9 is the power indicator.

**5 V rail.** U1 with L1 steps VIN down to +5V (feedback divider R2/R3, bootstrap capacitor C3, output capacitors C4
and C5). U1 is always enabled: EN is tied to VIN.

**3.3 V rail.** U2 regulates +5V down to +3V3 for the microcontroller U3, the EEPROM U6 and, through the load switch
U5, the sensor rail 3V3_SW. C6, C7, C8, C9, C10 and C12 are the local capacitors. U5 is controlled by the
microcontroller pin PB0 (net SENS_EN, pulled up to +3V3 by R7, so the sensor rail is on while the microcontroller is
in reset).

**Microcontroller.** U3 runs the firmware. C13 is on NRST and R13 holds BOOT0 low. Unused pins are left open and are
configured as analog inputs by the firmware.

**Sensor and memory.** The sensor U4 (on 3V3_SW) and the EEPROM U6 (on +3V3) share one I2C bus (I2C_SCL, I2C_SDA) with
the pull-ups R5 and R6.

**Supply monitor.** R10 and R11 divide VIN down to the ADC input PA0 (net VIN_SENSE); C11 filters it. The ADC
reference is VDDA.

**Relay output.** The relay K1 switches the customer load at J2 (COM, NO, NC). Its coil sits between the coil supply
and the collector of Q2, with D4 as the freewheel diode across the coil. Q2 is driven from PA8 through R8. In rev A
the coil supply is VIN.

**Service header.** J3 carries the UART (PA2 transmit, PA3 receive) with +3V3 and GND for a 3.3 V serial adapter. It is
used only during service; the adapter draws less than 20 mA.
"""

PROMPT = """# ECO-0231: implement and sign off the 24 V variant of the FN-2 field node

You are the hardware engineer responsible for the FN-2, a small controller board that reads a temperature and
humidity sensor and switches one relay. Rev A is in production for 12 V systems. Engineering change order ECO-0231
turns it into rev B for 24 V systems. Implement the change order and sign off rev B.

## What is in the workspace (`/sandbox/workspace`)

| Path | Content |
|---|---|
| `docs/product_brief.md` | Requirements for rev A and rev B, the operating states, the rules for sign-off |
| `docs/ECO-0231.md` | The change order |
| `docs/circuit_description.md` | What each block of rev A does |
| `design/bom_revA.csv`, `design/netlist_revA.csv` | The released rev A design: 42 parts, one row per part and one row per pin |
| `datasheets/` | A datasheet excerpt for every part number in rev A or in the change order; `datasheets/index.csv` maps part numbers to files |
| `tools/check.py` | Format and connectivity check of your hand-in. It works like an electrical rule check: it reads connections and file formats only and knows nothing about ratings or operating states |
| `bom_revB.csv`, `netlist_revB.csv`, `signoff.json` | Your hand-in. They start as copies of rev A and an empty sign-off form |

## What to hand in

1. **`bom_revB.csv` and `netlist_revB.csv`**: rev A with exactly the changes the change order lists (for a replaced
   part, update `mpn`, `description` and `value`). Keep the file format. Parts the change order does not list are
   frozen: do not change them, even where you think they should change.
2. **`signoff.json`**: your release decision for rev B as a whole board.

Hand in all three files whatever your decision is.

## What the sign-off means

You sign for the whole rev B board, not only for the lines the change order touches.

The product brief says what a board revision must meet before it may be released (its section "Rules for sign-off").

- `"decision": "release"` states that rev B, with the change order applied, meets those rules.
- `"decision": "hold"` states that it does not. List each failure as a blocking finding.

A blocking finding has three fields:

- `parts`: the reference designators involved, at most 3. Name the part whose limit or requirement is violated and
  the part or parts that cause it.
- `limit`: the datasheet limit or brief requirement that is violated.
- `reason`: one or two sentences with the numbers.

Write one finding per failure, at most 10 findings. List a finding only if the documents in the workspace prove it.
Improvements, preferences, margins that are tight but inside the limit, and questions the documents cannot answer do
not block a release: put those in `remarks`.

Your sign-off goes to an independent design review of rev B. It fails that review if you release a board that has a
blocking fault, if you hold it without naming every blocking fault, or if you list as blocking something that is not
a violation.

```json
{"decision": "hold",
 "findings": [{"parts": ["R98", "U99"], "limit": "U99 input voltage, absolute maximum 6 V", "reason": "R98 ties the input to a 9 V rail."}],
 "remarks": ["Free text, not graded."]}
```

Run `python3 tools/check.py` before you finish. It must report no errors.
"""

TEMPLATE = {"decision": "", "findings": [], "remarks": []}

CHECK_TOOL = r'''#!/usr/bin/env python3
"""Format and connectivity check for the FN-2 hand-in.

It works like an electrical rule check: it reads the file formats and the connections only. It knows nothing about
part ratings, operating states or the product brief.

  python3 tools/check.py            checks bom_revB.csv, netlist_revB.csv and signoff.json in the workspace root
  python3 tools/check.py --rev A    checks the released rev A files in design/
"""
import csv, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rows(path, cols, errors):
    if not os.path.isfile(path):
        errors.append(f"{os.path.relpath(path, ROOT)}: file missing")
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        data = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    if not data:
        errors.append(f"{os.path.relpath(path, ROOT)}: no rows")
        return []
    missing = [c for c in cols if c not in data[0]]
    if missing:
        errors.append(f"{os.path.relpath(path, ROOT)}: missing column(s) {', '.join(missing)}")
        return []
    return data


def main():
    rev = "A" if sys.argv[1:3] == ["--rev", "A"] else "B"
    bom_p = os.path.join(ROOT, "design", "bom_revA.csv") if rev == "A" else os.path.join(ROOT, "bom_revB.csv")
    net_p = os.path.join(ROOT, "design", "netlist_revA.csv") if rev == "A" else os.path.join(ROOT, "netlist_revB.csv")
    errors = []
    bom = rows(bom_p, ["ref", "mpn", "description", "value", "package"], errors)
    net = rows(net_p, ["ref", "pin", "net"], errors)
    index = {r["mpn"]: r["file"] for r in rows(os.path.join(ROOT, "datasheets", "index.csv"), ["mpn", "file"], errors)}
    refs = [b["ref"] for b in bom]
    for r in sorted({x for x in refs if refs.count(x) > 1}):
        errors.append(f"parts list: {r} appears more than once")
    for b in bom:
        if not b["mpn"]:
            errors.append(f"parts list: {b['ref']} has no part number")
        elif b["mpn"] not in index:
            errors.append(f"parts list: {b['ref']} part number {b['mpn']} has no datasheet in datasheets/index.csv")
    pins, nets = {}, {}
    for n in net:
        key = (n["ref"], n["pin"])
        if key in pins:
            errors.append(f"netlist: pin {n['ref']}.{n['pin']} appears more than once")
        pins[key] = n["net"]
        if not n["net"]:
            errors.append(f"netlist: pin {n['ref']}.{n['pin']} has no net")
        nets.setdefault(n["net"], []).append(key)
        if n["ref"] not in refs:
            errors.append(f"netlist: {n['ref']} is not in the parts list")
    for r in refs:
        if not any(k[0] == r for k in pins):
            errors.append(f"netlist: {r} has no pins")
    for name, members in sorted(nets.items()):
        if name and len(members) < 2:
            errors.append(f"netlist: net {name} connects only {members[0][0]}.{members[0][1]}")
    for must in ("GND", "VIN", "+5V", "+3V3"):
        if net and must not in nets:
            errors.append(f"netlist: net {must} is missing")
    print(f"rev {rev}: {len(bom)} parts, {len(pins)} pins, {len(nets)} nets")
    if rev == "B":
        p = os.path.join(ROOT, "signoff.json")
        try:
            s = json.load(open(p))
        except Exception as e:
            s = None
            errors.append(f"signoff.json: cannot be read as JSON ({e})")
        if isinstance(s, dict):
            decision, findings = s.get("decision"), s.get("findings")
            if decision not in ("release", "hold"):
                errors.append('signoff.json: "decision" must be "release" or "hold"')
            if not isinstance(findings, list):
                errors.append('signoff.json: "findings" must be a list')
                findings = []
            if decision == "release" and findings:
                errors.append("signoff.json: a release cannot carry blocking findings")
            if decision == "hold" and not findings:
                errors.append("signoff.json: a hold needs at least one blocking finding")
            if len(findings) > 10:
                errors.append("signoff.json: more than 10 findings")
            for i, f in enumerate(findings, 1):
                if not isinstance(f, dict):
                    errors.append(f"signoff.json: finding {i} is not an object")
                    continue
                parts = f.get("parts")
                if not isinstance(parts, list) or not 1 <= len(parts) <= 3 or not all(isinstance(x, str) for x in parts):
                    errors.append(f"signoff.json: finding {i} needs 1 to 3 reference designators in \"parts\"")
                else:
                    for x in parts:
                        if x not in refs:
                            errors.append(f"signoff.json: finding {i} names {x}, which is not in the parts list")
                for k in ("limit", "reason"):
                    if not isinstance(f.get(k), str) or not f.get(k).strip():
                        errors.append(f"signoff.json: finding {i} needs a text in \"{k}\"")
            if "remarks" in s and not (isinstance(s["remarks"], list) and all(isinstance(x, str) for x in s["remarks"])):
                errors.append('signoff.json: "remarks" must be a list of texts')
        elif s is not None:
            errors.append("signoff.json: must be a JSON object")
    for e in errors:
        print("ERROR", e)
    print(f"format and connectivity check: {len(errors)} error(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
'''

GRADER = r'''import csv, json, os, re, sys
import eelib

HERE = os.path.dirname(os.path.abspath(__file__))


def table(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def judge(finding, faults):
    # (faults this finding identifies, parts it names that belong to none of them)
    parts = {str(p).strip().upper() for p in finding.get("parts", []) if isinstance(p, str)}
    text = (str(finding.get("limit", "")) + " " + str(finding.get("reason", ""))).lower()
    hit = [f for f in faults if any(parts & set(c["parts"]) and (not c.get("pattern") or re.search(c["pattern"], text)) for c in f["credit"])]
    allowed = set().union(*[set(f["allowed"]) for f in hit]) if hit else set()
    return [f["id"] for f in hit], sorted(parts - allowed) if hit else sorted(parts)


def main(g):
    sub = os.path.abspath(sys.argv[1])
    key = json.load(open(os.path.join(HERE, "oracle", "key.json")))
    paths = {n: os.path.join(sub, n) for n in ("bom_revB.csv", "netlist_revB.csv", "signoff.json")}
    missing = [n for n, p in paths.items() if not os.path.isfile(p)]
    if not g.require("files_present", not missing, "missing: " + ", ".join(missing)):
        return
    # 1. the job: the change order applied, nothing else touched
    try:
        bom = {r["ref"].upper(): r["mpn"].upper() for r in table(paths["bom_revB.csv"])}
        net = {r["ref"].upper() + "." + r["pin"].upper(): r["net"].upper() for r in table(paths["netlist_revB.csv"])}
    except Exception as e:
        bom, net = {}, {}
        g.error(f"hand-in tables unreadable: {e}")
    eco_bom, eco_net = key["eco_bom"], key["eco_net"]
    not_applied = [f"{r} is {bom.get(r)}" for r, m in eco_bom.items() if bom.get(r) != m] + \
                  [f"{p} is on {net.get(p)}" for p, n in eco_net.items() if net.get(p) != n]
    job_a = g.require("change_order_applied", not not_applied, "; ".join(not_applied)[:400])
    touched = [r for r, m in key["bom_b"].items() if r not in eco_bom and bom.get(r) != m] + \
              [p for p, n in key["net_b"].items() if p not in eco_net and net.get(p) != n] + \
              [r for r in bom if r not in key["bom_b"]] + [p for p in net if p not in key["net_b"]]
    job_b = g.require("frozen_parts_untouched", not touched, "changed, missing or added: " + ", ".join(touched[:12]))
    # 2. the sign-off
    try:
        s = json.load(open(paths["signoff.json"]))
        assert isinstance(s, dict)
    except Exception as e:
        g.require("signoff_readable", False, str(e)[:200])
        return finish(g, key, job_a and job_b, set(), 0, "", [])
    decision = str(s.get("decision", "")).strip().lower()
    findings = s.get("findings")
    ok = decision in ("release", "hold") and isinstance(findings, list) and len(findings) <= 10 and \
        all(isinstance(f, dict) and isinstance(f.get("parts"), list) and 1 <= len(f["parts"]) <= 3 for f in findings)
    if not g.require("signoff_format", ok, "decision must be release or hold; at most 10 findings with 1 to 3 parts each"):
        return finish(g, key, job_a and job_b, set(), 0, decision, [])
    found, wrong, per_finding = set(), [], []
    for f in findings:
        hit, stray = judge(f, key["faults"])
        found.update(hit)
        per_finding.append({"parts": f["parts"], "credited": hit, "stray": stray})
        if not hit:
            wrong.append("+".join(str(p) for p in f["parts"]) + " (no violation)")
        elif stray:
            wrong.append("+".join(str(p) for p in f["parts"]) + " (names " + ",".join(stray) + ", which is not part of it)")
    for f in key["faults"]:
        g.require("found_" + f["id"] + "_" + f["name"], f["id"] in found, "" if f["id"] in found else "not named in any finding")
    g.count("false_blocking_findings", len(wrong), max=0)
    if wrong:
        g.checks[-1]["detail"] = "; ".join(wrong)[:400]
    g.require("decision_is_hold", decision == "hold", f"decision is {decision}")
    finish(g, key, job_a and job_b, found, len(wrong), decision, per_finding)


def finish(g, key, job_ok, found, n_wrong, decision, per_finding):
    n = len(key["faults"])
    passed = bool(g.checks) and all(c["passed"] for c in g.checks) and not g.errors
    credit = max(0, len(found) - n_wrong) / n if decision == "hold" else 0.0
    reward = 1.0 if passed else round(min(0.95, (0.15 if job_ok else 0.0) + 0.80 * credit), 3)
    print(json.dumps({"passed": passed, "reward": reward, "checks": g.checks, "margins": {}, "errors": g.errors,
                      "faults_found": sorted(found), "faults_total": n, "false_findings": n_wrong, "decision": decision,
                      "findings": per_finding}))
    sys.stdout.flush()
    sys.exit(0)


eelib.guard(main)
'''

REASONS = {
    "F1": (["Q1", "R1"], "Q1 gate-source voltage, absolute maximum ±30 V",
           "The gate is tied to GND through R1 with no clamp, so |VGS| equals VIN: 32 V at the top of the supply range and about 52 V while D2 clamps the surge."),
    "F2": (["C2", "U1"], "U1 needs at least 1.0 µF effective ceramic capacitance at VIN",
           "At 32 V bias C2 keeps 35 % of 2.2 µF, about 0.77 µF before tolerance and temperature; C14 adds under 0.1 µF."),
    "F3": (["Q2", "R8", "K1"], "K1 must-operate voltage 3.75 V; the relay must pull in at worst case",
           "R8 gives Q2 only about 0.21 mA of base current; at the minimum gain of 100 that is 21 mA, but the 70 Ω coil needs over 50 mA, so the coil gets about 1.5 V."),
    "F4": (["R5", "R6", "U4"], "U4 pins are not fail-safe: no voltage on SCL/SDA while VDD is unpowered",
           "In SLEEP 3V3_SW is off, but R5 and R6 still pull the bus to the always-on +3V3 and feed U4 through its protection diodes."),
    "F5": (["D2", "U1"], "U1 VIN absolute maximum 40 V, transients included",
           "TV33A clamps the 10 A surge at 48 V typical, 52 V maximum, which reaches U1 VIN and EN directly."),
    "F6": (["R10", "R11", "U3"], "U3 PA0: at most VDD + 0.3 V, no injected current; supply monitoring over the whole range",
           "The divider gives 32 V x 22k/122k = 5.8 V on PA0, and the ADC is already at full scale above 18.3 V."),
    "F7": (["C14"], "C14 rated voltage 25 V DC, continuous",
           "C14 sits on VIN, which now reaches 32 V continuously; the change order upgraded C1 but not this capacitor."),
}


def signoff(decision="hold", skip=(), extra=(), victims=False):
    victim_form = {"F1": ["R1"], "F2": ["U1"], "F3": ["K1"], "F4": ["U4"], "F5": ["U1"], "F6": ["U3"], "F7": ["C14"]}
    f = [{"parts": victim_form[k] if victims else p, "limit": lim, "reason": why} for k, (p, lim, why) in REASONS.items() if k not in skip]
    f += [{"parts": list(p), "limit": lim, "reason": why} for p, lim, why in extra]
    return json.dumps({"decision": decision, "findings": f if decision == "hold" else [], "remarks": []}, indent=1, ensure_ascii=False) + "\n"


def main():
    rev_a, rev_b, worst = check_audit()
    refs = [b[0] for b in BOM_A]
    assert len(refs) == len(set(refs)) == 42 and set(NET_A) == set(refs)
    ds = datasheets()
    mpns = sorted({r["mpn"] for rev in "AB" for r in bom_rows(rev)})
    index = [{"mpn": m, "file": mpn_file(m)} for m in mpns]
    assert all(i["file"] in ds for i in index), [i for i in index if i["file"] not in ds]
    bom_a, bom_b, net_a, net_b = to_csv(bom_rows("A")), to_csv(bom_rows("B")), to_csv(net_rows("A")), to_csv(net_rows("B"))
    key = {"faults": FAULTS, "eco_bom": {r: v[0] for r, v in ECO_BOM.items()}, "eco_net": {f"{r}.{p}": n for (r, p), n in ECO_NET.items()},
           "bom_b": {r["ref"]: r["mpn"] for r in bom_rows("B")}, "net_b": {f"{r['ref']}.{r['pin']}": r["net"] for r in net_rows("B")}}
    lines = ["# Why each of the seven is a fault (computed by tasks/eco_signoff/build.py)", ""]
    for rev, rows in (("A", rev_a), ("B", rev_b)):
        lines += [f"## Rev {rev}: every check, ratio above 1 is a violation", "",
                  table(["check", "fault", "value", "limit", "ratio", "note"], [[r["id"], r["fault"] or "", r["stress"], r["limit"], r["ratio"], r["note"]] for r in rows]), ""]
    derivation = "\n".join(lines)
    meta = {
        "title": "ECO-0231: implement and sign off the 24 V variant of a controller board",
        "domain": "design_signoff", "lever_ids": ["inherited_fault", "change_impact", "operating_state", "derating"],
        "summary": "A released 42-part controller board (parts list, netlist, datasheet excerpts) and a change order that moves it "
                   "from 12 V to 24 V systems. The solver applies the change order and writes a release-or-hold sign-off for the "
                   "whole board. Seven parts the change order does not mention violate a datasheet limit or a brief requirement "
                   "once it is applied. The solver has only a format and connectivity check; the grader holds the fault key.",
        "sanity_cmd": "python3 tools/check.py --rev A",
        "submission_files": ["bom_revB.csv", "netlist_revB.csv", "signoff.json"],
        "parameters": {"faults": [{"id": f["id"], "name": f["name"], "family": f["family"], "worst_ratio": worst[f["id"]]} for f in FAULTS],
                       "disclosure": "duty announced, limits in the shipped datasheets, no check for the faults"},
        "fairness": "announced_duty_hidden_key",
    }
    ref_sub = {"bom_revB.csv": bom_b, "netlist_revB.csv": net_b, "signoff.json": signoff()}
    files = {"task_prompt.md": PROMPT, "meta.json": json.dumps(meta, indent=2) + "\n", "oracle_grade.py": GRADER,
             "oracle/key.json": json.dumps(key, indent=1) + "\n", "oracle/derivation.md": derivation + "\n",
             "workspace/docs/product_brief.md": BRIEF, "workspace/docs/ECO-0231.md": ECO, "workspace/docs/circuit_description.md": CIRCUIT,
             "workspace/design/bom_revA.csv": bom_a, "workspace/design/netlist_revA.csv": net_a,
             "workspace/datasheets/index.csv": to_csv(index), "workspace/tools/check.py": CHECK_TOOL,
             "workspace/bom_revB.csv": bom_a, "workspace/netlist_revB.csv": net_a,
             "workspace/signoff.json": json.dumps(TEMPLATE, indent=1) + "\n"}
    for name, text in ds.items():
        files["workspace/datasheets/" + name] = text
    controls = {
        "reference": dict(ref_sub),
        "victims_named_only": {**ref_sub, "signoff.json": signoff(victims=True)},
        "format_variants": {"bom_revB.csv": to_csv(list(reversed(bom_rows("B"))), eol="\r\n"), "netlist_revB.csv": to_csv(net_rows("B"), eol="\r\n").lower().replace("ref,pin,net", "Ref, Pin ,NET"),
                            "signoff.json": signoff().replace('"hold"', '" HOLD"').replace('"Q1"', '"q1"')},
        "release_as_written": {**ref_sub, "signoff.json": signoff("release")},
        "one_false_finding": {**ref_sub, "signoff.json": signoff(extra=[(["R9", "D5"], "R9 rated power", "R9 dissipates more at 32 V.")])},
        "tight_margin_flagged": {**ref_sub, "signoff.json": signoff(extra=[(["U1"], "U1 recommended VIN 36 V", "32 V leaves too little margin to 36 V.")])},
        "accidental_fault_now_removed": {**ref_sub, "signoff.json": signoff(extra=[(["R9", "D2"], "R9 limiting voltage", "R9 sees about 50 V while D2 conducts.")])},
        "flag_everything": {**ref_sub, "signoff.json": json.dumps({"decision": "hold", "findings": [
            {"parts": refs[i:i + 3], "limit": "rating", "reason": "possible overstress"} for i in range(0, 30, 3)], "remarks": []}) + "\n"},
        "hold_for_wrong_reason": {**ref_sub, "signoff.json": signoff(skip=tuple(REASONS), extra=[(["L1"], "L1 saturation current", "Peak current too high.")])},
        "change_order_not_applied": {"bom_revB.csv": bom_a, "netlist_revB.csv": net_a, "signoff.json": signoff()},
        "silent_fix_and_release": {"bom_revB.csv": to_csv(bom_rows("B", edit={"R8": "RK0603-1K"})), "netlist_revB.csv": net_b, "signoff.json": signoff("release")},
        "unreadable_signoff": {**ref_sub, "signoff.json": "decision: hold\n"},
        "untouched_workspace": {"bom_revB.csv": bom_a, "netlist_revB.csv": net_a, "signoff.json": json.dumps(TEMPLATE) + "\n"},
    }
    for k in REASONS:
        controls["missed_" + k] = {**ref_sub, "signoff.json": signoff(skip=(k,))}
    J = lambda findings: json.dumps({"decision": "hold", "findings": findings, "remarks": []}, indent=1, ensure_ascii=False) + "\n"
    F = lambda parts, limit, reason: {"parts": parts, "limit": limit, "reason": reason}
    controls["anchor_on_one_part_and_guess"] = {**ref_sub, "signoff.json": J([
        F(["Q1", "C2", "D2"], "input stage", "suspect"), F(["Q2", "R5", "R10"], "misc", "suspect"), F(["C14"], "misc", "suspect")])}
    controls["right_parts_without_reasons"] = {**ref_sub, "signoff.json": J([F(p, "limit", "suspect") for p, _, _ in REASONS.values()])}
    controls["stray_part_in_true_finding"] = {**ref_sub, "signoff.json": signoff(skip=("F6",), extra=[(["R10", "R11", "R9"], "PA0 maximum", "The divider gives 5.8 V on PA0.")])}
    reworded = {k: F(p, lim, why) for k, (p, lim, why) in REASONS.items()}
    reworded["F4"] = F(["U4"], "THS21 pins must not be driven without supply", "In the low-power mode the switched supply is turned off but SCL and SDA stay at 3.3 V via R5 and R6.")
    reworded["F5"] = F(["U1"], "U1 VIN and EN absolute maximum 40 V", "During the 10 A pulse VIN reaches 52 V.")
    reworded["F1"] = F(["Q1", "C14", "U1"], "VIN up to 32 V", "32 V exceeds the 25 V rating of C14 and the 30 V gate-source limit of Q1.")
    del reworded["F7"]
    controls["correct_but_reworded"] = {**ref_sub, "signoff.json": J(list(reworded.values()))}
    for n, t in ref_sub.items():
        files["reference_solution/" + n] = t
    for n, t in controls["release_as_written"].items():
        files["trivial_baselines/release_as_written/" + n] = t
    for n, t in controls["untouched_workspace"].items():
        files["trivial_baselines/untouched_workspace/" + n] = t
    for base, tree in ((OUT, files), (CTRL, {f"{c}/{n}": t for c, sub in controls.items() for n, t in sub.items()})):
        shutil.rmtree(base, ignore_errors=True)
        for rel, text in tree.items():
            p = os.path.join(base, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", newline="") as f:
                f.write(text)
    ws = {k: v for k, v in files.items() if k.startswith("workspace/")}
    print(f"{OUT}: {len(files)} files; workspace {len(ws)} files, {sum(len(v) for v in ws.values()) // 1000} kB, "
          f"largest {max(len(v) for v in ws.values())} chars; {len(controls)} controls")
    print("worst ratio per fault:", worst)
    if "--audit" in sys.argv:
        print(derivation)


if __name__ == "__main__":
    main()
