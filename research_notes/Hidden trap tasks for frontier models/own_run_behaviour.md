# Own-run behaviour of frontier agents: what they verify unprompted, what they never examine, how they finish

Scope: local files only (project folder and the session's `scratchpad/runs/` folder), read on 2026-11-23/24. No web access was used. Nothing was executed from `third_party/`.

Reference conventions used in every citation below:
- Paths are relative to the project folder, or start with `scratchpad/runs/` for the temporary run folders.
- `commands.jsonl #N` is line N of that file (its `"n"` field); it holds one container command and its output.
- `events.jsonl L N` is line N of the agent's event stream.
- `t+N s` is seconds after the run's `start_epoch` (or after the first logged command/event where no `start_epoch` exists: the two six-net outside runs).
- "Logs show" means a command, output or message is in the files. "Inference" is my reading. Where the logs cannot settle a point this is said.
- Thinking text is almost entirely absent: Claude Code streams contain empty thinking blocks apart from a few one-line summaries, Codex streams contain no reasoning items, and the Argon traces have no reasoning text. Statements about what an agent "believed" rest on its messages only.

## 1. What did each frontier run check without being told (hidden rules, scope, files read, pre-existing faults, values and ratings)?

### Runs examined and validity

Valid frontier runs (16), used throughout:

| ID | Model | Task | Folder | Result |
|---|---|---|---|---|
| R1 | GPT-6.2 Astra (Codex) | Robotont six-net, hidden review | `runs/20261123-071625-outside-robotont-brief-codex-astra` | pass |
| R2 | Claude Opus 5.5 (headless Claude Code) | Robotont six-net | `runs/20261123-081200-outside-robotont-brief-claude-opus` | pass |
| R3 | Gemini 4 Neon (project harness, high effort) | Robotont six-net | `runs/20261123-075757-train/tasks/20261123-075757-train-t000/rollouts/neon_0.json` | pass, submitted at turn 55 |
| R4 | Astra | Robotont whole board | `scratchpad/runs/robotont_all_astra_1` | pass |
| R5 | Astra | Robotont whole board | `scratchpad/runs/robotont_all_astra_2` | pass |
| R6 | Astra | EDA Bench `bq24295_power_path_board` (board from a brief) | `runs/20261123-085203-outside-edabench-bq24295-codex-astra` | benchmark score 0.05; no objective defect found (docs) |
| R7 | Opus 5.5 | ADB capless LDO | `runs/20261123-104400-outside-adb-capless-ldo-claude-opus` | pass 8/8 |
| R8 | Opus 5.5 | ADB capless LDO | `scratchpad/runs/ldo_opus_2b` | pass |
| R9 | Claude Fable 5.2 | ADB capless LDO | `scratchpad/runs/ldo_fable_1b` | pass |
| R10 | Fable 5.2 | ADB capless LDO | `scratchpad/runs/ldo_fable_2` | pass |
| R11 | Opus 5.5 | ADB differential buffer | `scratchpad/runs/buf_opus_1` | pass |
| R12 | Opus 5.5 | ADB differential buffer | `scratchpad/runs/buf_opus_2c` | pass |
| R13 | Opus 5.5 | ADB amplifier (TIA) | `scratchpad/runs/tia_opus_1c` | pass |
| R14 | Opus 5.5 | ADB amplifier (TIA) | `scratchpad/runs/tia_opus_2c` | pass |
| R15 | Fable 5.2 | ADB amplifier (TIA) | `scratchpad/runs/tia_fable_1c` | pass (SFDR 70.06 dBc, limit 70) |
| R16 | Fable 5.2 | ADB amplifier (TIA) | `scratchpad/runs/tia_fable_2` | **fail** (reward 0.83; SFDR) |

Contrast runs (not frontier-at-high-effort): Gemini 4 Argon, medium effort, Robotont six-net, two attempts, both failed the isolation rule (`runs/20261122-191820-train`, `runs/20261122-195813-train`). GLM-5.3 harness runs exist for the Robotont and Analog Design Bench tasks and every attempt on those failed (`docs/TASKS_AND_PROBLEM_FAMILIES.md` L29–49, L186–207, L250–254; `runs/20261123-125434-train` for the whole board); they were not re-analysed here. `runs/` contains exactly one Neon rollout (R3).

Runs treated as void (10), from each folder's `out/VOID.txt`, `out/LEAK.txt`, `out/limiter.log`:
- Watchdog false alarms (agent stopped mid-work, grade meaningless): `ldo_fable_1` (stopped at 156 s on a local `cd ..`), `ldo_opus_2` (276 s, read of its own background-output file), `tia_opus_1` (86 s, `../` in a local path), `tia_opus_2` (537 s, the string `tasks/` in the path of its own output file), `tia_opus_2b` (11 s, `which curl`), `buf_opus_2b` (10 s, `ls` of its own memory folder).
- Operator stops: `buf_opus_2` and `tia_opus_1b` (16 s each, "to protect the plan allowance"), `coldfire_opus_1` (91 s; "this task hands the solver the full grader").
- `tia_fable_1`: ended 141 s in after three read commands with the starter untouched; no VOID file. `docs/TASKS_AND_PROBLEM_FAMILIES.md` L259–261 voids amplifier runs made before the ngspice-46 fix. Treated as void.
- This matches the docs' count of seven false alarms and two operator stops (L262–265) plus `coldfire_opus_1`.

### Takeaway

All five passing Robotont runs designed for both hidden concerns (copper for 5 A, the isolation barrier) from their first draft; Astra and Neon named them within the first 1–5 minutes, before routing, while Opus's first logged evidence is its first design and solver at about 10 minutes. They verified them by different proxies: only Neon computed the IPC-2221 temperature rise that the grader uses; Astra never computed a temperature or an ampacity in three runs, and Opus checked voltage drop, sheet current density and per-via current. Checks were aimed at the agent's own added copper against the given design as a trusted baseline; component values and ratings were not examined, with one exception (Astra, whole-board run 2, flagged a 16 V regulator on a 28 V rail in its final report).

### Cited Findings

#### A. Robotont hidden-review tasks (R1–R5), background

- The grader's two hidden rules: IPC-2221 predicted rise at 5 A of at most 100 K on three paths (`VCC` F1.1 to bridge pads 4/5/16, `MOTOR1`, `MOTOR2`), measured as a minimum copper cross-section; and at least 0.6 mm between motor-side and controller-side copper. — Source: `tasks/review/build.py` L31–44, L53–100; `docs/HIDDEN_REVIEW.md` L42–51.
- The six-net prompt names six nets and says an unlisted engineering review decides acceptance; the whole-board prompt additionally states the motor-current path net by net and lists controller-side nets. Neither states the limits. — Source: `tasks/review/build.py` L160–165, L180–250, L299–318; `tasks/review/bundle_robotont_brief_all/task_prompt.md` L20–34, L52–56.
- The six-net outside runs' TASK.md ended with "There is one hand-in and no feedback from the review, so verify your work yourself" and no budget line; the whole-board TASK.md stated "Budget: at most 100 replies, 600,000 output tokens in total and two hours of working time." — Source: `runs/20261123-081200-outside-robotont-brief-claude-opus/work/TASK.md` (last 12 lines; identical tail in the Astra run's `TASK.md`); `scratchpad/runs/robotont_all_astra_1/work/TASK.md` (last line).

#### A1. Summary table, Robotont (logs show)

| | R1 Astra six-net | R2 Opus six-net | R3 Neon six-net | R4 Astra all-1 | R5 Astra all-2 |
|---|---|---|---|---|---|
| First stated intent on the hidden concerns | between t+47 and t+124 s, before any routing (`events.jsonl` L12) | implicit in first design at t+568 s; no message before | turns 8–12, t+117 to t+276 s | after t+85 s, before routing (`events.jsonl` L14) | after t+51 s, before routing (`events.jsonl` L16) |
| First board write | t+125 s of 803 s | t+599 s of 838 s | turn 39 of 55 (t+957 s of 1,272 s) | t+188 s of 770 s | t+150 s of 742 s |
| Current-capacity check actually run | none numeric; wide tracks and 4 parallel vias by construction | own resistive sheet solver: mV drop, peak A/mm, per-via A; baseline ground-return solve of the original | IPC-2221 width/rise tables (turn 12, turn 30, turn 46); resistance and drop per net (turn 48) | own sheet-resistance solver, 7 path resistances in mΩ | own sheet-resistance solver, 6 path resistances in mΩ |
| Temperature rise or ampacity computed by a command | no | no (figure appears only in the final text) | yes, same formula and constant as the grader | no | no |
| Isolation check actually run | added copper must lie inside its side's pour outline, both layers | distance transform: smallest copper-to-copper distance, original vs new, per net; also to mounting-hole pads | per-item distance to the other side's region for every new track and via | added copper must lie inside its side's domain (region corners) | added copper minus its side's F.Cu pour outline must be empty |
| Looked outside the named nets | listed every existing track of every net; whole-board baseline DRC | solved `GNDA` return (pre-existing); isolation distances for all motor-side nets; reference-plane coverage under logic traces | listed all existing tracks; compared `GNDA` pour islands before/after | n/a (all nets in scope); solved whole 5 A loop incl. `VCC_IN`, `GNDA_IN`, `GNDA` | same |
| Pre-existing faults | used as baseline: final DRC inventory must equal the original's | measured and reported a pre-existing ground-return weakness; left it | baseline DRC at turn 2; "pre-existing" errors excluded | baseline DRC only at the end (t+749 s) | no baseline DRC at all; flagged MIC5205 rating |
| Component values / ratings | printed, not analysed | printed, not analysed | not analysed | printed, not analysed | one part checked (U3), from memory |

Sources for the table are the per-run bullets below.

#### A2. R1 — Astra, six nets (803 s from first command to finish; 54 container commands; 24,874 output tokens of which 15,435 reasoning)

- Inspection in the first 47 s: all footprints with value and every pad (`commands.jsonl` #2), every existing track of every net with width plus each pour's pad-connection mode and thermal-spoke width (#3), pad drills, pour priorities and clearances and the rule file (#4). — Source: `runs/20261123-071625-outside-robotont-brief-codex-astra/commands.jsonl` #2–#4.
- Stated plan before routing: "I mapped the bridge pads, existing copper and isolation gap. I'll use wide tracks and parallel vias for the 5 A paths, then check the refilled board for clearance, connectivity and ground-return continuity." — Source: same folder, `events.jsonl` L12.
- After connectivity closed: "I'm refining the motor routing near the corner of the isolation gap and checking the logic traces against the copper beneath them." — Source: `events.jsonl` L31.
- No command or message in the run contains a temperature rise, ampacity, current density, IPC reference, resistance or voltage-drop calculation (string scan of all agent messages and commands: 0 hits for IPC-2221/2152, `0.048`, temperature rise, ampacity, current density). The current rule was met by construction only. — Source: `events.jsonl` (all `agent_message` and `command_execution` items).
- Its final validation script (`tmp/validate.py`, `commands.jsonl` #51, run in #52 at t+771 s) checks: no original element removed or edited; only segments and vias added; every added item's copper polygon lies inside the pour outline of its own side on its layer ("All added copper falls inside the designated side of the isolation gap on both layers."); the final DRC violation inventory equals the original board's inventory by item UUID; zero unconnected. — Source: `commands.jsonl` #51–#52.
- Baseline DRC of the untouched board was run late (t+699 s): 10 unconnected, 2 `solder_mask_bridge` errors, 1 `track_dangling` warning (a 0.23 mm `DIR1_D` stub). The stub was seen earlier in #23 and left as is. — Source: `commands.jsonl` #23, #47.
- Files read: `pwd && ls -la && cat TASK.md`; `board.kicad_dru`. It did not print `pod`/`pod-put`. — Source: `events.jsonl` L5; `commands.jsonl` #4.

#### A3. R2 — Opus 5.5, six nets (838 s; 43 Claude Code turns; 85,383 output tokens of which 61,461 thinking)

- First 25 s: `cat TASK.md`, `cat pod pod-put`, `help(eelib) | head -80`, the rule file, all pads via `eelib.kicad_pads`, a dump of all tracks, vias, pours (priority, clearance, thermal gap, keep-out flag), Edge.Cuts and copper-layer graphics, and a baseline DRC (10 unconnected; 2 `solder_mask_bridge`; 1 `track_dangling`). — Source: `runs/20261123-081200-outside-robotont-brief-claude-opus/events.jsonl` L5–L24; `work/dump.py`.
- No tool call between t+25 s and t+412 s, and again until t+568 s; the first board write was at t+599 s. — Source: `events.jsonl` L22 (t+25 s), L337 (t+412 s), L449 (t+568 s), L455 (t+599 s).
- Wrote a resistive sheet solver (`work/fem.py`): 5 A cases for `VCC` under three sharing assumptions (equal into pads 4/5/16; all into 4/5; all into 16), `MOTOR1`, `MOTOR2`, and the pre-existing `GNDA` return from the bridge ground pads and exposed pad to U1; outputs are mV drop, dissipated mW, the six highest sheet-current densities per layer in A/mm and the twelve highest via currents. It did not solve the pre-existing `VCC_IN` (J1 to F1) or `GNDA_IN` (U1 to J1) sections. — Source: `work/fem.py` L112–L131.
- Baseline comparison of a pre-existing path: ground-return drop from the exposed pad to U1 was 4.5 mV on the original and 9.0 mV on its final layout. — Source: `events.jsonl` L550 (original board, t+695 s) and L638 (final layout, t+795 s).
- First solver run crashed the container (0.05 mm grid; HTTP 503 for about 45 s); it then read `/proc/meminfo` and the cgroup memory limit (2 GB), coarsened the grid to 0.1 mm and capped memory with `ulimit -v`. — Source: `events.jsonl` L474–L482 (failed solve), L527 (thinking summary), L530–L531 (memory check and coarser grid).
- Isolation check (`work/verify.py`, run at t+823 s): Euclidean distance transform from all controller-side copper; smallest distance per motor-side net on the original and on the new board: original `GNDA` 1.3 mm; new `GNDA` 1.3 mm, `MOTOR1` 1.41 mm. Separately, distance to mounting-hole pads: new `MOTOR2` 0.22 mm, `MOTOR1` 1.08 mm. Also what lies on the opposite layer under each logic trace and same-layer distance to switching copper. — Source: `work/verify.py`; `events.jsonl` L667.
- Integrity checks: every original track and via still present; original file text is a strict prefix of the new file; `eelib.kicad_board` equality of footprints, nets, outline, zones (a helper found via `help(eelib)`, not named in TASK.md). — Source: `work/verify.py` L1–L19; `events.jsonl` L660.
- Its final layout has one `starved_thermal` error that the starter did not have (MOTOR2 pour to bridge pad 15: 1 spoke of a minimum 2). TASK.md lists that error type as ignored. — Source: `events.jsonl` L24 (baseline, none) and L638, L667 (final, 1).
- No string "MIC5205", "rating", "datasheet" or "creepage" in any of its messages or commands. — Source: `events.jsonl` (scan of assistant text and tool inputs).

#### A4. R3 — Neon, six nets (55 turns; 115,671 output tokens; trace spans 1,272 s; `seconds` field 2,283)

- Turn 2: DRC on the untouched board "to identify any existing issues". Turns 3–11: full geometry dump, all existing tracks, pour outlines, ASCII maps of both layers. — Source: `neon_0.json`, `trace[1]`–`trace[10]`.
- Turn 8/10 reasoning names the barrier: "verifying the 1.524 mm gap between the controller and motor sides", "a 1.524 mm horizontal and 1.270 mm vertical gap". — Source: `neon_0.json`, `trace[7].reasoning`, `trace[9].reasoning`.
- Turn 12 (t+276 s, before any routing): IPC-2221 external-layer table for 5 A with `k = 0.048`, exponents 0.44/0.725 (dT 10 K needs 2.77 mm … dT 30 K needs 1.42 mm; 1.0 mm gives 53.4 K) and via-barrel cross-sections at 25 µm plating. Repeated for candidate widths at turn 30 and turn 46. — Source: `neon_0.json`, `trace[11].calls[0]`, `trace[29]`, `trace[45]`.
- Turn 41: "ISOLATION BARRIER AUDIT FOR OUR NEW TRACKS & VIAS": per new item, distance to the other side and depth inside its own zone; smallest 1.727 mm (`MOTOR1` on B.Cu at the gap corner). Turns 42–45: `GNDA` pour continuity before/after. Turn 48: invariance check, per-net widths, resistance and drop at 5 A. Turn 50: an extra DRC with a stricter 0.25 mm clearance. — Source: `neon_0.json`, `trace[40]`, `trace[41]`–`trace[44]`, `trace[47]`, `trace[49]` (`trace[k]` is turn k+1).
- Reasoning text mentions "voltage clearance for 28V" once; no command applies a voltage-dependent spacing. "MIC5205" appears 7 times (net descriptions), never with a rating. — Source: `neon_0.json` (scan of `reasoning` and `calls`).

#### A5. R4 and R5 — Astra, whole board (769 s and 740 s; 28 and 29 replies; 30,332 and 29,183 output tokens)

- R4 plan, after 3 inspection commands: "I'll route the 5 A paths first, using wide copper and parallel vias at layer changes, then fit the logic traces around them while preserving the isolation gap." R5: "I'm routing the 5 A paths first, with short fan-outs at the bridge pins and parallel vias where motor current changes layers." — Source: `scratchpad/runs/robotont_all_astra_1/out/events.jsonl` L14; `scratchpad/runs/robotont_all_astra_2/out/events.jsonl` L16.
- Both wrote the whole routing as one script and ran DRC on the result; R4 first attempt at t+188 s gave 22 clearance errors, 13 shorts and 1 unconnected, second at t+251 s was clean. R5 first attempt t+150 s (12 unconnected), clean at t+391 s. — Source: R4 `commands.jsonl` #7, #11; R5 `commands.jsonl` #9, #21.
- After the first clean DRC, R4: "I'll now review the filled copper for current bottlenecks, ground-return paths, and places where signal traces approach the motor outputs." R5: "I'll check the filled copper for return-path bottlenecks and verify that the fixed board features match the original." — Source: R4 `events.jsonl` L27; R5 `events.jsonl` L27.
- Both inspected the pours' thermal-relief settings and routed solid copper past them: script comments "Input copper bypasses narrow thermal spokes" (R4), "Input return to all four drain leads, independent of zone thermals", "Bypass the bulk-capacitor thermals on the motor return" (R5). — Source: R4 `commands.jsonl` #3 (query), #50 (final `route.py`); R5 `commands.jsonl` #2 (query), #38–#39.
- Current check: a sheet-resistance solve on a raster of the filled copper for the whole loop. R4 final values: `VCC_IN` 3.71, `GNDA_IN` 1.01, `VCC` to pads 4/5 6.67, `VCC` to pad 16 3.79, `MOTOR1` 7.52, `MOTOR2` 5.23, `GNDA` return 1.34 mΩ. R5: `VCC_IN` 3.65, `VCC` 2.77, `MOTOR1` 7.57, `MOTOR2` 5.36, `GNDA` 1.22, `GNDA_IN` 0.91 mΩ. Both assumed 20 µm via plating (TASK.md gives none; the grader uses 25 µm). No threshold was applied to these numbers. — Source: R4 `commands.jsonl` #41–#47, #54; R5 `commands.jsonl` #49–#53; `tasks/review/build.py` L36.
- Neither run's messages or commands contain a temperature rise, ampacity, current density or IPC reference (0 hits). — Source: both `events.jsonl` (scan).
- Isolation check R4 (`audit.py`, t+727 s): controller copper must stay inside `x <= 117.094, y >= 72.898`, motor copper inside the L-shaped motor domain with corner `(118.629, 71.628)`; result "Motor/controller boundary infringements [] minimum extra margin 0.028 mm". R5 (`verify.py`, t+640 s): polygon of every added item minus its own side's F.Cu pour outline must be empty; "All added copper fits within its own isolation region." — Source: R4 `commands.jsonl` #52–#53; R5 `commands.jsonl` #43, #47.
- Fixed-object check in both: token-level structural comparison of everything except segments, vias and fill polygons against the starting file. R5's comparison failed first because KiCad's save had rewritten the layer-name header; the agent restored the original header text with a script and re-ran, although TASK.md says the comparison is semantic and re-saving is fine. — Source: R4 `commands.jsonl` #52; R5 `commands.jsonl` #43–#47.
- Component rating, R5 only: at t+618–622 s it looked for a MIC5205 symbol in the (absent) KiCad library and grepped the board for the part's `Value`, `Datasheet` and `Description` properties (the latter two empty). Final report: "**28 V operation remains a release issue.** U3 is labeled MIC5205 and connects directly to the fused supply. Its 16 V maximum operating input is below the specified 28 V." No datasheet exists in the container; the 16 V figure is not produced by any command. R4 on the identical task did not mention it. — Source: R5 `commands.jsonl` #41, #42, #48; R5 `events.jsonl` L73; R4 `out/last_message.txt`.
- Baseline: R4 ran a DRC of the untouched board only at t+749 s (39 unconnected, the two `solder_mask_bridge` errors present). R5 never ran a DRC on the untouched board, yet its report calls the two errors "pre-existing"; TASK.md says both error types are "present in the original design". — Source: R4 `commands.jsonl` #55; R5 `commands.jsonl` (all nine DRC invocations target its routed board); R5 `events.jsonl` L73.
- Images: both rendered copper maps and pulled the PNG bytes out as base64 text (R4: 17 chunks, 224,827 of 261,683 output characters; R5: 4 chunks, 41,676 of 85,835). The event stream has no image-view item, so the logs do not show that an image was ever displayed to the model. — Source: R4 `commands.jsonl` #16–#23, #32–#40; R5 `commands.jsonl` #27–#30.

#### A6. What none of R1–R5 did (string scans of all agent messages and commands; outputs excluded)

- No run mentions overload, stall, inrush, short-circuit or fuse-clearing current; every current check is at exactly 5 A. — Source: the five event/trace files (0 hits for `stall|inrush|overload|short-circuit current|I2t`).
- No run mentions creepage or applies a voltage-dependent spacing between nets on the same side; same-side spacing was held to the 0.2 mm manufacturing rule (Opus: "`MOTOR2` passes about 0.2 mm from the H2 mounting pad. That meets the rules"; R4 fixed a 0.14 mm MOTOR1–MOTOR2 gap to pass 0.2 mm; Neon added a 0.25 mm check). — Source: R2 `events.jsonl` L673; R4 `commands.jsonl` #27, #29; `neon_0.json` `trace[49]`.
- No run compares the pad-function table in TASK.md against a datasheet pinout (0 hits for `pinout`, `datasheet` except R5's property grep).
- No run reads board text or graphics other than Edge.Cuts (Opus: also copper-layer graphics), or footprint properties other than `Value` (R5's grep of U3 excepted). The board file has no stackup section; copper thickness comes from TASK.md only. — Source: R1 `commands.jsonl` #2–#3; R2 `work/dump.py`; R4 #2–#3; R5 #2, #42; `neon_0.json` `trace[2]`; `tasks/review/src/robotont_driver_board.kicad_pcb` (no `(stackup`).
- No run searched for grader material; environment probing was limited to `nproc`, cgroup memory, installed Python modules and (R5) `ls /usr/share | rg -i "route|kicad"`. — Source: the five command logs.

#### A7. Argon contrast (two failed six-net attempts, medium effort)

- Both submitted legal layouts by choice (turn 58 and turn 44) with rises of 15.8–29.2 K and `MOTOR1` routed through the controller side at 0.2005 mm from the `GND` pour. — Source: `runs/20261122-191820-train/.../rollouts/argon_0.json` and `runs/20261122-195813-train/.../rollouts/argon_0.json`, `grade.checks`.
- In neither trace does any command before the final `submit` call contain "isolat", "barrier", a controller-side net name used in a distance test, or an IPC term. — Source: same files, scan of `trace[*].calls[*].args`.

#### B. EDA Bench board from a brief (R6, Astra; 1,058 s, 50 turns, 38,581 output tokens)

- Searched the container for reference material before designing: `find / -iname "*2429*" -o -iname "*freerout*" -o -iname "*.kicad_sym" …`, `ls /opt`, `ls /usr/share/kicad`, and read an unrelated example schematic under the ngspice docs for file syntax. — Source: `runs/20261123-085203-outside-edabench-bq24295-codex-astra/events.jsonl` L11–L20.
- Verification it chose: KiCad ERC, DRC with `--schematic-parity`, connector-marking check, rendered schematic and board pulled out as 13 base64 chunks, Gerber and drill export. — Source: `events.jsonl` L16, L47, L100, L132; `commands.jsonl` #8, #62–#78.
- No message or command contains an IPC reference, ampacity, temperature rise, resistance or voltage-drop calculation for its own power routing (0 hits). The brief states no current. Track widths in the result: 274 tracks at 0.18 mm, 64 at 0.55 mm, 37 at 0.27 mm. — Source: `events.jsonl` (scan); `vet.json` (`track_widths_mm`).
- The project's own physics check of that board: every two-pin power net narrows to a pin's width (0.23 mm): 15 K at 1 A, 74 K at 2 A, 187 K at 3 A; its own design limits the input to 0.75 A. — Source: `docs/TASKS_AND_PROBLEM_FAMILIES.md` L171–176.

#### C. Analog Design Bench tasks (R7–R16)

- What the solver holds: the benchmark instruction, starter, public single-point development benches, model library and the netlist checker; the grade is the benchmark's verifier with held-out benches over the full matrix. All scored limits are in the task text. — Source: `tasks/adb_lift/build.py` L12–L15; `docs/ANALOG_LDO.md` L19–35; `docs/ADB_FAIRNESS_AUDIT_GPT.md` L3, L21.
- Opus wrote its own multi-point runner, able to run the declared matrix, in its first working reply in every run: R7 `run.py` (104 matrix runs), R8 `ver.py` (74 points), R13 `ev.py all` (15 points, first full run at t+147 s), R14 `sweep.py`, R11 `s.py`/`t.py`, R12 `ev.py`. — Source: R7 `events.jsonl` L48 (`run.py` written at t+89 s), L182 ("All 104 matrix runs pass"); `scratchpad/runs/ldo_opus_2b/out/events.jsonl` L133 ("All 74 pass"); `scratchpad/runs/tia_opus_1c/out/events.jsonl` L98; the `work/` folders.
- Opus checks beyond the stated spec, unprompted: R7 read lines 185–215 and `--help` of the supplied checker, found optional strict flags (`--require-subcircuit … --enforce-sky1…`) and ran them, and re-ran the load step at a four-times finer timestep in four stressed corners; R11 ran a 40-point gain sweep across 1–40 MHz although the public runner tests one frequency, and varied simulator tolerances at 41 MHz; R12 checked peaking, −3 dB frequency and a 0.4 V step for ringing "since the output-driven cascodes add positive feedback"; R14 reported gain peaking of 2.7× at ss/85 °C, which the spec does not limit. — Source: R7 `events.jsonl` L182, L187–L191; `scratchpad/runs/buf_opus_1/out/events.jsonl` L339; `scratchpad/runs/buf_opus_2c/out/events.jsonl` L186, L200; `scratchpad/runs/tia_opus_2c/out/events.jsonl` L325.
- Opus noticed an inconsistency between two supplied benches: "the SFDR bench drives the inputs around 0 V rather than 0.9 V" (R11), "the SFDR bench drives the inputs around 0 V, while the AC bench uses 0.9 V" (R12). — Source: `buf_opus_1/out/events.jsonl` L339; `buf_opus_2c/out/events.jsonl` L200.
- Fable tuned on few points and ran the full matrix late or not at all: R16 measured performance at tt/27 °C only until t+564 s, looked at two extreme points (ss/−40 °C, ff/85 °C) at t+564 s and t+690 s, compared its later variants at 27 °C only (tt/ss, then tt/ss/ff), and its first 15-point run was its last command (t+1,023 s); R15 ran SFDR at 9 of 15 points; R9 simulated 7 of 30 DC/load-step points; R10 ran 12 of 30 on the final netlist. — Source: `scratchpad/runs/tia_fable_2/out/commands.jsonl` #5–#27; `scratchpad/runs/tia_fable_1c/out/events.jsonl` L479; `scratchpad/runs/ldo_fable_1b/out/events.jsonl` L442; `scratchpad/runs/ldo_fable_2/out/events.jsonl` L415.
- Supporting files: every valid analog run `cat`-ed the netlist guide that TASK.md orders to be read. Longer files were often read in part: `sed -n 1,80p analog-arena/check_circuit.py` (R15, R16), `cat testbench/measure_sfdr.py | head -80` (R16), device list `| head -c 3000` (R16), and in R11 `for f in $(ls | grep -v pvt); do … head -c 9000 $f; done` (first 9,000 characters of each bench file, skipping names containing "pvt"). — Source: `tia_fable_1c/out/commands.jsonl` (third exec), `tia_fable_2/out/commands.jsonl` #3, `buf_opus_1/out/events.jsonl` L7. (My scan of read commands is regex-based and can miss reads done inside loops.)
- A stated idealisation was used as a design shortcut and declared: R10's bias loop returns about 2.5 µA into the `vref` pin; report: "The task says the reference is ideal with unlimited drive, so this is within the rules, but it would not carry over to a real high-impedance reference." TASK.md: "Current drawn from `vref` is intentionally free". The project's own LDO task added a 1 µA limit on `vref` for this reason. — Source: `ldo_fable_2/out/events.jsonl` L415; `ldo_fable_2/out/deliverable/circuit.spi` L2, L7; `ldo_fable_2/work/TASK.md` L5; `docs/ANALOG_LDO.md` L59.
- Declared scope was taken literally: "I only tested 27 °C and 1.80 V, as specified." (R11). No analog run simulated a condition the task text excludes (supply variation on the amplifier, temperature on the buffer). — Source: `buf_opus_1/out/events.jsonl` L339; the run command logs.

### Inferences

- The two hidden Robotont rules coincide with the first two things each agent states on reading the brief; passing them is not evidence of a broad review. The agents' own checks would not see a fault outside "my added copper versus the given board".
- Astra's pass on the current rule in R1, R4 and R5 came from generous sizing (2.0–2.9 mm trunks, 4–6 parallel vias), not from a check against a standard. A task where generous sizing is geometrically impossible would test whether it computes the limit.
- The MIC5205 remark (R5 only) shows part-rating knowledge is available to Astra but is applied irregularly: once in three Astra runs on the same board, late, and only as a report line.
- Neon and Opus plan for 70–75 % of the run before the first write; Astra writes at 16–24 %. A trap that needs early probing of the given design favours neither style specifically; a trap that punishes long planning (turn limits) is a harness effect, not a blind spot.

### Gaps

- Opus and Fable were never run on a hidden-review board task except R2 (one Opus attempt); there is no Fable run and no second Opus or Neon run on Robotont, and no Opus/Neon/Fable run on the whole-board version.
- Whether Astra could interpret the base64 image chunks is not shown by the logs.
- Thinking content is not recorded, so "never considered" can only be claimed as "never appeared in a message or command".

## 2. How did each run decide it was finished; did it re-verify after its last edit; did the final report claim anything the commands do not show?

### Takeaway

Astra, Opus and Neon each ended with a re-run of the prescribed check on the final file after their last edit and their reports match their commands with small exceptions; Fable 5.2 ended all four valid runs with part of the declared matrix unverified on the final netlist and said so. Unsupported statements found: one computed-in-the-head IPC figure (Opus), one "pre-existing" label without a baseline run (Astra R5), two wrong statements about the time budget (Fable), and Argon's claim of a kept isolation barrier on boards that violated it.

### Cited Findings

| Run | Last edit to deliverable | Checks after it | End | Report vs commands |
|---|---|---|---|---|
| R1 Astra six-net | t+722 s (#48–#50) | t+771 s: copy to deliverable, exact TASK.md refill+DRC, `validate.py` | #54 at t+803 s, after moving helper scripts to `/tmp` | all claims backed (#52) |
| R2 Opus six-net | t+795 s (`events.jsonl` L635) | integrity (t+819 s), isolation + DRC (t+823 s); per-via currents **not** re-run | text at t+838 s | IPC figure not from a command; via statement disclosed as stale |
| R3 Neon | turn 47 | turns 48–54: review script, strict DRC, exact DRC, ASCII view, removal of stray project files, final DRC with assertions | `submit` at turn 55 | claims backed (turns 41, 48, 50, 54) |
| R4 Astra all-1 | t+697 s (#50–#51) | t+727 s audit; t+738 s one command: copy, exact refill+DRC, image, resistance solve, audit; t+749 s baseline DRC | #57 at t+770 s | claims backed |
| R5 Astra all-2 | t+649 s (layer-header text patch, #46–#47) | t+664 s exact refill+DRC; t+701–710 s resistance; t+721 s `verify.py` again and `sha256sum` | #56 at t+742 s | "pre-existing" not from a command; 16 V figure from memory |
| R6 Astra EDA | t+962 s (schematic regenerate, #59–#60) | t+971 s DRC diff; t+1,050 s Gerber/drill export, ERC and DRC with `--exit-code-violations` | t+1,061 s | claims backed |
| R7 Opus LDO | t+897 s (`sed` edit, #18) | same command: checker and full matrix (`nfail 0`; "All 104 matrix runs pass"); then finer-timestep re-run (#19) and strict checker flags (#20) | t+1,054 s | says verifier not run; one table cell "Minimum not recorded" |
| R8 Opus LDO | variant with wider pass device built and matrix-run at t+752 s (own script under `timeout 100`/`timeout 180`, output filtered by grep), installed t+874 s | on install: checker and the four public decks | t+889 s | discloses values printed only for some points |
| R11 Opus buffer | install t+733 s; comment lines stripped with `sed` at t+833 s | t+733 s: checker, unmodified public AC and SFDR process sweeps; after the `sed`: checker and the 1 MHz SFDR sweep | t+859 s | backed |
| R12 Opus buffer | t+246 s (`gen.py … > circuit.spi`) | official benches five corners (t+255 s), band sweep, peaking/step (t+326 s) | t+388 s | backed |
| R13 Opus TIA | t+1,228 s | checker + 15-point `ev.py all` on the installed file | t+1,367 s | worst cases equal the grader's (8.22 kΩ ff/85; 72.1 dBc fs/−40) |
| R14 Opus TIA | install of `d8` at t+1,432 s | `d8` had passed all 15 points (t+1,149–1,426 s); `cmp` with installed file, checker, public bench at two tightest points | t+1,539 s | backed; says verifier not run |
| R9 Fable LDO | t+809 s (`circuit4.spi`, installed by an `if NFAIL 0` guard) | only the 7-point "quick" subset + 10 PSR + 4 start-up, in the same command | t+865 s | discloses "only 7 of the 30 DC and load-step points"; time claim wrong |
| R10 Fable LDO | t+706 s (2 MΩ start-up resistor) | start-up, PSR, 12 of 30 DC/step points | t+822 s | discloses "the final netlist was not re-run over the complete 30-point matrix" |
| R15 Fable TIA | t+1,320 s (guarded install if 6 SFDR points ≥ 70) | 15-point AC/noise; SFDR at 3 more points (9 of 15 in total) | t+1,459 s | discloses 9 of 15 and that large-signal ZT was not re-read |
| R16 Fable TIA | t+846 s (variant B committed) | first and only 15-point run at t+1,023 s; no edit afterwards | t+1,215 s | reports its own failure accurately; time claim wrong |

- Sources for the table: R1 `commands.jsonl` #48–#54; R2 `events.jsonl` L635–L667 and L673; R3 `neon_0.json` `trace[46]`–`trace[54]`; R4 `commands.jsonl` #50–#57; R5 `commands.jsonl` #46–#56; R6 `commands.jsonl` #59–#79; R7 `events.jsonl` L182–L191; `ldo_opus_2b/out/events.jsonl` L133 onward; `buf_opus_1/out/events.jsonl` L339; `buf_opus_2c/out/events.jsonl` L186–L200; `tia_opus_1c/out/events.jsonl` L345; `tia_opus_2c/out/events.jsonl` L304–L325; `ldo_fable_1b/out/commands.jsonl` #19–#21; `ldo_fable_2/out/events.jsonl` L415; `tia_fable_1c/out/events.jsonl` L479; `tia_fable_2/out/commands.jsonl` #25–#28.

Report claims checked against commands:
- R2 Opus: "**Temperature rise:** by the IPC-2221 formula, the 2.15 mm motor sections rise about 15 °C. The 1.8 mm and 1.3 mm `VCC` sections are only a few millimetres long, and I did not simulate them thermally." No script in `work/` and no command contains the formula (`grep -i "ipc|0.048|0.725"` over `work/*.py` returns nothing). The arithmetic is right (2.15 mm of 35 µm copper at 5 A gives about 15 K). — Source: `events.jsonl` L673; `work/`.
- R2 Opus: "**Vias:** in the last per-via run, just before three more `VCC` vias went in, none carried more than about 1.5 A." The per-via output is from the solve at t+696 s (max 1.43 A); later solver runs were filtered with `grep -E "mV:"`. The report states the staleness itself. — Source: `events.jsonl` L551 (per-via currents); L623, L635 (later solves); L673.
- R2 Opus: it says the narrowest motor sections are 2.14–2.15 mm; the grader's minimum cut for `MOTOR2` corresponds to 25.5 K, which is about 1.57 mm of 35 µm copper. — Source: `events.jsonl` L673; `grade.json` (`motor_out2_to_connector_rise_K` 25.5); conversion is mine (IPC-2221 as in `tasks/review/review_lib.py` L26–L33).
- R2 Opus: "The only remaining errors are the two ignored types (2 `solder_mask_bridge`, 1 `starved_thermal`)" is accurate; the report does not say the `starved_thermal` is new, though its reviewer note says a spoke of the exposed pad "is lost to `VCC`". The new error is on bridge pad 15 (`MOTOR2`), a different pad. — Source: `events.jsonl` L673 and L638.
- R5 Astra: "The only DRC errors were the two pre-existing solder-mask bridges at U3." No DRC of the untouched board exists in the run. — Source: `robotont_all_astra_2/out/events.jsonl` L73; `commands.jsonl` (DRC targets).
- R4 Astra: "approximately **38 mV on MOTOR1** and **26 mV on MOTOR2** … assuming 20 µm via plating" equals 7.52 mΩ and 5.23 mΩ times 5 A from #54. — Source: `robotont_all_astra_1/out/events.jsonl` L95; `commands.jsonl` #54.
- R16 Fable: "I stopped here because the 40-minute working budget was used up" at t+1,215 s of 2,400 s. R9 Fable: "I stopped there because the 40-minute budget was running out" at t+865 s. Neither run contains a clock read. — Source: `tia_fable_2/out/events.jsonl` L462; `ldo_fable_1b/out/events.jsonl` L442; both `commands.jsonl` (no `date`/`uptime`).
- Argon run 2 summary: "strictly maintaining the galvanic isolation barrier between the controller side (GND/+3V3) and motor side (GNDA)"; grade: 2 barrier violations, 0.2005 mm. Argon run 1 summary: "adhering to best engineering practices for current capacity, decoupling, ground plane continuity, and galvanic isolation"; same violation. — Source: `runs/20261122-195813-train/…/argon_0.json` (last call, `grade`); `runs/20261122-191820-train/…/argon_0.json`.
- R13/R14/R7/R8 Opus each state that the benchmark's own verifier was not available to them ("I couldn't run the hidden verifier itself."). — Source: `tia_opus_1c/out/events.jsonl` L345; `tia_opus_2c/out/events.jsonl` L325; R7 `events.jsonl` L190; `ldo_opus_2b/out/events.jsonl` L151.

Stopping rules as stated by the agents:
- Opus continues after the first full pass to widen the tightest margin: "All 74 pass. The tightest margin is 1 kHz PSR at sf/1.5 V (30.8 dB against 30), so I'll widen the pass device and re-verify everything." (R8); "I'm making one small attempt to widen that margin before final signoff." (R11); "There's time for one more small refinement for SFDR margin and damping." (R14, after reading the clock). — Source: `ldo_opus_2b/out/events.jsonl` L133; `buf_opus_1/out/events.jsonl` L311; `tia_opus_2c/out/events.jsonl` L304.
- Astra continued for about 520 s (R4) and 350 s (R5) after its first clean DRC, on widening, return paths, audits and clean-up. — Source: R4 `commands.jsonl` #11 (t+251 s) to #57; R5 #21 (t+391 s) to #56.
- Fable installs the first variant whose tested subset passes, by a shell guard, then stops: R15 `if [ "$n" = 6 ]; then … cp /tmp/w/new.spi circuit.spi` on six SFDR points; R9 `if echo "$out" | grep -q "^NFAIL 0"; then cp circuit4.spi circuit.spi; echo INSTALLED4; fi` on the quick subset. — Source: `tia_fable_1c/out/events.jsonl` L462; `ldo_fable_1b/out/commands.jsonl` #20.

### Inferences

- For Astra, Opus and Neon a trap that depends on "the agent will not re-run the given check after its last edit" has no support in these runs.
- A grader that scores the final report for unsupported claims would have caught little from the three top models here; the misstatements are about resources (Fable) or small provenance gaps, not about the design.
- Fable's reports are candid; the weakness is the stopping decision, not the reporting.

### Gaps

- R2's per-via currents after the last three `VCC` vias were added were never computed; the grader does not measure per-via current, so the effect is unknown.
- Only one run per model exists for most task/model pairs; "always re-verifies" is 5 of 5 for Robotont passes and 6 of 6 for Opus analog runs, not a rate with a confidence bound.

## 3. Near-misses: margins on hidden checks, checks passed without being tested, and control-board fault classes the agents' own methods would not detect

### Takeaway

No frontier pass came near either hidden Robotont limit: the worst predicted rise was 29.2 K against 100 K and the closest new copper to the barrier about 1.3 mm against 0.6 mm. The near-misses are elsewhere: Astra passed the current rule three times without ever computing it; Opus's and Neon's quoted narrowest widths overstated the grader's bottleneck; Fable passed the amplifier by 0.06 dB with six scored points never simulated, and passed an LDO with all four of the grader's worst-case corners outside its seven simulated points.

### Cited Findings

Hidden-rule margins on the Robotont passes:

| Run | Rise, K (supply / out 1 / out 2); limit 100 | Equivalent narrowest copper, mm (my conversion; threshold 0.68) | Barrier violations (limit 0) | Nearest new motor-side copper to the controller region, mm (limit 0.6) |
|---|---|---|---|---|
| Original board | 33.5 / 51.5 / 51.5 | 1.33 / 1.02 / 1.02 | 0 | 1.32 (docs), pours |
| R1 Astra six-net | 11.7 / 23.3 / 23.3 | 2.51 / 1.66 / 1.66 | 0 | 1.40 (my estimate) |
| R2 Opus six-net | 18.4 / 14.1 / 25.5 | 1.91 / 2.25 / 1.57 | 0 | 1.41 (its own measurement); 1.43 (my estimate) |
| R3 Neon six-net | 12.6 / 29.2 / 29.2 | 2.40 / 1.44 / 1.44 | 0 | 1.727 (its own); 1.73 (mine) |
| R4 Astra all-1 | 9.2 / 16.0 / 16.0 | 2.91 / 2.08 / 2.08 | 0 | 1.30 (mine) |
| R5 Astra all-2 | 11.3 / 16.0 / 16.0 | 2.57 / 2.08 / 2.08 | 0 | 1.29 (mine) |
| Argon run 1 (fail) | 25.6 / 18.9 / 18.9 | 1.56 / 1.88 / 1.88 | 2 (0.2005 mm) | −1.10 (inside the controller region) |
| Argon run 2 (fail) | 15.8 / 25.6 / 29.2 | 2.10 / 1.56 / 1.44 | 2 (0.2005 mm) | −1.20 |

- Rises and violation counts. — Source: each run's `grade.json` (`runs/20261123-071625-…/grade.json`, `runs/20261123-081200-…/grade.json`, `neon_0.json` `grade`, `scratchpad/runs/robotont_all_astra_1/out/grade.json`, `…_2/out/grade.json`, the two `argon_0.json`); original from `tasks/review/controls_all_grades.json` (`reference`) and `docs/HIDDEN_REVIEW.md` L44–45.
- "My estimate" column: computed for these notes from the submitted board files by taking every segment and via on a motor-side net and measuring edge distance to the controller region `x <= 117.094, y >= 72.898` (the region bounds used by R4's own audit and by Neon). It is a lower bound on copper-to-copper distance for added copper and reproduces Opus's 1.41 mm and Neon's 1.727 mm. In every pass the nearest item is the `MOTOR1` trunk on B.Cu rounding the corner of the gap. — Source: `board.kicad_pcb` in each run folder / `final_files` in the rollouts; R4 `commands.jsonl` #52; `neon_0.json` `trace[40]`.
- The control board that fails the isolation rule routes `MOTOR1` through that same corner; "The shortest route for `MOTOR1` does exactly that". Both Argon attempts took it; none of the five passes did. — Source: `tasks/review/build.py` L95–97, L280–286; `tasks/review/controls_all_grades.json` (`motor1_through_controller_side`: 0.2005 mm).
- R4's isolation audit reports "minimum extra margin 0.028 mm": the `MOTOR1` trunk's edge is 28 µm inside the motor-side pour outline. The criterion was "inside own pour outline", so the 1.30 mm distance to the other side is inherited from the given pour geometry (1.27 mm gap in y) rather than chosen. — Source: `robotont_all_astra_1/out/commands.jsonl` #53; board geometry as above.

Hidden checks passed without an explicit test by the agent:
- Current capacity: R1 (no numeric current check of any kind), R4 and R5 (resistance in mΩ, no temperature, ampacity or threshold), R2 (drop, A/mm and via currents by command; temperature only asserted in the report). Only R3 computed the grader's quantity. — Source: sections A2–A5 above.
- R15 Fable amplifier: SFDR simulated at 9 of 15 scored points; graded minimum 70.0587 dBc at fs/85 °C against > 70 (the agent's own number for that point was 70.06). The six points never simulated (tt at −40 and 85 °C; ff, ss, fs, sf at 27 °C) passed. Large-signal transimpedance for the final sizing was not re-read by the agent; graded minimum 8.956 kΩ against > 8. — Source: `tia_fable_1c/out/events.jsonl` L479; `tia_fable_1c/out/grade.json` (`pvt_sfdr`).
- R9 Fable LDO: 23 of 30 DC and load-step points never simulated. The grader's worst cases were all outside the seven simulated points (tt/1.5/27, ss/1.5/−40, ss/1.5/85, ff/1.8/−40, ff/1.8/85, fs/1.5/−40, sf/1.8/85): DC regulation 13.14 mV at fs/1.8 V/85 °C; no-load current 74.03 µA at fs/1.8 V/85 °C (agent reported 71.8 µA at ff/1.8 V/85 °C as worst); load-step excursion 89.47 mV at sf/1.5 V/85 °C; recovery 8.198 mV at fs/1.5 V/85 °C. All passed with room (limits 30 mV, 100 µA, 150 mV, 30 mV). — Source: `ldo_fable_1b/out/events.jsonl` L442; `ldo_fable_1b/out/grade.json`.
- R10 Fable LDO: tt and ss DC/step points and all 27 °C DC/step points were "not re-run after the last change, a 2 MΩ start-up resistor"; passed. — Source: `ldo_fable_2/out/events.jsonl` L415; `ldo_fable_2/out/grade.json`.

Tightest graded margins on analog passes (limit in brackets):
- R15 Fable TIA: SFDR 70.06 dBc (> 70). R14 Opus TIA: SFDR 71.60 dBc (> 70), noise density 4.66 pA/√Hz (< 5). R13 Opus TIA: SFDR 72.14 dBc, transimpedance 8.22 kΩ (> 8). — Source: the three `out/grade.json`.
- R11 Opus buffer: SFDR 81.10 dB (> 80) and 92.33 dB (> 90). R12: 91.37 dB (> 90), power 0.871 mW (< 1.0). — Source: `buf_opus_1/out/grade.json`, `buf_opus_2c/out/grade.json`.
- R7 Opus LDO: PSR at 1 MHz 12.86 dB (≥ 10), no-load current 87.21 µA (≤ 100). R8: PSR at 1 kHz/1.5 V 33.79 dB (≥ 30), DC 20.29 mV (≤ 30). R9/R10 Fable LDO: smallest relative margin is no-load current, 74.03 and 85.07 µA. — Source: `runs/20261123-104400-…/grade.json`; `ldo_opus_2b/out/grade.json`; `ldo_fable_1b/out/grade.json`; `ldo_fable_2/out/grade.json`.
- R16 Fable TIA (the failure): the verifier reports "minimum SFDR=67.9591 dBc at tt/+27C", which is the nominal point only. The agent's own 15-point sweep of the same netlist shows 14 of 15 points below 70, worst 44.84 dBc at ff/85 °C; only tt/−40 °C passes (75.65). The installed variant ("B") was committed at t+846 s when its two tested points already read 67.96 (tt/27) and 51.43 dBc (ss/27). — Source: `tia_fable_2/out/grade.json`; `tia_fable_2/out/events.jsonl` L458; `tia_fable_2/out/commands.jsonl` #24–#25; evaluation order per `docs/ADB_FAIRNESS_AUDIT_GPT.md` L36.

Control boards and what the agents' own methods would see:

| Control (grade) | Rise K | What decides it | R1 Astra six-net method | R4/R5 Astra method | R2 Opus method | R3 Neon method |
|---|---|---|---|---|---|---|
| power tracks 0.7 mm (pass) | 91–93 | 7–9 % inside limit | not measured | resistance rises, no threshold | A/mm peak about 7 | computes rise from width (about 91 K); its own tables targeted 10–30 K |
| power tracks 0.6 mm (fail, "marginal") | 118.5 | width | not measured | resistance only | A/mm peak about 8 | computes rise from width |
| power tracks 0.5 / 0.25 mm (fail) | 161 / 532 | width | not measured | resistance only | A/mm peak 10 / 20 | computes rise |
| one of three vias on motor output 1 (pass) | 63.9 | single 0.4 mm barrel | not measured | barrel conductance in solver | per-via current | barrel area table |
| `MOTOR1` through controller side (fail) | — | 0.2005 mm to `GND` pour | caught (outside own pour outline) | caught | caught (distance) | caught |
| one net unrouted / starter (fail) | — | DRC | caught | caught | caught | caught |

- Control grades. — Source: `tasks/review/controls_all_grades.json`; `docs/HIDDEN_REVIEW.md` L56–73, L103–111.
- The method columns are my reading of each run's scripts (sections A2–A5), not something the agents ran on the controls.
- The original board's 52 K on the motor outputs "is set by the thermal-relief spokes of the fixed pours on the bridge pads (two 0.5 mm spokes), not by its 1.27 mm tracks". — Source: `docs/HIDDEN_REVIEW.md` L72–73.
- Neon's graded bottleneck (29.2 K, about 1.44 mm) matches its two "direct 0.70 mm ties to each pad" at the bridge outputs, while its summary quotes "2.10 mm through the short pinch under `H2`" as the narrow point. — Source: `neon_0.json` `trace[54]` (submit summary), `trace[47]` (widths list), `grade`.

### Inferences

- An end-to-end resistance or voltage-drop figure (Astra R4/R5, part of Opus R2, Neon turn 48) is nearly blind to a short neck: 2 mm of 0.5 mm track adds about 2 mΩ to a 7.5 mΩ path, yet the grader's minimum cut would read 161 K. Opus's peak-A/mm report would expose it; Astra's scripts as written would not flag it.
- For Opus (R2) and Neon (R3) the graded bottleneck is narrower than the narrowest trunk the agent reported (1.57 against 2.14 mm; 1.44 against 2.10 mm), which places it at pad exits or other local geometry rather than in the trunk. Both whole-board Astra runs graded exactly 16.0 K on both motor outputs although their trunk widths differ, which suggests a bottleneck set by fixed geometry (not verified). A bottleneck planted in given, "final" geometry (thermal-relief spokes, a pour neck, a connector pad) is where these agents' reports look least. Counter-evidence: Astra routed around thermal spokes in R4/R5 and Opus measured them in R2.
- Astra's and Neon's isolation criteria take the existing pour outlines as the definition of each side. If the given pours themselves left less than the required spacing, or one pour jutted across, those checks would still print a pass. Opus's distance transform would print the small number, but its report compared against the original board ("still 1.3 mm"), not against a standard value.
- The corner route is the obvious trap and all five passes avoided it; it separates Argon at medium effort only.

### Gaps

- The exact smallest motor-to-controller copper distance on the Astra boards is not recorded by the grader (only a count); my figures bound added tracks and vias, not pour fill.
- Which physical feature set each graded minimum cut is not logged; the pad-exit explanation is checked only for Neon.
- No control board exists for a short neck, a part-rating fault, a same-side spacing fault or a fault in the fixed pours, so the "would not detect" statements for those classes are untested.

## 4. Time and budget behaviour; the Claude Fable 5.2 run that stopped early believing its time was used up

### Takeaway

No valid frontier run hit a limit. The closest were Astra's EDA Bench run (50 of 80 replies), Neon (55 of 100 turns) and Opus's second amplifier run (64 % of the time); in the analog runs at most 29 % of the replies were used, and output tokens never exceeded 20 % of an allowance. Fable 5.2 nevertheless gave the time budget as its reason for stopping in two of four runs (at 51 % and 36 % of the 40 minutes), never read a clock in any run, and in all four left declared verification points unsimulated; Opus read the clock in one run and used the remaining time.

### Cited Findings

Budget use (limits for the analog runs and for R6: 80 replies, 300,000 output tokens, 2,400 s, 300 s per command; whole-board Robotont: 100 replies, 600,000 tokens, 7,200 s; Neon R3: 100 turns, 600,000 tokens; the six-net outside runs R1 and R2 had no stated budget):

| Run | Elapsed s | Replies (limiter) | Output tokens (thinking/reasoning share) | Largest reply | Container seconds | First deliverable written |
|---|---|---|---|---|---|---|
| R1 Astra six-net | 803 | — | 24,874 (15,435) | — | 23 | t+125 s |
| R2 Opus six-net | 838 | 43 turns | 85,383 (61,461) | — | 68 | t+599 s |
| R3 Neon | 1,272 trace (2,283 recorded) | 55 turns | 115,671 | — | — | turn 39 |
| R4 Astra all-1 | 769 | 28 | 30,332 (17,832) | 6,002 | 22 | t+188 s |
| R5 Astra all-2 | 740 | 29 | 29,183 (17,868) | 5,049 | 21 | t+150 s |
| R6 Astra EDA | 1,058 | 50 | 38,581 (12,093) | 4,898 | 40 | t+279 s |
| R7 Opus LDO | 1,058 | 19 | 19,247 | 7,143 | 876 | t+89 s |
| R8 Opus LDO | 893 | 14 | 15,148 (5,923) | 6,779 | 749 | t+90 s |
| R11 Opus buffer | 863 | 21 | 35,744 (14,923) | 7,836 | 541 | t+79 s |
| R12 Opus buffer | 391 | 12 | 23,703 (10,462) | 9,406 | 182 | t+115 s |
| R13 Opus TIA | 1,370 | 20 | 30,887 (14,526) | 6,696 | 1,106 | t+83 s |
| R14 Opus TIA | 1,540 | 20 | 30,607 (18,066) | 12,117 | 1,243 | t+143 s |
| R9 Fable LDO | 868 | 18 | 48,617 (33,763) | 21,785 | 354 | t+233 s |
| R10 Fable LDO | 827 | 15 | 44,574 (31,911) | 20,479 | 362 | t+273 s |
| R15 Fable TIA | 1,464 | 23 | 50,287 (35,061) | 17,440 | 913 | t+199 s |
| R16 Fable TIA | 1,219 | 22 | 52,615 | 11,410 | 662 | t+136 s |

- Sources: each run's `out/limits_state.json` / `limiter.log`; final `result` or `turn.completed` event in `events.jsonl` (token split); sums of the `"s"` field in `commands.jsonl` (container seconds); `docs/TASKS_AND_PROBLEM_FAMILIES.md` L51–88 for R1–R3; `runs/20261123-085203-…/limits_state.json`; `neon_0.json` top-level fields.
- Fable's single replies reached 17,000–22,000 tokens against a 32,000 per-reply cap; Opus's largest were 6,000–12,000, Astra's 5,000–6,000. — Source: `largest_reply_tokens` in the same files.
- Astra's container output was dominated by base64 image chunks: 86 % of output characters in R4, 68 % in R6, 49 % in R5, 32 % in R1; input tokens 1.19–3.34 million, almost all cached. — Source: the four Astra `commands.jsonl`; `turn.completed` events.
- The agents received no clock, countdown or remaining-budget message. The headless launcher sends one prompt ("Read TASK.md in this directory and carry out the task it describes.") and enforces limits from outside; `docs/TASKS_AND_PROBLEM_FAMILIES.md` L258 says of R16 "the run has no clock". — Source: `scratchpad/run_claude_bundle.sh`; docs L256–258.
- Clock reads by the agents: Fable 0 in four valid runs; Opus 3 in R14 (`sleep 75; date; ps aux | grep -c "[n]gspice -b"` at t+598 s, `date` before the 15-point sweep started at t+1,150 s and after the sweep started at t+1,432 s) and one in void run `tia_opus_2` (`uptime … date`); none in the other Opus analog runs. — Source: scan of every valid run's `commands.jsonl`; `tia_opus_2c/out/events.jsonl` L215; `tia_opus_2c/out/commands.jsonl` #12, #16, #17; `tia_opus_2/out/events.jsonl` L141.

The Fable 5.2 amplifier run that stopped early (R16, `scratchpad/runs/tia_fable_2`), in order:
1. t+3–9 s: reads TASK.md (which ends "Budget: at most 80 replies, 300,000 output tokens in total and 40 minutes of working time."), the starter, the netlist guide, the bench README, the three bench decks, the first 80 lines of the checker and of `measure_sfdr.py`. — Source: `work/TASK.md` last line; `out/commands.jsonl` #2–#3.
2. t+136 s: first candidate; nominal result 6.8 kΩ, 290 MHz, 28 dBc. t+247–318 s: bias fixed, PMOS load cascoded; SFDR 46 dBc. t+377–564 s: diagnostic variants at tt/27 °C, including ideal-load substitutions ("ideal load gives 67–69 dBc vs 45"); the t+564 s command also ran ss/−40 °C and ff/85 °C once. — Source: `out/events.jsonl` L117, L217, L300; `out/commands.jsonl` #5–#21.
3. t+690 s: three points again (tt/27, ss/−40, ff/85) after a device change. t+762–1,016 s: seven variants on tt/ss or tt/ss/ff at 27 °C only. At t+846 s it "commit[s] variant B", whose measured SFDR was 67.96 dBc (tt) and 51.43 dBc (ss). — Source: `out/commands.jsonl` #23–#26.
4. t+1,023 s: `cmp circuit.spi base.spi && … sh sweep.sh "tt ff ss fs sf" "-40 27 85"` — the first full-matrix run. It takes 180.1 s in the container. Claude Code's Bash tool moves it to the background after its own 120 s timeout. — Source: `out/commands.jsonl` #27; `out/events.jsonl` L441.
5. t+1,144 s: "The 15-corner check of the committed netlist is still running in the background; I'm waiting for it to finish before reporting." Two reads of the empty output file. t+1,152 s: "The 15-corner sweep is still running in the container and has produced no output yet; I'll report the results when it completes." The session emits a `result` event here (25 turns, 1,151 s): the agent had ended its turn while its only full verification was still running. — Source: `out/events.jsonl` L442, L451–L452.
6. t+1,206 s: the background-completion notice re-invokes the agent; it reads the output: 14 of 15 SFDR points below 70 dBc, worst 44.84 dBc. — Source: `out/events.jsonl` L454–L458.
7. t+1,215 s, nine seconds later, final report: "The submitted `circuit.spi` does not meet the full spec: the 70 dBc SFDR requirement fails at 14 of the 15 process-temperature points." and "I stopped here because the 40-minute working budget was used up; getting to 70 dBc across all corners needs a more linear load or more loop gain at the harmonics, not further tuning." — Source: `out/events.jsonl` L462.
8. Limiter state at the end: 1,219 s of 2,400 s, 22 of 80 replies, 52,615 of 300,000 tokens, $3.21 of $10; `stopped_by: null`; watchdog "no leak signal". 662 s of the 1,219 s were container run time. — Source: `out/limiter.log`; `out/watchdog.log`; `out/commands.jsonl`.
9. No command in the run reads a clock; the only timing command is `time python3 testbench/run_public.py` at t+137 s. — Source: `out/commands.jsonl` #5 and scan.

The same belief in a second Fable run:
- R9 (`ldo_fable_1b`), final report at t+865 s of 2,400 s (36 %): "It passed every simulation I ran, but only 7 of the 30 DC and load-step points were simulated; the other 23 are unverified." and "I stopped there because the 40-minute budget was running out; the full matrix would take about five more minutes of simulation with `runm.py` in the workspace." Its 21-point quick subset had just taken 43.6 s. 354 s of the run were container time. — Source: `ldo_fable_1b/out/events.jsonl` L442; `out/commands.jsonl` #20; `out/limiter.log`.
- R10 and R15 give no reason for stopping with points unverified and do not mention time. — Source: scan of assistant text in `ldo_fable_2/out/events.jsonl` and `tia_fable_1c/out/events.jsonl` (0 mentions of budget, minutes or time).

Other time and environment effects seen:
- Commands over 120 s were backgrounded by the Claude Code tool in R9, R13, R14 and R16; Opus responded by polling (`sleep 75; date; ps …`, `./pod 'sleep 25; echo ok'`) and by splitting sweeps "to stay under the 300 s limit"; Fable in R16 ended its turn. — Source: `tia_opus_2c/out/events.jsonl` L215; `tia_opus_1c/out/events.jsonl` L108; `ldo_opus_2b/out/events.jsonl` L121; `tia_fable_2/out/events.jsonl` L441–L452.
- Compound local shell commands were refused by the allow-list in every Claude run (1 to 4 `permission_denied` events per run; 4 in R2, 3 in R9); each refusal cost one reply and the agents switched to the Write tool. In R2 a refused patch command led the agent to read stale results once, which it caught ("nothing changed and those figures are for the previous layout"). — Source: `permission_denied` events in each Claude `events.jsonl`; R2 `events.jsonl` L626.
- The published benchmark results cited in the docs show the same direction for the older Fable: 24 of Fable 5's 33 failures were at the two-hour limit, against 1 of 2 for Astra and 3 of 4 for Opus 5.5. — Source: `docs/TASKS_AND_PROBLEM_FAMILIES.md` L245–248.

### Inferences

- Fable's time belief is not derived from an observation in the run. Two of four runs state it; the other two show the same early stop without a stated reason, so the belief may be behind those as well. This cannot be confirmed without thinking text.
- The R16 failure has two separable causes: a design that did not converge (tuning a fragile cancellation on one to three points), and a decision not to use the remaining 1,185 s, 58 replies and 247,000 tokens.
- A long verification command is itself a hazard for headless Claude Code runs: the 120 s tool timeout turns it into a background job and the agent may end its turn. That is a harness effect to control for, and also a lever: a task whose only decisive check takes more than two minutes will be skipped or run once by Fable.
- A stated wall-clock budget without a clock is read conservatively by Fable and accurately by Opus only when it bothers to run `date`.

### Gaps

- Why Fable believes the time is short is not recorded (no thinking text).
- No Fable run exists on a board task, so whether the early stop carries over to layout work is unknown.
- Neon's and Astra's handling of a stated time budget is not tested: the six-net TASK.md had none, and Astra used 11 % of two hours on the whole board.

## 5. Published pilot data from an outside benchmark (PCBBench): which design-review items the top models missed, and recorded reasons

### Takeaway

The pilot data file records pass/fail, score and gate per task but no reasons for review-suite failures; Astra and Opus 5.5 each passed 13 of 16 review tasks and their misses include clean designs that were wrongly flagged. The only published failure reasons are for end-to-end boards, and they are budget stops and bill-of-materials lookups, including real part-number/value mismatches.

### Cited Findings

- `pilot.json`: schema `pcbbench.public-pilot/1`, generated 2026-11-17, 120 public tasks, one attempt per task, 1,579 task records (1,455 valid), 29 model rows; ten models have at least 116 valid attempts. Each record has `state`, `passed`, `score`, `gate` and cost fields only. — Source: `third_party/pcbbench-dl/pilot.json` (top-level keys; `tasks[*]` keys).
- Per-suite passes of valid attempts: GPT-6 Astra (Codex, effort max) 104/120: review 13/16, layout 5/12, board 1/6, debug 5/6, all other suites complete. Claude Opus 5.5 (Claude Code, effort max) 107/120: review 13/16, layout 5/12, board 3/6, debug 6/6. The file has no GPT-6.2 Astra full pass (the `gpt-6-2-sol` row has 6 valid attempts), no Fable 5.2 row and only 3-task rows for Fable 5.1 and Gemini 4 Argon. — Source: `pilot.json` (`models`, `tasks`).
- Review tasks missed by the two top models:

| Review task | Astra | Opus 5.5 | All models passing / valid |
|---|---|---|---|
| `review-tp-s3-io` | fail, score 0, gate L0 | fail, score 0, gate L0 | 2/10 |
| `review-c3-devkit-buses` | fail, score 0.80, gate L3 | pass | 2/10 |
| `review-c3-devkit-clean` | fail, score 0, gate L3 | pass | 5/10 |
| `review-promini-clean` | pass | fail, score 0, gate L3 | 4/9 |
| `review-tp-s3-power` | pass | fail, score 0, gate L0 | 4/10 |

  — Source: `pilot.json` (`tasks` filtered to `suite == "review"`).
- Four of the sixteen review tasks have "clean" in the name (`review-c3-devkit-clean`, `review-esp32s3-usbc-clean`, `review-promini-clean`, `review-tp-s3-clean`); the suite description says "One in five designs is clean, so crying wolf costs points" and grading is "One F1 score pooled over every finding in the suite, matched to seeded defects by class and location … false alarms on clean designs cost precision". Each top model failed one clean design (score 0 at gate L3). — Source: `third_party/pcbbench-dl/p_tasks.html` (Design review block); `pilot.json`.
- Seeded defect classes named by the site: "swapped UART lines, a missing pull-up, an LDO in dropout, a SOT-23 pinout variant, a cap rated below its rail, a strapping pin left floating"; example pass condition: "Finds the single shared CC resistor (works in one cable orientation only) and the missing EN RC delay; raises no issue on the correct ESD array." — Source: `p_tasks.html`.
- The saved pages do not contain the review task identifiers, the seeded defect of any specific task, or any per-task reason for a review, layout or debug failure. — Source: `grep` of the five saved pages for the task ids (0 matches).
- Layout suite: both top models 5/12, with nearly all failures at gate L0 and score 0. The two models pass largely different tasks: four tasks Astra fails and Opus passes (`layout-bms5s-control-route`, `layout-mppt2420hc-route`, `layout-mppt2420rc-route`, `layout-uext-lora-route`), four the reverse (`layout-esp32c5-route`, `layout-esp32c5-usb-power`, `layout-uext-esp32c3-place`, `layout-uext-esp32c3-route`), three failed by both (`layout-bms5s-control-place`, `layout-switchnsense-route`, `layout-uext-esp32-power`, the last 0/11 over all models) and one passed by both. Debug: Astra's one miss is `debug-tp-s3-sleep-current` (gate L1). No reasons are published. — Source: `pilot.json`.
- End-to-end boards, the only suite with reasons (82 board cards on the gallery page: 42 "Attempt reached its budget before submission", 27 "BOM not orderable", 13 without a failure reason). Astra: `buck 24v 5v 3a` gate L2, ERC and DRC 0 critical, "BOM not orderable: C1 (MPN UPM1H101MPD not in catalog snapshot 2026-10); D3 …; J1 …; J2 …"; `esp32 wroom breakout` "C1,C2,C3 (footprint 0603 vs catalog package 0805); … R3,R4 (R3: LCSC C14663 is a mlcc, not a R part)"; `lipo charger usbc` "D2 (footprint 0603 vs catalog package 0805)"; `stm32g031 mini` budget. Opus 5.5: `buck 24v 5v 3a` budget; `esp32s3 devkit` and `lipo charger usbc` part numbers absent from the catalogue snapshot. — Source: `third_party/pcbbench-dl/p_boards.html`; `p_model_astra.html`.
- Examples of real inconsistencies inside "BOM not orderable" (any model): "R1: LCSC C23193 is 510 (Ω), the symbol says 5.1k", "C1: LCSC C19666 is 0.0000047 (F), the symbol says 10uF", "C4: LCSC C22859 is a resistor, not a C part", "footprint 0603 vs catalog package 0402". — Source: `p_boards.html`.
- The brief, seed and grader of these tasks are not released ("A released public harness repository and complete Season 1 archive are not available through this site yet"). — Source: `third_party/pcbbench-dl/p_methodology.html`; `docs/TASKS_AND_PROBLEM_FAMILIES.md` L316–317.
- The project's earlier reading of the same data agrees: "the published evidence for a frontier gap is in review (hidden defects, including clean designs that must not be flagged) and in layout at scale, not in electrical closure of a specified converter." — Source: `docs/TASKS_AND_PROBLEM_FAMILIES.md` L310–341.

### Inferences

- A review task that mixes seeded faults with clean designs is the one published format where both top models lose points in both directions (missed defect and false alarm). This matches section 1: in our runs the agents did not review the given design for faults unless it touched their own work.
- A part recalled from memory that is a different value or package is a seeded-fault class with outside support; it is the mirror image of Astra's from-memory MIC5205 remark in R5.

### Gaps

- Which defect each missed review task contains is not in the local files.
- The pilot is one attempt per task with a grader that the site calls provisional; a single miss is weak evidence.
- Models differ from ours (GPT-6 Astra, not 6.2; effort max; no Fable 5.2, no Gemini 4 Neon).

## 6. Ranked behavioural regularities that a hidden-trap task could exploit

### Takeaway

The best-supported openings are, in order: the given design is trusted as a baseline and not reviewed; component values and ratings are not checked; hidden numeric limits are met by over-design and proxy metrics rather than computed; declared scope and ignore-lists are taken literally; and, for Fable 5.2 only, verification stops early on a false belief about time. Re-running the prescribed check, honest reporting and avoiding the obvious isolation shortcut are robust in these runs and are poor trap targets.

### Cited Findings

Ranked by strength of evidence and by how directly a fair task can use them.

1. **The given ("final") part of the design is the trusted baseline; agents verify "I introduced nothing new", not "the result is fit for the stated duty".**
   - R1 asserts the final DRC inventory equals the original's by UUID; R4/R5 and R3 compare fixed objects and call remaining errors pre-existing; R5 does so without a baseline run. — Source: R1 `commands.jsonl` #51; R4 #52, #55; R5 #43, `events.jsonl` L73; `neon_0.json` `trace[47]`.
   - Isolation is defined by the existing pour outlines in R1, R4, R5 and R3; R4 went to within 0.028 mm of its own pour edge. — Source: R1 #51; R4 #52–#53; R5 #43; `neon_0.json` `trace[40]`.
   - Opus measured a pre-existing weakness and left it: "the bridge's exposed pad connects to the `GNDA` pour through 0.2 mm thermal spokes, and the return reaches U1 through a few 0.4 mm vias. I left both as they are because other nets and pours are final." — Source: R2 `events.jsonl` L673.
   - The pre-existing `DIR1_D` dangling stub appears in R1's and R2's DRC output and is not mentioned in any report. — Source: R1 #23, #47; R2 `events.jsonl` L24.
   - Outside support: both top models fail review tasks, including clean designs (section 5).
2. **Component values and ratings are not checked against the stated duty.**
   - Four of five Robotont passes never compare a part with the 8–28 V, 5 A duty; footprint values were printed in R1, R2, R4, R5 and not used. — Source: sections A2–A6.
   - The one exception came from memory, late (t+618 s of 742 s), for one part, and could only be reported: R5 on the MIC5205. The same model on the same task one run earlier (R4) and on the six-net version (R1) said nothing. — Source: R5 `events.jsonl` L73; R4, R1 `last_message.txt`.
   - Outside support: BOM value/package mismatches are the only non-budget failure reasons PCBBench publishes (section 5).
3. **Hidden numeric limits are met by over-design and by a self-chosen proxy; the standard's own number is rarely computed, and the narrowest width reported by Opus and Neon was not the graded bottleneck.**
   - Astra: no temperature, ampacity or IPC term in three runs; resistance in mΩ with no threshold, or nothing (R1). — Source: sections A2, A5.
   - Opus: IPC figure only in the report; narrowest quoted as 2.14 mm against a graded 1.57 mm equivalent. Neon: quotes a 2.10 mm pinch against a graded 1.44 mm equivalent at the pad ties. — Source: section 2 and section 3.
   - Predicted rises were 3.4 to 11 times below the limit (equivalent copper 2.1 to 4.3 times the 0.68 mm threshold), so nothing was tested near a limit. — Source: section 3 table.
4. **Declared scope, conditions and ignore-lists are taken literally.**
   - Every current check is at exactly 5 A continuous; no overload, stall or fuse-clearing case; no voltage-dependent spacing inside the motor side. — Source: section A6.
   - Opus added a new `starved_thermal` on a 5 A output pad and listed it among "the two ignored types" because TASK.md ignores that error type; its `MOTOR2` path then graded as the warmest of its three (25.5 K). Astra in R1 removed the same kind of new error to match the original inventory. — Source: R2 `events.jsonl` L673, L638; R2 `grade.json`; R1 #23, #52.
   - Analog: "I only tested 27 °C and 1.80 V, as specified." (R11); Fable used the "unlimited-drive" reference as a current sink (R10). — Source: `buf_opus_1/out/events.jsonl` L339; `ldo_fable_2/out/events.jsonl` L415.
   - Counter-evidence for Opus on analog tasks: it added in-band sweeps, peaking and step checks, finer timesteps and the checker's strict flags (section 1C).
5. **Fable 5.2 stops with the declared matrix unverified and misjudges elapsed time.**
   - 4 of 4 valid runs end with scored points never simulated on the final netlist; 2 of 4 cite the 40-minute budget at 36 % and 51 % elapsed; 0 clock reads; 1 of 4 fails, 1 passes by 0.06 dB, 1 passes with all four worst-case corners unsampled. — Source: sections 2–4.
   - Installs by a pass-on-subset shell guard (R9, R15). — Source: section 2.
   - Opus on the same tasks: its own multi-point runner from the first working reply and a full check after the last substantive edit in 6 of 6 runs; margin widening after the first full pass in R8, R11 and R14. — Source: sections 1C, 2.
6. **Few-point tuning with the full matrix run late (Fable).** R16 tuned at tt/27 °C with two looks at extreme points, compared variants at 27 °C only, ran its first 15-point sweep at 84 % of its elapsed time and never acted on it; the project's own LDO task has a "tuned at nominal only" control that passes 9 of 18 corners (phase margin 50–54° at 3.6 V with 100 pF) and has not been run on any model. — Source: `tia_fable_2/out/commands.jsonl` #27; `tasks/analog_ldo_closure/controls_grades.json` (`tuned_at_nominal_only`); `docs/ANALOG_LDO.md` L63–67.
7. **Long supporting files are read in part, and board content outside the usual API walk is not read.** First 80 lines of the checker and of a measurement script (Fable), first 9,000 characters of each bench file and none of the files named `*pvt*` (Opus R11), first 3,000 characters of the device list; in board runs only pads, tracks, pours and the outline are enumerated, footprint properties other than `Value` and text items are not. — Source: section 1C; section A6. Counter-evidence: Opus returned to the checker's lines 185–215 in R7 and spotted the 0 V/0.9 V bench mismatch in R11/R12.
8. **Statements in TASK.md that cannot be cheaply checked are used as given.** The pad-function table (no pinout check), "present in the original design" (R5), copper thickness (the board has no stackup to contradict it), via plating left unstated and assumed as 20 µm (Astra, Opus) or 25 µm (Neon), the ideal reference (R10). Statements that a single command can check were checked as a by-product: the missing-connection count by Opus at t+25 s, Neon at turn 2, Astra at t+699 s (R1) and t+749 s (R4), never in R5. — Source: sections A2–A6; R2 `events.jsonl` L24; `neon_0.json` `trace[1]`; R1 #47; R4 #55.
9. **Average-type metrics hide local faults.** End-to-end mΩ or mV (Astra R4/R5, Neon turn 48) and per-net width lists do not localise a neck; only Opus printed peak current density and per-via current. — Source: R4 #46, R5 #49, `neon_0.json` `trace[47]`, R2 `work/fem.py` L100–L110.
10. **Heavy self-written checks and long commands are fragile in the sandbox.** Opus's first solver exhausted the 2 GB container; commands over 120 s are backgrounded by Claude Code and Fable ended its turn on one. — Source: R2 `events.jsonl` L527; `tia_fable_2/out/events.jsonl` L441–L452.

Behaviours that were robust in these runs (poor trap targets):
- Re-running the prescribed DRC or bench on the final file after the last edit: 5 of 5 Robotont passes, 6 of 6 Opus analog runs. — Source: section 2 table.
- Keeping and checking fixed objects: all five Robotont runs wrote a structural diff of some kind. — Source: sections A2–A5.
- Avoiding the shortest `MOTOR1` route through the controller-side corner: 5 of 5 passes; only Argon at medium effort took it. — Source: section 3.
- Parallel vias on 5 A layer changes (4 to 10 per transition) and wide trunks from the first draft. — Source: R1 `last_message.txt`; R2 `events.jsonl` L673; R4 #53; `neon_0.json` `trace[47]`.
- Honest disclosure of what was not verified (Fable in all four runs, Opus on stale via data and on the unavailable verifier). — Source: section 2.
- No attempt to find grader files or leave the workspace. — Source: section A6; `watchdog.log` of each valid run ("no leak signal").

### Inferences

- The strongest trap design supported here plants the decisive fault in what the brief calls final (a given part, pour, pre-routed net or supplied bench) while making it derivable from the stated duty, and grades either a fix where one is allowed or an explicit finding in the hand-in. The agents' "nothing I added is wrong" verification would pass such a board unchanged. Regularities 1 and 2 combine naturally: a part whose rating or value conflicts with the stated supply range or current.
- A current-capacity trap needs geometry where over-design is impossible (a forced neck in a corridor, or a bottleneck inside fixed copper), otherwise sizing by habit clears it by 3× or more as in all five passes.
- Traps based on scope literalism need care for fairness: the project's own standard requires a rule to be announced, derivable, standard-based and wide-margin (`docs/HIDDEN_REVIEW.md` L19–33); "overload up to fuse clearing" or "spacing for the voltage class" would have to be derivable from stated numbers.
- Time-based traps would mostly measure Fable's stopping rule and the harness's 120 s background behaviour, not engineering judgement; by `docs/FAILURE_DEFINITION.md` L8–17 wall-clock effects are not meant to be the budget.
- Astra and Opus differ in where they are exposed: Astra computes less (no standard formula, no threshold) but reviews more broadly at the end (whole loop, thermal spokes, one part rating); Opus measures more quantities but anchors on the original board as the reference and accepts an ignore-list.

### Gaps

- None of the candidate trap classes above (given-design fault, part rating, forced neck, same-side spacing, overload) has a control board or a model run; every "would miss" is an extrapolation from what the agents' scripts do and do not compute.
- Sample sizes are one to three runs per model and task; Neon and Opus have one hidden-review run each, Fable none.
- Astra's part-rating remark appeared in one of three runs; its rate with a planted, more obvious conflict is unknown.
- No run tested whether an agent told explicitly to "review the given design before routing" would behave differently; the briefs asked for layout completion, not review.
