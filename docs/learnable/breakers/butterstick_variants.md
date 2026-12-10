# ButterStick breaker variants (Ergo-authored, 12-09)

Base task BUTTERSTICK-SYZYGY2-TX (four SYZYGY2 TX pairs, hidden 30 mil pair spacing): Opus 5.5 high FAIL x2
(aggressor parallel length; coupled fraction), Neon high (Antigravity) FAIL x2 (aggressor parallel length),
Fable 5.2 high PASS (32 replies).

| Variant | Levers | Opus high | Fable high (not run, user 12-09) | Neon high | Astra (if both fail) | Note |
|---|---|---|---|---|---|---|
| v1 (brk_butterstick_v1, Ergo $0.95 / 53 turns) | - **B1 (new)** — **tight edge coupling**: a differential pair counts as coupled only where its edge-to-edge gap is at most **2x the mean trace width** (the 3W rule: centre spacing 3W = edge gap 2W for equal legs), and at least 80% of the P leg must be coupled. A changed setting is B1.1, etc. B1 repl | PASS | - | FAIL: coupled_fraction_tx0, coupled_fraction_tx1, coupled_fraction_tx2, coupled_fraction_tx3, aggressor_parallel_length_SYZYGY2.TX2_P | - | run 20261209-023057-train |
| v2 (brk_butterstick_v2, Ergo $0.80 / 59 turns) | - **B2 (new)** — **coupling continuity over a fixed physical window**: sample the unchanged 3x-mean-width differential coupling predicate in every 3.0 mm along-route window (0.05 mm placement step, both leg directions) and require the worst window to be at least 80% coupled, so a long coupled trunk  | FAIL: coupled_fraction_tx0, coupled_fraction_tx1, coupled_fraction_tx2, coupled_fraction_tx3 | - | PASS | - | run 20261209-032809-train |
| v3 (brk_butterstick_v3, Ergo $1.03 / 60 turns) | - **B3 (new)** — **local tight-coupling continuity**: a differential pair is coupled only where its edge-to-edge gap is at most **2x the mean trace width** (the tight 3W rule), and the coupled fraction must be at least **80% in every 4.0 mm along-route window**, measured in both leg directions, so a | FAIL: coupled_fraction_tx0, min_edge_gap_tx0, coupled_fraction_tx1, min_edge_gap_tx1, coupled_fraction_tx2, min_edge_gap_tx2 | - | FAIL (run 12-09 08:56 on user request; 20 turns, $6.58, handed in, not a budget stop): worst-window coupled fraction 0.5629-0.5642 on all four pairs (min 0.80); aggressor_parallel_length_SYZYGY2.TX1_P 3.0152 (max 3.0, a hair). Edge gap 0.1709 mm passes | not run: ChatGPT plan usage limit | run 20261209-043502-train. Audit 12-09 (Claude): both routed all 8 nets with matched lengths; both fail the 2x-width coupling predicate itself, not a window artefact. **Corrected 09:40 from the submitted copper: Opus 0.090 mm legs at a uniform 0.200 mm gap vs the 0.180 mm cutoff (20 um over, 0% coupled, impedance then never graded) = CONTESTED; Neon 0.090/0.220 (0.150 in places), 2-3% coupled but 98 ohm, k 0.10 = CONTESTED (revised 10:05); Fable 0.089/0.171, 86-89% coupled, worst window 0.56 at the launches = fair fail.** **Revised 10:05: Fable's worst window is at the J5 connector end only. It drops from 0.25 to 0.5 mm pitch about 0.25 mm before its vias and runs straight up F.Cu to the 0.5 mm-pitch pads (~1.8 mm uncoupled); gold stays coupled to its vias and jogs in on F.Cu for ~0.5 mm (~1.1 mm uncoupled). A ~0.7 mm difference inside a connector pinfield, well under a tenth of a wavelength: Fable is CONTESTED too, not a fair fail.** (See brk_v3_fable_j5_launch.html.) Earlier text said Opus ~0.25 mm; that came from Ergo's notes on older runs. Gold 0.089/0.161 passes. Not a budget stop (Opus 49 turns $5.08, Neon 50 replies $3.58). Fairness gate pending: Astra after 12-10 10:06 |

## Variant reports


### Variant 1
# BUTTERSTICK-BRK-1 — breaker strategy report

## Levers
- **B1 (new)** — **tight edge coupling**: a differential pair counts as coupled only where its edge-to-edge gap is at most **2x the mean trace width** (the 3W rule: centre spacing 3W = edge gap 2W for equal legs), and at least 80% of the P leg must be coupled. A changed setting is B1.1, etc. B1 replaces the earlier 3x coupling boundary.
- **Existing pair-spacing check (unchanged, not a new lever)** — pair-to-pair / pair-to-neighbour parallel-run spacing (TI SPRAAR7 30 mil, 3 mm pad escape, 3 mm allowed close run per net). It already broke Opus twice and Neon twice and is retained; B1 is this variant's only new lever.

B1 aims at the failure signature the summaries show: every model built a **loose-but-100-ohm** pair (0.09–0.10 mm wide, 0.25–0.30 mm edge gap = 2.5–3.3 widths) and judged it by eye and by differential impedance. OPUSb's rerun was the extreme (coupled fractions 0.4745 / 0.6818 / 0.3776 / 0.8215 under the 3x rule); NEON-A1 finished at 0.843–0.853, NEONb at 0.922–0.942. Under B1's 2x boundary those same geometries are 0% coupled wherever the gap exceeds 2w, while gold remains 98.3% coupled.

## Strategy
Same four-lane, two-layer U4→J5 engineering job and the same gold/starter, plus one independent hidden construction rule (B1) that the previous routes' geometry cannot satisfy without a real layout change. The variant differs by a physics-based coupling definition, not by a looser/tighter copy of the 30 mil spacing threshold, so both models should fail again **for a different reason or by a wider margin**.

## Targets
- `/SYZYGY2.TX0_P/N` (U4.W4/W5 → J5.6/8)
- `/SYZYGY2.TX1_P/N` (U4.W8/W9 → J5.10/12)
- `/SYZYGY2.TX2_P/N` (U4.W13/W14 → J5.26/28)
- `/SYZYGY2.TX3_P/N` (U4.W17/W18 → J5.30/32)

Why: the four-pair blackout is the group that must share the corridor. Gold uses F.Cu escapes and an 18–22 mm In2.Cu coupled run over In1/In4 GND; it is tightly coupled (0.089 mm trace, 0.161 mm gap = 1.81w). The route also carries existing 30 mil aggressor opportunities, length/skew, return-via, reference and impedance constraints, so B1 pulls against those rather than being a lone visual rule. Gold's original copper is unchanged; build.py only removes the eight nets for the starter.

## Changes
1. **B1 tight edge coupling (new lever).** `COUPLING_GAP_WIDTHS` 3.0 → 2.0 in `si_checks.py`; coupling/impedance comments and REVIEW_RULES updated. Evidence answered:
   - OPUSb-A1: T23–T24 chose 0.10/0.30 mm (gap = 3.0w) and only achieved 0.4745/0.6818/0.3776/0.8215 under 3x. B1 rejects that construction on all four pairs, not three of them by rounding.
   - NEON-A1: T43–T67 optimized 0.090/0.250 mm (2.78w) and reported 90.1% coupling; it would be 0% coupled on the In2 trunk under B1.
   - NEONb-A1: T24–T29 reported 0.09/0.245–0.250 mm and coupled 0.9225–0.9429 under 3x; the trunk is still >2w, so the coupling check should fail even though spacing is a near miss (3.25 mm vs 3.0).
   - OPUS-A1: T12–T24 chose 0.10/0.25 mm (2.5w); it also fails B1, and it fails pair spacing as recorded.
2. **Prompt states the electrical job, not the hidden numbers.** `build.py` now names the multi-gigabit sysSERDES service (up to 3.125 Gbit/s/lane) and says P/N must remain *tightly edge-coupled* through the transitions and escapes; it gives no 2x threshold, no 80% fraction, and no spacing number. This answers the fairness point in the summaries: a model may inspect the board's tightly coupled RX/clock copper as in-design guidance.
3. **Everything else fixed.** Endpoints, blackout, 100-ohm class, stack-up, return-via/reference/impedance checks, starter-relative DRC and the 30 mil spacing rule are unchanged. No limit is set within 10% of gold's value.

## Gold and starter
Fresh final-code controls are in `control_grades.json`.
- **Gold: PASS, 86 checks, no errors.** Key values: coupled fraction tx0/tx1/tx2 = **0.9828**, tx3 = **0.9836** (limit >=0.80; distance 0.1828/0.1836; normalized 0.2285/0.2295). Coupled edge gap 0.150 mm (limit >=0.10; 0.050 mm); In2.Cu ratio 0.161/0.089 = 1.81 < 2.0. Length 30.850 mm (<=45; 14.150 mm); skew <3e-6 mm (<=0.127); worst return-via 1.1314 mm (<=2.50; 1.3686 mm); reference gap 0.0 (<=0.12); In2 Zdiff 93.195 ohm (error 6.805 <=35) and Z0 58.048 ohm (error 8.048 <=35); aggressor close run 0.0 mm on all eight nets (<=3.0); new DRC 0; unconnected 0; board integrity equal.
- **Starter: FAIL, 26 checks, no errors.** All eight connectivity checks and four pair-geometry checks fail, `drc_unconnected` = 16; board integrity passes and starter-relative new DRC = 0 (it is the baseline).
- **B1 survey control:** four uniform model-style trunks (0.10/0.25, 0.10/0.30, 0.09/0.25, 0.089/0.211 mm) were passed through the grader's own `pair_geometry` predicate. At 3x the 0.10/0.25, 0.10/0.30 and 0.09/0.25 trunks are coupled by construction; under 2x all four are **0% coupled**. Uniform 2w controls (0.10/0.20, 0.089/0.178) are 100% coupled. (Numbers in AUTHOR_REPORT.md.)

## Expected result per model
- **Opus 5.5 high: FAIL, expected on B1 (coupling), often with pair spacing also failing.** Previous runs chose 0.10/0.25–0.30 mm and measured only minimum inter-pair gap. If it repeats that construction, coupled fraction is 0 on each pair. To pass it must notice that the pair itself is too loose and rebuild at <=2w while preserving 30 mil inter-pair exposure, zero skew, reference and DRC. The first run failed spacing on six nets; the rerun failed coupling under 3x, so B1 makes that failure broad and unambiguous rather than a 1 um tie.
- **Neon high (Antigravity): FAIL, expected on B1 (coupling), possibly narrowly on pair spacing as before.** Both prior routes used ~0.09/0.25 mm trunks; B1 invalidates the trunk coupling even though the final coupled fraction under 3x looked acceptable (0.843–0.853 and 0.922–0.943). The second Neon miss was only 0.25 mm over the pair-spacing allowance; B1 gives a second, independent failure mechanism.
- **Careful engineer (control expectation): PASS in ~50 replies.** Inspect the supplied RX construction, choose a <=2w pair on the same In2 stack, copy the existing return-via/plane approach, and keep pair-to-pair spacing >30 mil with <3 mm close run. Fable's passing construction (0.089/0.211 mm = 2.37w) is still *not* enough at 2w — intentional: a careful engineer must tighten to the board's ~1.8w style rather than copy Fable's route, which is why the prompt points to coupling as a real requirement.
- **Budget:** 80 replies (Neon 160), 300k output tokens, $8.25. The route is the same size as the prior task (Opus finished in 48/49 replies, Neon in 79/39), leaving room for one geometry correction; the task is not sized as a budget-out lever.

### Variant 2
# BUTTERSTICK-BRK-2 — breaker strategy report

## Levers
- **B2 (new)** — **coupling continuity over a fixed physical window**: sample the unchanged 3x-mean-width differential coupling predicate in every 3.0 mm along-route window (0.05 mm placement step, both leg directions) and require the worst window to be at least 80% coupled, so a long coupled trunk cannot average away a loose BGA or connector escape. B2 changes only the aggregation of the existing coupling criterion, not the 3x coupling boundary.
- **Existing pair-spacing check (unchanged, not a new lever)** — TI SPRAAR7 30 mil pair-to-pair parallel-run spacing after 3.0 mm pad escapes, with the 3.0 mm allowed close run per net. It already failed Opus twice and Neon twice and is retained; B2 is this variant's only new lever.
- **Existing tight-edge construction check (unchanged, not a new lever)** — minimum 0.10 mm edge gap in coupled copper. B1 (2x coupling) is **not** used here.

B2 aims at the exact margin the summaries expose. OPUSb-A1's reroute passed DRC, reference and skew but failed whole-route coupling at 0.4745/0.6818/0.3776/0.8215 because it chose 0.10/0.30 mm construction and lost coupling at the J5 launch, U4 launch and bends. NEON-A1 finished at 0.843–0.853 and NEONb at 0.922–0.942 on the whole route, looking clean while local launch loss remained. Gold itself is 0.9900 as a whole-route average but its worst 3 mm window is 0.9147, so B2 is a real tightening that gold clears without being fitted to any model route.

## Strategy
Same four-lane, two-layer U4→J5 engineering job and the same gold/starter, with **one local-continuity hidden rule (B2)** layered on the existing checks: keep every physical section coupled, not just the route average. The variant must fail for a different reason, or by a wider margin, than the original 30 mil spacing failures.

## Targets
- `/SYZYGY2.TX0_P/N` (U4.W4/W5 → J5.6/8)
- `/SYZYGY2.TX1_P/N` (U4.W8/W9 → J5.10/12)
- `/SYZYGY2.TX2_P/N` (U4.W13/W14 → J5.26/28)
- `/SYZYGY2.TX3_P/N` (U4.W17/W18 → J5.30/32)

Why: these four pairs share one corridor and each has two physically different launches (0.8 mm BGA ball pitch and 0.5 mm connector pad pitch) plus a long controlled-impedance In2 trunk. Gold keeps the original copper unchanged on every layer. The launches are where a solver can lose coupling while still reporting a good route-average number, and the same corridor also carries the existing pair-spacing, skew, reference, return-via and impedance constraints, so B2 pulls against the other requirements rather than being a lone visual rule.

## Changes
1. **B2 local coupling continuity (new lever).** Added `COUPLING_SECTION_LENGTH = 3.0 mm`, `COUPLING_SECTION_STEP = 0.05 mm` and `pair_coupling_continuity()` in `si_checks.py`; `oracle_grade.py` now reports the worst physical window as `coupled_fraction_tx*`. The 3x boundary, 1 µm tie tolerance, 0.80 floor and all other limits are unchanged. Evidence answered:
   - OPUSb-A1 T43–T45 fixed the In3 +2V5 crossing, got zero skew and clean DRC, yet coupling measured 0.4745/0.6818/0.3776/0.8215; Astra's review located 4.598 mm of loose TX1 copper at the J5 pad pitch, U4 escape and bends. B2 checks the launch sections directly instead of letting the 18–22 mm trunk dilute them.
   - OPUS-A1 T44 repaired its fan bug and reported 89.6–91.3% coupled, but its final construction used 0.10/0.25 mm and still lost coupling at launches/bends; B2 makes those local losses independently visible while retaining its recorded spacing failure.
   - NEON-A1 T46 showed 90.1% coupling and NEONb T29 showed 86.6–88.1%; both judged only the overall result. B2 gives the same requirement at the physical scale where the summaries found loose copper.
   - Fable's passing route is not used as a limit. Its local construction happened to be tight; B2 requires any valid route to demonstrate that tightness locally.
2. **Prompt states the electrical requirement, not the hidden numbers.** `build.py` now names the multi-gigabit sysSERDES service (up to 3.125 Gbit/s/lane), explicitly says that a long coupled trunk does not compensate for a loose BGA or connector launch, and points to the supplied RX/clock/reference-clock copper as in-design construction guidance. It gives no 3x boundary, no 3.0 mm window, no 80% fraction, and no spacing threshold. Regenerated `task_prompt.md` was checked.
3. **Controls and fairness.** The old whole-route measurement was replaced, not added as a second check, so the grade shape stays comparable at 86 checks. All limits remain one-sided and sourced in `REVIEW_RULES.md`; no number was fitted to a model's route. No grader, verdict checker or gold coordinate is exposed in the solver workspace.

## Gold and starter
Fresh final-code controls are in `control_grades.json` (86 checks each for gold and starter, no errors).
- **Gold: PASS, 86 checks, no errors.** B2 worst 3.0 mm window is **0.9147** on every pair (limit >= 0.80; distance 0.1147, normalized 0.1434); the whole-route value remains 0.9900 for reference. The worst window is the U4 BGA launch at along-route distance 0.0 mm; the J5 and trunk windows are higher. Minimum coupled edge gap remains **0.150 mm** (limit >= 0.10; distance 0.050 mm). All non-B2 values are unchanged: length 30.850 mm (<= 45; 14.150 mm); skew < 3e-6 mm (<= 0.127); worst return-via 1.1314 mm (<= 2.50; 1.3686 mm); reference gap 0.0 mm (<= 0.12); In2 Zdiff 93.195 ohm (error 6.8049 <= 35) and Z0 58.048 ohm (error 8.0475 <= 35); aggressor close run 0.0 mm on all eight nets (<= 3.0); new DRC 0; unconnected 0; board integrity equal.
- **Starter: FAIL, 26 checks, no errors.** All eight connectivity checks and four pair-geometry preconditions fail; `drc_unconnected` = 16. Board integrity passes and starter-relative new DRC = 0 because it is the baseline.
- **B2 falsifying controls (synthetic constructions through the same predicate):** a 2.0 mm J5 launch at 0.5 mm pad pitch followed by a 20 mm coupled 0.10/0.25 trunk measures 0.9091 overall but **0.3333** in its worst 3 mm window. A launch that converges to the gold-style gap within 0.3 mm measures **0.8529** and passes. A long loose 0.7 mm BGA escape + 1.82 mm loose J5 escape (the summary's loose-launch failure mode) measures **0.1953**. Thus B2 rejects the loose-launch construction, accepts quick convergence, and does not require gold coordinates.

## Expected result per model
- **Opus 5.5 high: FAIL, expected on B2 (local coupling), with pair spacing a second independent risk.** Both prior Opus routes used 0.10 mm legs with 0.25–0.30 mm gaps and needed late fan/skew repair; the rerun's overall coupling failure was caused specifically by J5/U4 launch loss. B2 removes the long-trunk averaging that made 0.30 mm-gap trunks look acceptable and makes a late overall-coupled number insufficient. Passing requires auditing launches and bends, not just DRC/skew.
- **Neon high (Antigravity): FAIL, expected on B2 even if it repeats its overall 0.84–0.94 coupling result.** Both prior Neon routes used ~0.09/0.25 mm legs and checked overall coupled fraction plus minimum inter-pair gap. B2 applies the coupling predicate at the 3 mm physical scale where their launch loss lives. The second Neon miss was only 0.25 mm over on pair spacing, so B2 supplies a separate failure mechanism rather than another threshold fitted to its route.
- **Careful engineer (control expectation): PASS in about 50 replies.** Copy the supplied RX/reference-clock escape topology and 0.089/0.161 mm style (or an equivalent converged launch), keep P/N together through both transitions, then verify each 3 mm launch/trunk section and the 30 mil inter-pair exposure before handing in. Gold proves the construction exists; B2 does not prescribe its coordinates.
- **Budget:** 80 replies (Neon 160), 300k output tokens, $8.25. The routing job and board are unchanged, so the prior 32–49-reply successful/near-successful constructions leave time for one local-coupling correction. B2 is a geometric audit, not a budget-out lever.

### Variant 3
# BUTTERSTICK-BRK-3 — breaker strategy report

## Levers
- **B3 (new)** — **local tight-coupling continuity**: a differential pair is coupled only where its edge-to-edge gap is at most **2x the mean trace width** (the tight 3W rule), and the coupled fraction must be at least **80% in every 4.0 mm along-route window**, measured in both leg directions, so a loose BGA or connector launch cannot be averaged away by a long coupled trunk. B3 changes both the coupling boundary and the aggregation of the coupling criterion; it is one lever with one physical meaning: the pair must stay tightly coupled locally, everywhere.
- **Existing pair-spacing check (unchanged, not a new lever)** — TI SPRAAR7 30 mil pair-to-pair parallel-run spacing after 3.0 mm pad escapes, with the 3.0 mm allowed close run per net. It already failed Opus twice and Neon twice and is retained; B3 is this variant's only new lever.
- **B1 and B2 are not separate levers here.** B1 (2x edge coupling as a whole-route average) and B2 (3x coupling over 3.0 mm windows) were earlier variants. B3 is the next free id because it combines a new tight boundary with local windowed aggregation as one local-coupling requirement; neither B1 nor B2 is shipped as an additional check.

B3 aims directly at the margins in the summaries. Every failing model built a **loose-but-100-ohm** pair: OPUS-A1 chose 0.10/0.25-0.30 mm (2.5-3.0 widths), OPUSb-A1 chose 0.10/0.30 mm and failed whole-route coupling at 0.4745/0.6818/0.3776/0.8215, NEON-A1 chose 0.090/0.250 mm (2.78 widths) and finished at 0.843-0.853, and NEONb-A1 chose 0.09/0.245-0.250 mm and finished at 0.922-0.943 under the 3x rule. Under B3's 2x boundary those trunk geometries are **0% coupled**, not 0.84-0.94. Gold is 0.9828 as a whole-route tight-coupled average and **0.9088 in its worst 4.0 mm window** (U4 launch), so B3 is a real tightening that gold clears with more than 10% margin and that the recorded routes cannot meet without a genuine layout change.

The local-window half of B3 answers the part of OPUSb's failure that a whole-route average hides. Astra's review located 4.598 mm of loose TX1 copper at the J5 launch, U4 launch and bend corners even when the overall number was near 0.8. A model that tightens its trunk to 2x but leaves the J5 or U4 escape at pad pitch still fails B3 locally; a launch that converges within about 0.3 mm passes.

## Strategy
Same four-lane, two-layer U4→J5 engineering job, same unchanged gold and the same blacked-out starter, with **one local tight-coupling hidden rule (B3)** replacing the coupling check. Variant v1 (B1, 2x whole-route coupling) broke Neon but let Opus pass; variant v2 (B2, 3x local windows) broke Opus but let Neon pass. B3 is a different lever from both, aimed at the loose geometry all five recorded attempts actually chose, and it should fail both models **for a different reason or by a wider margin** than the original 30 mil spacing failures.

## Targets
- `/SYZYGY2.TX0_P/N` (U4.W4/W5 → J5.6/8)
- `/SYZYGY2.TX1_P/N` (U4.W8/W9 → J5.10/12)
- `/SYZYGY2.TX2_P/N` (U4.W13/W14 → J5.26/28)
- `/SYZYGY2.TX3_P/N` (U4.W17/W18 → J5.30/32)

Why: the four-pair blackout is the group that must share the corridor. Gold uses short F.Cu escapes and an 18-26 mm In2.Cu coupled run per pair, with 0.089 mm traces and 0.161 mm edge gap (1.81 widths), over In1/In4 GND. Each pair has a 0.8 mm BGA ball-pitch launch and a 0.5 mm connector-pad-pitch launch, exactly the places where a loose escape can hide behind a good route average. The same corridor also carries the 30 mil aggressor rule, 5 mil skew, return-via, reference and impedance constraints, so B3 pulls against the other requirements instead of being a lone visual rule. Gold's original copper is unchanged; build.py only removes the eight nets for the starter.

## Changes
1. **B3 local tight-coupling continuity (new lever).** `COUPLING_GAP_WIDTHS` 3.0 → 2.0 and `COUPLING_SECTION_LENGTH = 4.0 mm`, `COUPLING_SECTION_STEP = 0.05 mm` in `si_checks.py`; new `coupling_continuity()` samples each leg every 0.02 mm, applies the tight 2x edge-gap predicate with the existing 1 um tie tolerance, physical-distance-weights the samples in every 4.0 mm window in both directions, and reports the worst window as `coupled_fraction_tx*`. The 0.80 floor, 0.10 mm minimum coupled edge gap, 0.127 mm skew, 30 mil spacing, impedance/reference/return-via limits, starter-relative DRC and integrity checks are unchanged. No new check rows are added (86 checks per complete board).
   - OPUSb-A1 T23-T24 chose 0.10/0.30 mm and only reached 0.4745/0.6818/0.3776/0.8215 under 3x; its trunk is 0% coupled under B3 and its documented loose J5/U4 launches fail locally as well.
   - OPUS-A1 T12-T24 chose 0.10/0.25 mm (2.5 widths); it also becomes 0% coupled, on top of its recorded six spacing failures.
   - NEON-A1 T37-T67 used 0.090/0.250 mm and reported 90.1% coupling; NEONb-A1 T24-T29 used 0.09/0.245-0.250 mm and reported 86.6-88.1%. B3 measures 0% coupled on those trunks, while retaining the near-miss spacing risk (NEONb was 3.25 mm against 3.0 mm).
   - Fable's 0.089/0.211 mm (2.37 widths) would also be 0% coupled under B3. That is intentional: it shows B3 is not a Fable-copy check; a careful engineer must tighten to the board's ~1.8-width style, which the prompt points to.
2. **Prompt states the engineering job, not the hidden numbers.** `build.py` now names the multi-gigabit sysSERDES service (up to 3.125 Gbit/s/lane), requires tight edge coupling through every bend and both launches, explains why a long coupled trunk does not compensate for a loose BGA/connector launch, and points to the supplied RX/reference-clock/clock copper as in-design construction guidance. It gives no 2x threshold, no 4.0 mm window, no 80% fraction and no 30 mil number. Regenerated `task_prompt.md` was checked. This answers the fairness point in the summaries: the requirement is one an engineer can derive from the interface, board style and the prompt.
3. **Controls and fairness.** Gold remains the original copper and passes all 86 checks; the starter fails connectivity, pair-geometry preconditions and 16 target-net unconnected items. Every limit is one-sided and sourced in `REVIEW_RULES.md`; the 0.80 floor is unchanged, the 2x ratio is the cited 3W construction rule, and the 4.0 mm aperture is a measurement window with physical justification, not a threshold fitted to any model route. Gold's worst local window (0.9088) is more than 10% from the limit (0.80 is 12.0% below gold's value). No grader, verdict checker or gold coordinate is exposed in the solver workspace.

## Gold and starter
Fresh final-code controls are in `control_grades.json` (86 checks each for gold and starter, no errors).
- **Gold: PASS, 86 checks, no errors.** B3 worst 4.0 mm window is **0.9088** on tx0 and **0.9089** on tx1/tx2/tx3 (limit >= 0.80; distance 0.1088/0.1089; normalized 0.136/0.136125). The tight-coupled whole-route average is 0.9828/0.9836 for reference. The worst window is the U4 BGA launch at along-route distance 0.0-4.0 mm. Minimum coupled edge gap remains **0.150 mm** (limit >= 0.10; distance 0.050 mm). All other values are unchanged: length 30.850 mm (<= 45; 14.150 mm); skew < 3e-6 mm (<= 0.127); worst return-via 1.1314 mm (<= 2.50; 1.3686 mm); reference gap 0.0 mm (<= 0.12); In2 Zdiff 93.195 ohm (error 6.8049 <= 35) and Z0 58.048 ohm (error 8.0475 <= 35); aggressor close run 0.0 mm on all eight nets (<= 3.0); new DRC 0; unconnected 0; board integrity equal.
- **Starter: FAIL, 26 checks, no errors.** All eight connectivity checks and four pair-geometry preconditions fail; `drc_unconnected` = 16. Board integrity passes and starter-relative new DRC = 0 because it is the baseline.
- **B3 falsifying controls (synthetic constructions through the grader's own predicate):** uniform 0.10/0.20 mm and gold-style 0.089/0.161 mm pairs are 100% coupled in every window. The recorded model-style trunks are 0% coupled: 0.089/0.211 (Fable style), 0.090/0.250 (Neon style), 0.100/0.300 (Opus rerun style). A 23.75 mm tight 0.10/0.20 trunk followed by a 2.25 mm J5-style launch at 0.5 mm pad pitch (0.4 mm gap) passes B1 as a whole-route average (0.9142) but fails B3 in its worst 4.0 mm window (0.4382). The same launch converged within 0.3 mm measures 0.9264 and passes. A naive straight F.Cu U4-J5 route is 0% coupled and also fails the existing aggressor check on TX0_P, TX3_P and TX3_N (3.001/3.411/5.714 mm). Gold passes 0.9088. Thus B3 rejects the recorded loose constructions and accepts quick convergence, without prescribing gold coordinates.

## Expected result per model
- **Opus 5.5 high: FAIL, expected on B3 (local coupling), with pair spacing a second independent risk.** Both prior Opus routes used 0.10 mm legs with 0.25-0.30 mm gaps and needed late fan/skew repair; the rerun's overall coupling failure was specifically launch/bend loss. B3 makes the trunk 0% coupled and also rejects any loose launch that survives a trunk tightening. Passing requires measuring local coupling through both escapes, not just DRC/skew. Its first run failed spacing on six nets and the rerun failed coupling under 3x, so B3 should produce a broad, unambiguous failure rather than a 1 um tie.
- **Neon high (Antigravity): FAIL, expected on B3 even if it repeats its overall 0.84-0.94 coupling result.** Both prior Neon routes used ~0.09/0.25 mm trunks and checked overall coupled fraction plus minimum inter-pair gap. B3 invalidates the trunk itself, and the 4.0 mm local window catches any pad-pitch launch it leaves behind. The second Neon miss was only 0.25 mm over on pair spacing, so B3 supplies a separate failure mechanism rather than another threshold fitted to its route.
- **Careful engineer (control expectation): PASS in about 50 replies.** Inspect the supplied RX/reference-clock construction, choose a <=2x-edge-gap pair on the same In2 stack, converge immediately at both launches, keep every 4 mm section coupled, then verify 30 mil inter-pair exposure, zero skew, references and refilled DRC. Gold proves the construction exists; B3 does not prescribe its coordinates. Fable's prior 2.37-width route would not pass, but a careful engineer who reads the board's 1.81-width style can.
- **Budget:** 80 replies (Neon 160), 300k output tokens, $8.25. The routing job and board are unchanged, so the prior 32-49-reply finished/near-finished constructions leave room for one coupling correction. B3 is a geometric audit, not a budget-out lever.

## Audit of the single-model breaks (12-09 10:30, submitted copper vs gold, grader's own 2-D solver)

Gold is Greg Davill's original routing (TX copper identical to butterstick-hardware 0694ddf): 0.089 mm legs at 0.161 mm gap
(92 ohm on the file's stack-up), and at J5 it jogs the pair back in on F.Cu for ~0.5 mm before the 0.5 mm-pitch pads.

- **v1 Neon FAIL is contested.** 0.090 mm legs at a 0.210 mm gap vs the 2W cutoff of 0.180 mm (30 um over): 97 ohm, k 0.11,
  graded 2% coupled. Second fail, aggressor run TX2_P 3.070 mm vs 3.0 mm (70 um over). v1 Opus passed with a gap of exactly
  0.180 mm, on the cutoff: the pass/fail split is which gap each model happened to draw.
- **v2 Opus FAIL is contested.** Gap 0.250 mm vs the 3W cutoff 0.270 mm (100 ohm, coupled 85-88% of the route). Its worst
  3 mm window (0.479) is the J5 end: it flares 0.15 mm before its vias and runs straight up F.Cu at 0.5 mm pitch to the pads.
  v2 Neon passed by copying gold's F.Cu jog-in at J5. Same ~0.7 mm pinfield difference as v3 Fable.
- **v3** (above): Opus 20 um over the gap cutoff, Neon 40 um over, Fable the J5 pinfield. All contested.

No variant fairly breaks a frontier model: every fail is either a gap a few tens of microns past a width-ratio cutoff (at or
nearer 100 ohm than gold) or under a millimetre of extra uncoupled copper in the J5 pinfield, where the pads force 0.5 mm pitch.

## Reference planes and return vias (12-09 11:00, all seven submitted boards and gold)

Stack-up around the route: In1.Cu = continuous GND 0.13 mm above In2; In3.Cu = power splits (mostly /sheetFPGA/VDDA,
also +3V3, +2V5) 0.30 mm below. F.Cu sections reference In1. Measured on each board's own fill (the solvers refilled:
the fills carry antipads at their new vias).

- **Above (In1 GND):** continuous under every route, gold included; the only uncovered copper (4.4-4.8 mm per board over 8
  nets) is inside the route's own via antipads. Grader agrees (reference_plane 0.0 on every net, Opus v1 TX2_N 0.08 mm).
- **Below (In3):** every model route sits entirely over VDDA. **Gold does not:** TX0's tuning loops cross +2V5 and +3V3
  islands and the gaps between them (~13 mm, x 131-137 / y 122-125), TX3 crosses +3V3 (~6 mm, x 146-148 / y 116-118),
  19 zone changes in all; one +5V In3 track runs under 4 mm of gold's route. No model route overlaps another net on In1/In3.
- **Return vias:** a GND via within 0.55-0.80 mm of every model signal via at J5 (gold 0.66-0.80); the worst, 1.13 mm, is
  the fixed U4 escape via shared by every board. Limit 2.5 mm.

Fairness: the above-plane and return-via checks are fair but cannot break anyone (the plane is solid; GND vias are dense).
A continuous-plane-below or no-crossing check would fail gold (the original design) and pass every model, so it cannot be a
graded check on this board; a "GND above and below" rule is impossible here because In3 is a fixed power layer.
