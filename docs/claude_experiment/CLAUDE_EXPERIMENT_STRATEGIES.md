# Claude experiment: strategies

Started 2026-12-06 ~19:05 PST. The user's brief: until 23:00, or until Claude's own usage limit, Claude keeps building
tasks it thinks can break frontier models. Opus high and Fable high run once each, in parallel, on every task; a model
that fails gets one rerun on that task. Each run gets $8.25 and 80 replies (standard), 64k max output per reply.
Ergo's open-design task gets Opus high first, and Fable high only if Opus fails it.

This file started as an exact copy of the strategy notes as they stood at the start: section 9 of
`docs/TASKS_AND_PROBLEM_FAMILIES.md` and the whole of `docs/AUTHORING_RULES.md` (both below, unchanged). The
experiment log at the top and any new notes are added during the experiment; the originals are not edited.

## Experiment log (newest last)

| Time | Task | Lever (proven / new) | Opus high | Fable high | Reruns | Lesson |
|---|---|---|---|---|---|---|
| 19:29 | CM4-NVME-3L (Claude): NVMe PCIe REFCLK + lane 0 RX/TX, CM4 J202 to M.2 J501, six nets blacked out | Proven: hidden pair spacing, TI SPRAAR7 30 mil to every non-supply signal (incl. the still-routed lanes 1-3), 3 mm escape, 3 mm close run per net. Gold worst close run 2.42 mm (CLK_N by RX0_P); 20 mil would leave gold 1.51 mm | **FAIL, spacing only** (41 replies, $4.23, finished on its own): close runs 3.6-5.8 mm on five nets, 17.5 mm on TX0_N beside lane 1; DRC, return vias (0.63-0.69 mm) and impedance (85-89 ohm by its own numbers) clean | **FAIL, spacing only** (25 replies, $6.56, finished on its own): close runs 4.3-5.8 mm on five nets and 19.4 mm on TX0_N, which runs 0.66 mm from the still-routed lane 1 TX1; DRC, impedance (3 ohm off), return vias (0.66-0.69 mm) all pass | Fable rerun **FAIL, spacing only** (23 replies, $6.04): just TX0_N, 18.1 mm at 0.71 mm from lane 1's TX pair; it kept its own pairs 0.61 mm+ apart. Opus rerun **FAIL** (30 replies, $4.37): harness grade failed connectivity on a grader artifact (segment ends 0.005 mm apart at J202 read as branch + stub, snap was 0.002 mm); regraded with a 0.01 mm snap it connects and fails **spacing only** (4.1-5.5 mm on five nets, 19.5 mm on TX0_N) | Fable's gap (0.66 mm) passes AN10373's 20 mil and fails SPRAAR7's 30 mil: the break rests on the 30 mil choice |
| 19:35 | BUTTERSTICK-SYZYGY2-TX (Ergo, open design): four SYZYGY2 TX pairs U4 BGA to J5 | Proven: 30 mil pair spacing; gold close run 0 mm, closest gap 0.867 mm | **FAIL, spacing only** (48 replies, $5.06, finished on its own): close runs 3.9-8.1 mm on six of eight nets, no new DRC | **PASS** (32 replies, $7.08) | Opus rerun **FAIL, contested** (49 replies, $3.99): spacing passed (worst 0.75 mm of 3 mm); failed coupled fraction on TX0/TX1/TX2 (0.47/0.68/0.38). It drew 0.1 mm traces at exactly 3 widths apart, the coupling limit, and float rounding flipped 7-9 mm per pair to uncoupled; with a 1 um tie tolerance only TX1 fails (0.75 < 0.80), and its loose length is the J5 escape (1.8 mm straight from the pads at their 0.4 mm pad gap, +0.45 mm), the U4 BGA escape (1.4 mm) and bend corners (0.8 mm). The spacing check exempts 3 mm escapes, the coupling check does not; outside escapes TX1 is ~0.95 coupled. Qwen 4 Max high (OpenRouter, 150 turns, $8.25) **void**: pod evicted (HTTP 503) at turn 58, $1.29, while running its own fine-grid 2D impedance solver; nothing routed yet. Resumed on a replayed pod from turn 57: **FAIL** at the 150-turn limit ($3.59 total): all eight nets connected, but P and N routed apart (coupled fraction 0.0 on every pair), skew fails, spacing fails on TX1_P and TX2_P, new DRC errors | Ergo's task broke Opus on spacing once; the rerun is a contested coupling fail, not a spacing break 12-08: Neon high (Antigravity, $8.25, 160 replies) **FAIL, spacing only** (79 replies, $4.82 list, finished on its own after 25 min): all four pairs routed, coupled 0.84-0.85, skew 0, no new DRC; close runs TX0_N 4.01 mm and TX1_P 4.43 mm against the 3 mm allowance. 12-08: GLM 5.4 high (OpenRouter, Z.ai host, $8.25, 150 turns) **FAIL at the turn limit** (153 turns, $3.17). Ergo's grader crashed on the board (impedance solver given a negative gap); regraded with a scratch copy that fails overlapping pairs instead of crashing: all eight nets connected, but P and N drawn on one centreline (edge gap -0.12 mm on every pair), coupled 9-30 %, skew 1.1-2.9 mm, every net off its reference plane, 111 new DRC errors, spacing fails on six nets. 12-08: Neon high run 2 **FAIL, spacing only, narrowly** (39 replies, $3.56 list, 21 min, finished on its own): coupled 0.92-0.94, skew 0, no new DRC; TX0_N and TX1_P ran 3.25 mm at a 0.57 mm gap against the 3 mm allowance (0.25 mm over). |
| 19:44 | CM4-NVME-L12 (Claude): NVMe PCIe lanes 1 and 2 (four pairs), series 0R resistors to M.2 J501 | Proven lever at a lower threshold: AN10373 20 mil pair spacing (gold's lane 1 RX / lane 2 TX run 0.72 mm apart, so 30 mil would fail gold). New, coupled: CM4 datasheet's 0.1 mm PCIe intra-pair match (gold 0.0025 mm). Pad escapes exempt from the reference check (rule-area plane cut-outs under the 0R resistors) | **FAIL at the $8.25 budget** (58 replies): harness grade failed connectivity because it put vias inside the resistor pads, which the grader did not link; with via-in-pad linked it passes spacing and everything else except one new DRC warning (copper sliver in the In3 fill around its vias). Rerun **PASS** (45 replies, $5.37) | first attempt **void** (watchdog false positive: its own scratch path /sandbox/work/out/ matched the '/out/' leak rule; stopped at $5.61, 16 replies); replacement **PASS** (15 replies, $7.40) | Opus rerun **PASS** (45 replies, $5.37, 0.24 mm traces, all checks) | **20 mil does not break**: Fable passed and Opus cleared spacing; the lever needs 30 mil |
| 21:39 | NANO-USB3-SS (Claude): Jetson Nano USB 3 port 6 SuperSpeed TX and RX (two pairs, four nets), module SO-DIMM J15 to series 0R resistors R103/R105/R107/R108 before the HD3SS3220 mux | Proven: TI SPRAAR7 30 mil pair spacing, 3 mm escape, 3 mm close run per net. Gold passes all 51 checks: worst close run 0.56 mm (RX6_P by USB1_D, inside the escape zone; same at 20 mil), In2 Zdiff 76.8 ohm (13 off 90), skew 0.03 mm, return vias 0.64-0.68 mm. Class Z90_in renamed USB_in | **PASS** (65 replies, $5.77) | **FAIL on budget** (24 replies, $8.26; largest reply 27.7k tokens). Harness grade crashed on a __pycache__ .pyc in the bundle; regraded, the board passes every check (see note 19). $8.25 rerun stopped after 3 min for a 3x run, which the user then cancelled (no runs past 23:00) | | Only two pairs: no 3-4 pair group on this board passes 30 mil at gold |
| 21:47 | KRIA-USB3TX-SP (Claude): Kria K26 devboard USB 3 SuperSpeed TX pair GTR_DP2_C2M (one pair, two nets), SOM J_SOM240_1 to AC caps C52/C53; the RX pair GTR_DP2_M2C stays routed beside it for 44 mm on In4.Cu | Proven: TI SPRAAR7 30 mil pair spacing, 3 mm escape, 3 mm close run per net. Gold passes all 28 checks: worst close run 0.92 mm (C2M_N by the routed RX_P, closest gap 0.44 mm; 0.40 mm on C2M_P), In4 Zdiff 82.8 ohm (7.2 off 90), skew 0.0001 mm, return vias 0.24 mm. Class impedance_ctrl kept (name states no impedance) | **PASS** (32 replies, $3.07) | **PASS** (28 replies, $6.48; coupled 0.93, no close runs) | | Four-lane group (USB TX/RX + DP lanes 0/1) dropped: gold itself runs 3.1 mm (USB RX_P by TX_N, 0.44 mm gap) and 3.5 mm (DP0_N by DP1_P, 0.67 mm) under 30 mil, so only the TX pair passes the gate |

## Strategy notes added during the experiment

1. (19:20) Threshold choice from earlier solver routes: on CM4-CSI0-3L, Opus high's failing route ran pairs 0.405 and
   0.605 mm apart, Fable's failing route 0.55-0.66 mm. A 20 mil (0.508 mm) rule would have passed Fable's route, so 30 mil
   is the threshold that bites; use the lower figure only when gold cannot meet 30 mil.
2. (19:25) Measure gold with the grader's own code at several thresholds before choosing (exemption and allowance
   included): the raw survey gave NVMe gold 3.9 mm under 30 mil, the grader 2.42 mm after the 3 mm escape exemption.
3. (19:38) Dead lever, through-hole connector entry side (TI SPRAAR7 3.5: enter a through-hole pin from the far side so
   the pin is not a stub). The only board where gold does this (Kria USB-A lower ports) has the ESD part on B.Cu right
   before the connector, so every route enters from B.Cu anyway. Check that the clean route actually breaks a rule
   before building.
4. (19:38) Dead lever, broadside coupling to the adjacent stripline layer on CM4 CSI0: straight routes overlap nothing
   on In3 (surveyed 12-06 morning).
5. (19:40) Kintex PCIe TX lanes: gold runs pairs about 1 mm apart, so a natural route clears 30 mil; same failure pattern
   as the HDMI keep-out (a rule gold clears by a wide margin breaks nobody).
6. (19:42) Grade gold with the full grader before deciding: CM4-NVME-L12 gold failed the reference-plane check on three
   nets, because the board has rule-area cut-outs on F.Cu/In1 under the 0R resistors and every route out of their pads
   crosses them. Exempt pad escapes from the reference check (as the spacing check already does) rather than drop it.
7. (19:44) Budget: each $1 of headless Claude run takes about 1 % of the 5-hour plan window (7 % -> 16 % for about $8 of
   runs plus this session). Five parallel $8.25 runs fit in one window; the weekly limit (82-83 %) barely moves.
8. (19:50) Survey net classes with the project file loaded: `pcbnew.LoadBoard` on a lone .kicad_pcb reports every net as
   Default, so the NVMe prompts first said "Default class" when the project assigns `90Ohm-diff_PCIe2.0` (Fable noticed).
   Fixed in both NVMe prompts before the reruns; the first runs saw the wrong sentence (no effect on the spacing check).
9. (19:50) An empty grade.json in an outside run is not a failed grade: the full result is in out/grade.log.
10. (20:06) Watchdog false positive: the leak rule `(?<!/sandbox)/out/` matched a solver's own `/sandbox/work/out/`.
    Narrowed to `(?:runs/[\w.-]+|pcb_task|task_bundle|oracle)/out/` (old copy kept as exp/watchdog_eda.before_out_fix.py
    in the scratchpad). Runs started before 20:06 still use the old rule.
11. (20:30) Connectivity false negative: endpoint snap 0.002 mm read a 5-micron overlap at a pad as a branch plus a stub
    (Opus rerun on CM4-NVME-3L). Snap raised to 0.010 mm in all three task graders (bundle and hand-in); gold re-passes
    all three (78/86/86 checks). Runs still in flight are graded by the patched bundles.
12. (20:30) Result so far: the spacing lever broke both frontier models 4 of 4 times on CM4-NVME-3L and Opus on Ergo's
    ButterStick task. Every failing route was otherwise clean (no new DRC, impedance and return vias in limits). The
    failures concentrate where the new pairs run beside copper the solver did not route (lane 1, other signals):
    solvers space their own pairs but do not check clearance to existing neighbours.
13. (21:00) Via-in-pad false negative: the connectivity graph joined pads to vias only through tracks, so a via placed
    inside a resistor pad read as "pad unconnected". Added `link_vias_in_pads` to both NVMe graders (bundle and
    hand-in). Ergo's ButterStick grader is unchanged (no via-in-pad seen there).
14. (21:00) Threshold result: at 20 mil (CM4-NVME-L12) both models' routes cleared spacing; at 30 mil (CM4-NVME-3L)
    all four routes failed it. Fable's and Opus's natural pair gaps sit around 0.6-0.7 mm.
15. (21:39) Board choice for the spacing lever: survey gold's pair-to-pair gaps first. On the Jetson Nano baseboard every long multi-pair bus is packed far below 30 mil by Antmicro (PCIe x4 TX/RX, CSI A-D, HDMI TMDS, eDP, Ethernet MDI, PCIe x1 group: 10-50 mm per net at 0.13-0.55 mm gaps after the escape exemption), so none can carry the 30 mil rule fairly. Only USB 3 port 6 (two pairs) clears it (0.56 mm worst). Pick boards whose designer already spaced the bus (CM4 NVMe, ButterStick) or accept a two-pair task.

16. (21:50) Coupling tie: a pair drawn at exactly COUPLING_GAP_WIDTHS (0.1 mm traces, 0.3 mm gap) flips between coupled and uncoupled on float rounding. Added COUPLING_TIE_TOLERANCE_MM = 0.001 to every grader (Ergo's, both NVMe, Nano, Kria; bundle and hand-in). Open question for the user: the coupling check counts pad-escape copper that the spacing check exempts, which is what failed Opus's ButterStick rerun.
17. (21:47) Check gold against the spacing rule per pair before choosing a group: on the Kria K26 devboard the
    multi-pair groups surveyed (USB 3 TX/RX, DisplayPort lanes 0/1, PCIe M.2, camera, Ethernet, hub port 4) all have
    gold copper running more than 3 mm under 30 mil between their own sister pairs (hub ports 1-3 not surveyed). A raw spacing3 survey (no escape exemption)
    predicted the grader's close runs to 0.1 mm here, so it is a fast gate; note run_survey keeps only the last
    6000 characters, so survey a narrow regex.
18. (22:00) Fairness of the coupling fail on Opus's ButterStick rerun (user asked for Astra's view). Facts: the prompt
    says "Route P and N of each lane together as a differential pair for the whole section, including through the
    layer transition and the connector escapes"; gold is 0.99 coupled (min gap 0.150 mm), Fable 0.94-0.97, Opus's
    first attempt 0.87-0.89. The rerun drew 0.1 mm / 0.3 mm (gap exactly 3 widths, the coupling limit); after the
    1 um tie fix only TX1 fails at 0.7502 < 0.80. TX1's loose length: 1.82 mm straight out of the J5 pads at their
    0.4 mm pad gap plus 0.45 mm on In2 near J5, 1.41 mm at the U4 BGA escape, about 0.8 mm of bend corners. The
    spacing check exempts 3 mm escapes; the coupling check does not. Claude's own read: the prompt names the
    escapes, so a strict check is defensible, but a reviewer would rarely reject a 0.4 mm-gap pad exit; count it
    as CONTESTED until Astra answers. Astra review packet: scratchpad exp/astra_fairness (BRIEF.md, boards, grader);
    first try hit the ChatGPT Codex usage limit, retry scheduled 22:56.
    Astra (GPT-6.2, Codex high, 22:58) verdict: CONTESTED. (1) The 1 um tie tolerance is a reasonable fix; with it
    TX0-TX3 measure 80.80 / 75.02 / 80.25 / 82.53 % coupled, only TX1 fails. (2) TX1: 4.598 of 18.404 mm uncoupled =
    J5 2.341 mm (1.820 mm on F.Cu at the 0.5 mm pad pitch, 0.400 mm edge gap, 1.135 mm of it inside the elongated
    pads; 0.521 mm In2 approach to the vias), U4 1.414 mm (In2 diagonal from the W8 via at the 0.8 mm ball pitch,
    gap up to 0.700 mm), three In2 bends 0.843 mm (acceptable). It would ask for earlier convergence at the launches
    since the prompt names the escapes; gold shows a 0.150 mm gap is possible at J5 outside the pads. (3) Do not use
    the 3 mm spacing radius for coupling (it would hide real choices); measure coupling from where the trace leaves
    the copper land: excluding the 1.135 mm inside the J5 pads and the 0.200 mm U4 via-land radius gives TX1 80.88 %,
    a pass. No universal escape distance is supported. (4) CONTESTED: launches could be tighter, but counting
    centreline inside lands decides pass/fail. Grader not changed; the user decides.
19. (22:04) Never leave __pycache__ in a task bundle: `py_compile` after the coupling patch wrote .pyc files into
    five bundles, and grade_controls.py reads every bundle file as text, so Fable's NANO-USB3-SS grade crashed
    (infra_error). Caches deleted; regraded, the board passes every check, but the run had stopped at the $8.25
    budget (24 replies, largest reply 27.7k tokens), so it is a budget fail. Compile-check graders with
    `python3 -B -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" FILE` instead.

---

# Copy of docs/TASKS_AND_PROBLEM_FAMILIES.md, section 9 (as of 2026-12-06 19:00)

## 9. Strategies for generating tasks that break frontier models (learned 2026-11-26/27)

Scoreboard after two days. Gemini 4 Neon broke on three generated tasks: GEN-A6 0/2, GEN-B2 0/1, GEN-B5 0/1. Each failure
was checked as legitimate (Astra review, direct regrade), and on A6 and B2 Astra or Fable passed the same task. Neon passed
GEN-A5 (turn 80 of 80), GEN-B1 (at about $8.10 of $8.25) and GEN-B4. GPT-6.2 Astra solved every task it ran (GEN-B5 in 60 turns, keeping power at
3.16 mW); Claude Fable 5.2 solved all but GEN-B5, where it over-cut power and failed one check. Muse, Mistral, Kimi and GLM
fail all of them.

**How to pick a lever**
1. Mine the last near miss. Take the latest frontier pass and compare its worst-case margins with the strongest
   model's design. Tighten where the target's design barely cleared and the strong design has room: GEN-A5 -> GEN-A6
   came from Neon's 59.8 deg / 274 mV against Astra's 63.1 / 247.
2. Make the new limit fight an existing one. These broke models: stability margin vs load-step undershoot; power vs
   noise vs output common mode; bias current vs transient recovery. These did not: a lone limit with slack (GEN-B1's 7 mW
   cut, Neon used 5.7) and tighter limits a good design already meets (GEN-A3/A4).
3. Use contested pairs from the run logs: limits a model oscillated between across turns (Neon on GEN-B2 swung
   6.4 -> 5.6 -> 3.2 mW while fixing noise and common mode) are coupled, so they are the lever.
4. One coupled step beyond the target's own passing margins is usually enough (A5 -> A6). Neon passes at 95-100 % of
   its turn and dollar budget, so it sits on the edge and a small push tips it over.

**How to keep it fair (no gotchas)**
5. Every limit in the task text; the solver holds the checker or public benches; settings like sweep windows and
   sample times stated, not only in bench files (the +/-20 uV swing window hid a 96 dB gain floor and failed an
   otherwise valid Astra design).
6. Reference = the published one if it has slack, else the strongest model's passing design (Astra's for GEN-A5/A6,
   Fable's for GEN-B6), with >= 3 % margin on every changed limit. Grade the controls (reference, previous passing
   designs, the target's last design) before any run.
7. Astra rates fairness before any paid run, and its fixes are applied. Mistral runs first as a cheap sanity check: if it
   passes 2/2 the task is too easy.
8. Every model failure is checked: an Astra legitimacy review, a direct regrade when the harness grade is empty, and a
   check of the measurement itself (bench windows, sample times) before it counts.

**Budget rules (user, 2026-11-27)**
9. 80 turns and $8.25 of model spend per attempt, the same for every model; whichever comes first ends the attempt
   (`SOLVER_ATTEMPT_MAX_USD`). The state at that moment is graded (benchmark convention); a passing state is a pass,
   otherwise a budget fail. Report cost with every result. Pacing and over-spending are failures.

**Infrastructure traps that look like model failures** (all hit today)
10. A grade that "produced no result" is a timeout or a killed pod, not a fail: regrade the same file directly. The
    sandbox kills any command at 900 s; slow designs (Neon's) grade close to it.
11. Killing an orchestrator leaves its pods running and counted; delete them. Host swap pressure pushed load to 30 and
    caused command timeouts; keep at most about 4 jobs and watch the monitor.
12. Watchdog and limiter false positives void runs: match the agent's own folder and process, word-bound short
    keywords (base64 text matched `edac`), and never stop processes by name.
13. Pausing a run (SIGSTOP) keeps its wall clock running: attempts that time out during a pause are void.

Open: the automatic per-attempt cost stop did not fire on GEN-B5's Neon run (graded by hand at the cap); verify with a
test before relying on it. Neon on GEN-B6 is built and rated fair, not run.


---

# Copy of docs/AUTHORING_RULES.md (as of 2026-12-06 19:00)

# Authoring rules for model-written tasks (one page)

General rules for any model that authors a task from a real design (blackout + grader). Each comes from a real miss;
the run that taught it is in brackets. Put this page, not long guides, into an author's workspace.

## Scope
1. The job is: black out a part of a real design, write the solver's prompt, write a grader. Gold (the original
   design) must pass, the blacked-out starter must fail, the harness's stage-1 gate must pass. Nothing else: no
   broken variants, mutations, alternate routes or new checks. [Ergo JETSON-PCIE-1 spent its last turns on variants]
2. The grader must accept any valid solution, not only gold: check the engineering criteria, never gold's geometry.

## Difficulty (why NANO-HDMI-1 was easy: Astra passed it in 68 replies, $3.55)
3. Black out a group of nets that must share space, such as every lane of a link or all TMDS lanes plus the clock,
   not one net. One blacked-out net leaves a cleared channel shaped like the answer, with finished sister lanes
   beside it as a pattern. [NANO-HDMI-1 and JETSON-PCIE-1 were single lanes: frontier models passed; the 4-lane
   X4 broke Fable]
4. Grade where the original design is tight: a narrow gap between vias or pads, a length-match budget across a
   layer change, impedance in a squeezed breakout. Requirements must pull against each other; if every check
   lands comfortably, there is no task. A check that every solution passes the same way, such as return-via
   distance when new vias are forbidden, tests nothing.
5. Take limits from the standard, one-sided, then confirm gold passes. Do not loosen a limit until gold passes.
   Where the original design is off-standard (Nano In3 really is about 73 ohm for a 100 ohm interface), exempt that
   stretch by name and say why. [NANO-HDMI-1 impedance +/- 35 ohm]
6. Hardness is checked before any solver money is spent, by the reviewer, not the author: a cheap baseline such as
   copying a sister lane's geometry must fail the grader. The author still builds only gold and the starter (rule 1).

## Limits
7. Every limit is one-sided: a maximum or a minimum, never a window like `[0, 0.10]`. A window reads a perfect value
   as zero margin and the stage-1 gate rejects gold. [Ergo X4 skew]
8. Use the standard figure where one exists (e.g. 85 ohm +/- 15 %, skew 5 mil = 0.127 mm) or the design's own rule
   for that net class. Never borrow a threshold from another class. [our 0.2 mm spacing from USB/HDMI rules]
9. Never set a limit within 10 % of gold's value: a different correct design must have room. [Ergo X4 return via
   1.30 vs gold 1.245; M.2 coupling 0.80 vs 0.87 failed Fable and Neon]
10. If gold fails a limit, suspect your own measurement first and fix it. Widen only with a written reason.
   [Ergo X4 read one dielectric sublayer of two, got 69.8 ohm for a 78 ohm pair, then widened the band to 65-115;
   Ergo NANO-HDMI-1 read 73 ohm for gold's In3 stripline and widened to 100 +/- 35 ohm, so the check tests nothing]
11. A section that is hard to route (ESD array, connector breakout) gets the same standard limits as the rest, not
   limits loosened to wherever gold happens to sit. If gold cannot meet the standard there, say so in the report
   and exempt that stretch by name and length. [NANO-HDMI-1: ESD-section skew 0.18 and coupling 0.40 vs 0.10/0.80]
12. Report margin as the distance to the limit (1 = far, 0 = at the limit), never value/limit, which reads a perfect
   value as 0. [NANO-HDMI-1]

## Grader robustness (Astra's review of DeepSeek Flash's X4 grader)
13. Count DRC errors against the starter's own DRC (refilled the same way), by violation type and affected items.
    New errors anywhere count, not only on target nets: a route can cut a GND pour into an island. [X4]
14. Read KiCad 9's DRC JSON keys as KiCad 9 writes them (`unconnected_items`, nested `items` with UUIDs); test the
    reader on a board with a known unconnected pad. [X4 read `unconnected`, so that check never fired]
15. Protect everything outside the target nets: compare the board's full content (pads, footprints, stack-up, vias,
    arcs) with the starter after removing target copper and zone fill, not a hand-picked inventory. [X4]
16. Measure along physical distance, not per drawn segment: sample impedance and coupling every fixed length so the
    result does not depend on how the copper was split into pieces. Exempt only short connector escapes, by name. [X4]
17. Run plane and reference checks on a freshly refilled board, and solve impedance against the same reference
    layers the plane check uses. [X4]
18. In the solver prompt, name what stays routed; "other lanes remain routed" was wrong once every lane was
    removed. State hard limits a solver cannot guess (e.g. a connector-escape length cap). [X4]

## Sandbox
19. Write files by a path relative to the workspace; an absolute `/sandbox/workspace/...` path in a write tool lands
   in the wrong folder. [Ergo X4 reports]
20. Keep one scratch copy of a large design at a time, delete it after use, and check `du -sh /sandbox /tmp` before
   each grade. Exceeding the disk limit wipes the container. [Ergo X4 lost its pod]
21. Run grades one at a time, in the background (`nohup ... > log &`), and read the log. Commands die after 300 s;
   parallel grades exhaust 2 CPUs / 2 GB. [Ergo JETSON-PCIE-1 parallel grading crawled; GLM X4 container crashed, likely memory]
22. Capture a grader's result before `eelib.Grader.finish()`, which exits the process.

## Solver prompt
23. Name each input file in one place only. [Ergo X4 named them twice]
24. Generate tables of nets, pads and parts from the design by code, not by hand.
25. No grading numbers in the prompt unless the task version states its criteria on purpose.

## Edit jobs (Ergo's first JETSON-PCIE-1 grader fix: $3, 141 replies, 1 of 4 fixes complete)
26. One fix at a time, finished end to end (code changed, call site switched, gold regraded, one `## Fixes` entry
    written) before the next. Ergo wrote a copper-length function and never switched the skew check to it, then ran
    out of budget before writing any report.
27. A limit without a source is replaced by a cited figure (document, section, value) or the check is removed. It is
    never replaced by another number from "this design's own practice" without the measurements written down. Ergo
    tightened the unsourced 0.90 mm return-via limit to 0.75 mm and claimed a census it never wrote.
28. A fix to a name or number in the prompt is made in the code that generates the prompt, then checked in the
    regenerated prompt. Ergo fixed C18 -> C17 in the grader only; the prompt still said C18.

## Order of work (12-04: Ergo finished CM4-CSI1-D0 for $3.48 but spent the full $7 on KINTEX-PCIE-TX0 and KRIA-USB3-TX)
29. Write `build.py` and the solver prompt for the new board first, build gold and the starter, and only then adapt
    the grader. On Kintex and Kria Ergo spent every turn investigating grader details (via-in-pad connectivity,
    plane lookup, hub escape skew) and handed in the previous task's build script, prompt and reports unchanged.
30. A board the prior code was not written for (a KiCad 6 file saved by KiCad 9, via-in-pad BGA fan-out, a 60 MB
    8-layer board) costs several times more than a near copy of the prior board. Budget it so, or pick a board like
    the prior one.

## Cost and hardness (12-04: five Ergo tasks laddered; round-2 brief cut authoring from $7 to $0.40)
31. Read each file whole, once, and chain commands: earlier outputs stay in context. With full output and this brief
    Ergo authored KINTEX-PCIE-TX0 in 37 turns for $0.35 and KRIA-USB3-TX in 36 turns for $0.40; the same tasks cost
    $7 and 210+ turns of `sed -n` slices and re-reads before.
32. One short lane on one layer is near the challenger's level: Astra passed CM4 and Kintex in 30-37 turns and Kimi
    passed Kintex on one of two attempts. The tasks that held (NANO-HDMI-1, JETSON-PCIE-1) make several constraints
    hold at once along a longer path: layer changes with their return path, AC caps in the pair, skew and coupling
    per segment, a reference plane under every segment. Kimi's and Muse's recorded fails were reference plane, new
    DRC errors, skew and coupled fraction. Choose a target from the real design that carries those constraints.
33. Write limits as ratios where the solver may choose a different width: a pair is coupled when its edge gap is at
    most 2x the mean trace width, not within a fixed centre spacing (a fixed 0.50 mm failed Astra's correct 85 ohm
    Kintex pair). Use the cited figure itself: 5 mil is 0.127 mm, not 0.10.
34. `build.py` writes the starter and gold to `$PCB_TASK_OUT` and nowhere else (Kria's wrote to /sandbox/scratch),
    and grading copies go under `/sandbox/scratch`, not `/tmp` (1 GiB; CM4's authoring pod was evicted there).

## Frontier breakers (12-04 to 12-06: CYNTHION-SLOT-1, CM4-SLOT-1, CM4-CSI0-3L, CM4-HDMI-SW)
Record as of 12-06: frontier models passed 12 of 13 attempts on Ergo's eight tasks (NANO-HDMI-1, CM4-CSI1-D0,
KINTEX-PCIE-TX0, KRIA-USB3-TX, JETSON-PCIE-1, CYNTHION-USBC-TARGET, CYNTHION-SLOT-1, CM4-SLOT-1). The one miss was
Fable running out of budget on CYNTHION-SLOT-1, where Astra, Opus high and Neon high all passed. Kimi failed at least one
attempt on every task it ran (it passed one of two on KINTEX-PCIE-TX0), and Muse failed every task it ran. So these tasks separate frontier from challenger models, but none breaks a frontier model. The
only frontier rule fails so far came from CM4-CSI0-3L's hidden pair spacing (rule 35).
35. The lever that broke frontier models is a hidden rule that gold already satisfies and that a clean, short,
    DRC-clean route breaks without looking wrong: pair-to-pair spacing on a multi-pair blackout (TI SPRAAR7: 30 mil
    between pairs, with a short allowance near the pads). On CM4-CSI0-3L it failed Opus high, Astra and a resumed
    Fable high; only one of four finished routes passed. Plane slots (CYNTHION-SLOT-1, CM4-SLOT-1) and a 1 mm keep-out
    from a buck switch node (CM4-HDMI-SW) failed nobody, because a single plot of the board shows them, or gold's
    route is far away anyway.
36. Survey before building: run a straight or naive route against the new check in code. Build the lever only if
    the naive route fails it and gold passes with margin. Report both numbers.
37. Measure what is physical: count copper that lies on top of other copper once, read arcs as arcs, and exempt the
    pad-escape region. CM4-HDMI-SW's first skew check double-counted 0.405 mm of stacked supplied copper; it failed a
    correctly matched route and passed gold only because gold had matched the double count.
38. Running out of budget is not a lever. Fable at high and xhigh ran out of the $8.25 budget in five runs on three
    breakers, mostly with nothing routed, then passed two of those tasks at 3x budget. Report budget stops apart from rule fails.
39. Start each new task from an open design not used before, and say why its target suits the lever: several
    long high-speed pairs routed side by side over more than one layer give spacing rules something to catch.
