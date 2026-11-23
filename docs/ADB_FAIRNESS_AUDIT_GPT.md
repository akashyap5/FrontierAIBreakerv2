## Differential buffer — FAIR

All electrical limits and score weights match `instruction.md`. The only undisclosed measurement detail I found is the AC sweep density, which can affect a borderline result.

| Check in `tests/verify.py` | Strict limit in `instruction.md` | Worst reference margin |
|---|---|---|
| Input-current eligibility gate | Line 11: differential input current <20 µA at 40 MHz | 2.546 µA below |
| AC gain, ⅓ credit | Line 15: >0.99 V/V throughout 1–40 MHz | 0.00531 V/V above |
| Aggregate SFDR, ⅓ credit | Line 16: >90, >80, >70 dB at 1, 11, 41 MHz respectively | 2.102, 7.507, 2.576 dB above |
| Fundamental gain within that SFDR check | Line 16: >0.95 V/V at each tone | 0.04640, 0.04636, 0.04057 V/V above |
| DC power, ⅓ credit | Line 17: <1 mW summed across VDD, VCM, VIN, VIP | 0.21809 mW below |

Margins use `reference_results.json`. **AC gain is tightest**, at 0.54% above its floor. A missing or failing current measurement at any corner zeros the entire score, as disclosed.

Lines 27–30 disclose that public runners test one selected frequency. Held-out `tb_ac_power.spi` uses 100 points/decade and scores the sampled minimum. The separately reported 40 MHz gain has no independent threshold. Both `tb_sfdr.spi` decks and public `measure_sfdr.py` agree on the 0.8 V differential peak, 1 pF per output, final 49–50 µs window, 1,000 samples and full-Nyquist spur search. Simulator options and all five scored corners match at 1.80 V and 27 °C.

`tests/test.sh` invokes the published `--allow-ideal R C` checker. The supplied verifier shows no additional topology test. Line 3 prohibits direct resistive conduction, but the verifier enforces its electrical consequences. Passing isolated public frequencies can miss an in-band gain dip. The full-band requirement itself is clear.

## Transimpedance amplifier — FAIR WITH CAVEATS

Every full-credit limit and test condition is disclosed, but `tests/verify.py` uses an undisclosed evaluation order that can change partial credit.

| Check in `tests/verify.py` | Strict limit in `instruction.md` | Worst reference margin |
|---|---|---|
| Small-signal transimpedance | Line 13: >8 kΩ at 1 MHz | 135.52 Ω above |
| Upper −3 dB bandwidth | Line 14: >750 MHz relative to 1 MHz | 14.863 MHz above |
| Maximum input-noise density | Line 15: <5 pA/√Hz over 10–500 MHz | 0.91327 pA/√Hz below |
| Integrated input noise | Line 16: <0.10 µA rms over the same band | 0.0232592 µA rms below |
| SFDR and fundamental transimpedance, jointly | Line 17: >70 dBc and >8 kΩ at 100 MHz, 10 µA peak | 1.2431 dB and 70.71 Ω above |
| DC power | Line 18: <5 mW summed across VDD and VCM | 0.70473 mW below |

In `reference_results.json`, **fundamental transimpedance is tightest**, passing by 0.88% at `ff`, 85 °C.

The public `tb_*_tt.spi` and held-out `tests/benches` decks agree on 0.3/0.2 pF input/output loads, simulator tolerances, AC and noise grids, and the final 16-cycle FFT at 1,024 points/cycle. Lines 7 and 28 disclose both differences from public defaults: all five corners at −40/27/85 °C and 1.80 V, and 10 µA versus 5 µA peak. `run_public.py --sfdr-input-peak-ua 10` reproduces the scored amplitude. `tests/test.sh` invokes the published `--allow-ideal R` checker. No additional legality rule appears in the supplied verifier.

Each check earns ⅙. An AC or power failure blocks both noise checks and SFDR. A noise failure blocks SFDR. A nominal failure can also award sibling checks on nominal evidence alone. These rules affect partially compliant designs. I found no hidden electrical condition that would reject a fully compliant design.

The workspace was read-only, so the audit is delivered here. No bench or verifier was executed.