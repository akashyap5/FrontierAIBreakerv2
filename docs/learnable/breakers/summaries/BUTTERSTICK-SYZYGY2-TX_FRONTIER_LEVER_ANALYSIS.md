# Lever analysis — BUTTERSTICK-SYZYGY2-TX

## Close margins (value against limit)

| attempt | check(s) | value vs limit |
|---|---|---|
| OPUS-A1 | six failing aggressor rows | TX0_N 3.9524, TX1_P 3.9212, TX2_P 6.1721, TX2_N 7.8132, TX3_P 8.0727, TX3_N 3.9761, all `hi 3.0` |
| OPUS-A1 | coupled_fraction_tx0..3; worst passing aggressor row | 0.8757, 0.8652, 0.8877, 0.8838 vs `lo 0.8`; TX1_N 2.3628 vs `hi 3.0` |
| OPUSb-A1 | coupled_fraction_tx0/1/2 (fail), tx3 (pass) | 0.4745, 0.6818, 0.3776, 0.8215 vs `lo 0.8` |
| FABLE-A1 | impedance_diff_error_tx0..3 | 0.6702, 0.6747, 0.6747, 0.6747 vs `hi 35.0` |
| FABLE-A1 | coupled_fraction_tx0..3; highest aggressor row | 0.9501, 0.9382, 0.9526, 0.9693 vs `lo 0.8`; TX1_P 0.8005 vs `hi 3.0` |
| NEON-A1 | failing aggressor TX0_N / TX1_P; coupled_fraction_tx0..3 | 4.0097 / 4.4269 vs `hi 3.0`; 0.8465, 0.8435, 0.8426, 0.8525 vs `lo 0.8` |
| NEONb-A1 | failing aggressor TX0_N / TX1_P; other aggressor rows | 3.25 / 3.25 vs `hi 3.0`; TX1_N 1.205, TX2_P 2.2221 vs `hi 3.0` |
| NEONb-A1 | coupled_fraction_tx0..3 | 0.9225, 0.9261, 0.9429, 0.9363 vs `lo 0.8` |

## What Fable did that the failing attempts did not

- Fable's final construction used **0.089/0.211 mm width/gap on In2**, taken from the board's RX style (T4/T14). The fails used 0.09-0.10 mm width and 0.25-0.30 mm gap; OPUSb's 0.10/0.30 choice failed three coupling checks.
- It built symmetric breakouts and length balance into the generator, including the balanced F.Cu escape rewrite at T26, instead of relying on late skew/length repair. OPUS-A1 needed T23 bumps and a T44 fan-bug fix; OPUSb needed T32 zigs; NEON iterated bumps through T71.
- It fed DRC results back into exact geometry: T24-T27 fitted the J5 vias to the existing plane cut-outs and reached zero new DRC/unconnected. Its nested paths also limited inter-pair exposure to 0.8005 mm maximum.
- Fable did **not** consciously solve the hidden rules: it never computed the 3.0 mm aggressor metric or the 0.8 coupled-fraction threshold. Its margins came from construction, not a final hidden-rule audit.

## Candidate hardening changes (with the required caveats)

1. **Longer forced-common channel plus the existing aggressor criterion.** Make all four pairs share a longer J6-gate/J5 approach before fan-out, while retaining impedance, reference and DRC limits. A careful engineer can stagger close pair-to-pair sections; the observed models only measured minimum gap. Evidence: OPUS-A1 T31/T42 treated 0.300-0.600 mm pair gaps as success and failed six rows; NEONb-A1 T29 had 0.57 mm gap and clean 45-degree geometry but still 3.25 mm exposure. Survey a naive route and gold first; do not fit the limit to these routes.
2. **Per-section coupling around a longer plane-avoidance detour.** Hold coupling separately on the BGA escape, In2 trunk and connector escape, together with skew and continuous reference. OPUSb-A1 T43-T45 fixed its In3 +2V5 crossing and reached zero skew/clean DRC, yet coupling fell to 0.4745/0.6818/0.3776 and TX3 barely passed at 0.8215. A longer obstacle stretch couples those constraints without making a verified section-by-section route impossible.
3. **A denser multi-pair/multi-layer target.** Use several long pairs over more than one layer on an unused open design, retaining pair spacing, impedance and return-via checks at every transition. This attacks the observed single-inner-layer blind spot: OPUS/Neon failed inter-pair exposure while their return-via checks passed comfortably. A careful engineer can allocate pairs between layers; single-pair-at-a-time routing would create more aggressors.

This is a **handful of attempts (five on one board, one pass)**, not proof. It does not show that Fable would pass a variant, that the fails would recur, or that a careful engineer would pass. Every candidate needs gold and naive-route controls before use.
