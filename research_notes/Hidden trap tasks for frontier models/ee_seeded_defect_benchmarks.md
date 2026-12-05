# Seeded and hidden defect benchmarks for frontier models in hardware design (2025 to Nov 2026)

Research date: 23 Nov 2026. All findings are in my own words. "Verified" means I read the primary source (benchmark page, data file, or arXiv HTML/abstract). Anything else is marked as unverified or secondary.

## Q1. Which benchmarks and studies exist, and what do they measure?

### Takeaway
Only a few published evaluations include current frontier models (Claude Opus 5.5, GPT-6 Astra, GPT-6.1 Sol). PCBBench (ProtoFlow) and AnalogLayoutWorld are the only verified ones. No source I found reports GPT-6.2 Astra, Claude Fable 5.2 or Gemini 4 results on a complete task set. Most RTL and EDA benchmarks still report GPT-5.4, Claude Sonnet 4.6 or older models. Several of the starting points in the brief turned out to be misattributed or to measure something other than defect finding. These are flagged below.

### Cited Findings

**PCBBench (pcbbench.org, ProtoFlow). Verified at the primary site and in the data file.**
- Public pilot with 120 tasks in 10 suites. Each task gets one attempt. Data refreshed 17 Nov 2026. The site says Season 1 rankings are not published and the graders are provisional. There is no held-out set and no fabricated or bench-tested boards. — [PCBBench](https://pcbbench.org)
- Suite sizes: reason 24, datasheet 12, select 12, library 12, schematic 12, review 16, modify (ECO) 8, layout 12, board (end-to-end) 6, debug 6. The review suite asks for structured findings (refdes, net, category). The debug suite asks for a root cause (refdes/net) plus a fix as an ECO. — [PCBBench](https://pcbbench.org), [pilot.json](https://pcbbench.org/data/pilot.json)
- Complete 120-task runs, all at "max" reasoning, from my own tabulation of pilot.json (schema `pcbbench.public-pilot/1`, generated 2026-11-17):

| Model | Passed /120 | Mean score | review /16 | layout /12 | board /6 | debug /6 | reason /24 |
|---|---|---|---|---|---|---|---|
| claude-opus-5-5 | 107 | 0.896 | 13 | 5 | 3 | 6 | 24 |
| gpt-6-astra | 104 | 0.883 | 13 | 5 | 1 | 5 | 24 |
| gpt-6-1-sol | 103 | 0.894 | 11 | 5 | 2 | 5 | 24 |
| gpt-6-sol | 97 | 0.864 | 6 | 4 | 2 | 5 | 24 |
| claude-sonnet-5-5 | 98 | 0.847 | 11 | 5 | 1 | 6 | 19 |

  All of these models scored 12/12 or 8/8 on datasheet, select, library, schematic and modify. — [pilot.json](https://pcbbench.org/data/pilot.json)
- Coverage of other models is thin. Gemini 3.8 Flash has partial runs: 84/116 at medium reasoning and 83/118 at high. Gemini 4 Argon, Claude Fable 5.1 and GPT-6.2 Sol each have only 3 to 6 graded tasks, so their averages cannot be compared. GPT-6.2 Astra and Claude Fable 5.2 have no rows. — [pilot.json](https://pcbbench.org/data/pilot.json)
- The site lists its own known pilot limitations. Layout prompts leave out pre-existing DRC allowances. Review prompts overstate ESD requirements. Solder-jumper, per-LSB-unit and BOM-alias grader bugs were fixed on 15 Oct, which led to 26 regraded attempts and 8 corrected scores. — [PCBBench](https://pcbbench.org)

**Arm seeded-bug RTL verification study. Secondary source only; not verified at a primary Arm source.**
- An Arm senior verification architect ran the study independently, and SemiEngineering reported it on 2 Nov 2026. It used 25 hand-coded designs (bus protocols, DMA, ECC memory, control and peripheral logic, concurrency) with 806 hand-seeded functional bugs. Some bugs became observable only after earlier ones were fixed. Each model got a spec based on public protocol standards plus the RTL. The instruction was to verify until confident the design was clean, with no human help and no time limit. The agents wrote testbenches and coverage goals, simulated, fixed RTL and declared sign-off. Each model ran 3 times, and the article gives no per-run numbers. — [SemiEngineering, "Putting AI To The Test"](https://semiengineering.com/putting-ai-to-the-test/)
- Detection rates were Claude Opus 5 79.2% (about 168 missed), GPT-5.4 76.2%, and GLM-5.2 62.8%. The models are Opus 5 and GPT-5.4, not Opus 5.5 or GPT-6. — [SemiEngineering](https://semiengineering.com/putting-ai-to-the-test/)
- I found no Arm blog post or paper for this experiment. Arm's Research blog has only an older, unrelated piece on ML test selection. The RTL has not been released.

**RTLReviewBench (arXiv 2611.21678, v1 14 Nov 2026). Verified (arXiv HTML).**
- This is a review-only task with no simulation allowed. The reviewer sees a spec plus one module, either a buggy one or its correct sibling. It must return JSON with a verdict (correct, buggy or abstain), a confidence and a reason. Ground truth comes from Icarus simulation against upstream testbenches. The Clean-114 split has 97 real LLM-generated failures (from RTLRepairBench) and 17 hand-written ChipBench faults, so 228 modules per model. — [arXiv 2611.21678](https://arxiv.org/html/2611.21678)
- Twelve models were tested, and none of them is a top frontier model. Results as miss rate / false-rejection rate: Gemini 3.1 Pro 0.9%/5.3%, Claude Haiku 5.5 3.5%/1.8% (thinking 2.6%/1.8%), Gemini 3.8 Flash 0.0%/13.2%, Claude Sonnet 4.6 2.6%/11.4%, GPT-5.4 3.5%/28.9%, GPT-4.1 1.8%/58.8%, Llama-3.3-70B 26.3%/41.2%. — [arXiv 2611.21678](https://arxiv.org/html/2611.21678)

**AnalogLayoutWorld (arXiv 2611.16991, 12 Nov 2026, NovaSilicon team). Verified (arXiv HTML).**
- 40 expert-reviewed tasks: generate an end-to-end analog layout (GDS) from a fixed transistor-level netlist. Acceptance requires DRC, LVS and all prescribed post-layout simulation cases to pass. The layout must also stay within an aspect-ratio bound, pass a morphology screen and come with complete evidence. — [arXiv 2611.16991](https://arxiv.org/html/2611.16991)
- Acceptance rate and average score: Novara (in-house) 72.5% / 0.8154; GPT-6 Astra (Codex) 70.8% / 0.7483; GPT-6.1 Sol 62.5% / 0.7023; GLM-5.3 (OpenCode) 35.0% / 0.4779; Kimi-K3 20.0%. The paper evaluates no Claude or Gemini model. The 70.8% is for GPT-6 Astra, not 6.2. — [arXiv 2611.16991](https://arxiv.org/html/2611.16991)
- Across 13 configurations, 91.1% of attempts produced a GDS file but only 21.3% were accepted. A secondary summary says 23.0%. — [arXiv 2611.16991](https://arxiv.org/html/2611.16991); [CASRAI summary](https://casrai.org/news/analoglayoutworld-benchmark-agentic-analog-chip-design-2026)
- This is a construction task, not a defect-finding task.

**Long-Horizon Analog Design Bench (arXiv 2609.33356, 27 Sep 2026). Abstract verified only.**
- 50 analog and mixed-signal sizing and design tasks from 17 chip designers. 15 agent configurations made 2,250 two-hour attempts with an open-source simulator. An isolated verifier runs spec-based electrical tests on the submitted transistor-level circuit. Full-spec pass rates range from 8.0% to 78.0%. The abstract names only DeepSeek V4 Pro and GPT-5.6 Sol, and I did not get per-model numbers. — [arXiv 2609.33356](https://arxiv.org/abs/2609.33356)

**TicTacBench (arXiv 2609.23363, v1 20 Sep 2026). Verified (arXiv HTML).**
- 30 timing-closure tasks. Each gives suboptimal RTL, constraints, equivalence checks and baseline post-PnR reports. Agents may run pre-PnR STA a limited number of times. Post-PnR STA is hidden and reserved for grading. A task counts as closed when post-PnR WNS = 0 after interface, function and latency gates. — [arXiv 2609.23363](https://arxiv.org/html/2609.23363)
- Closure rates: GPT-5.4 53.3% (best), DeepSeek V4 Pro 40.0%, Kimi K2.6 and Claude Sonnet 4.6 about 40%, DeepSeek V4 Flash 33.3%, MiniMax M2.7 23.3%. No frontier 5.x or 6.x models were tested. — [arXiv 2609.23363](https://arxiv.org/html/2609.23363)

**PCBWorld (arXiv 2607.05915, v4 11 Sep 2026). Verified (arXiv HTML).**
- KiCad-engine PCB routing environment. It uses eight metrics: Clean Pass, Potential gain, Routability, DRV count, wirelength, vias, time and parse-fail. Splits are synthetic D2 plus real boards D3-A, D3-B and D3-C, divided by pad count. — [arXiv 2607.05915](https://arxiv.org/html/2607.05915v4)
- PCBWorld's own LLM results (interactive, @5): GPT-5.4 clean pass 0.65 on D3-A and 0.00 on D3-B. All LLM agents score 0.00 on D3-B. D3-C is described as a challenge split for future work, with no results reported. — [arXiv 2607.05915](https://arxiv.org/html/2607.05915v4)
- **Correction to the brief:** the "D3-C 0.400 for Claude Opus" figure comes from a different paper, PCBRouteAgent (arXiv 2611.08175), as reported in a secondary blog. That run used an unnamed Opus variant and scored 40% clean pass on 10 D3-C boards (4/10), against a 30% best baseline. It also scored 100% on D3-B and 94.9% on D3-A. I could not confirm that the variant was Opus 5.5. This is a routing-completion metric, not defect detection. — [explainx.ai blog on PCBRouteAgent](https://explainx.ai/blog/pcbrouteagent-llm-pcb-routing-kicad-agent-2026)

**HWE-Bench (arXiv 2604.14709, Apr to May 2026). Abstract verified.**
- 417 real historical bug-fix PRs from 6 open-source hardware projects (Verilog/SV/Chisel, RISC-V cores, SoCs, roots-of-trust). The agent fixes the bug in a container, and the project's own regression flow grades it. Seven LLMs were tested across four frameworks. The best agent resolved 70.7%: over 90% on small cores and under 65% on SoC-scale projects. — [arXiv 2604.14709](https://arxiv.org/abs/2604.14709)

**CVDP (NVIDIA, arXiv 2506.14074).** 783 problems in 13 categories, including debugging and spec alignment. Reference solutions are withheld. I found no published CVDP scores for Opus 5.x, GPT-6.x or Gemini 4. — [arXiv 2506.14074](https://arxiv.org/pdf/2506.14074)

**EDA-bench (GitHub EDA-bench/eda-bench).** 35 Harbor tasks to rebuild full KiCad projects with KiCad and ngspice in the agent container. The verifier runs offline in a separate container and checks connectivity, ERC/DRC, external I/O and a task-specific functional contract against a hidden reference project. The headline score is difficulty-weighted, from 1.0 to 5.0. The README does not describe it as similarity to the reference. The README gives no model scores. — [GitHub eda-bench](https://github.com/EDA-bench/eda-bench)

**PostEDA-Bench (arXiv 2605.06936).** 145 tasks on DRC repair and PPA. Search snippets put the best DRC success at about 36.7% and the best PPA-Multi at 20%. Not verified at the source. — [arXiv 2605.06936](https://arxiv.org/html/2605.06936v2)

**ChipAgents "build-a-chip-bench".** A secondary mention: top model Claude Fable 5.1 at 16.6%, and GLM-5.3 at 0. The article names weak understanding of performance constraints as the biggest failure. Not verified at the primary source. — [SemiEngineering](https://semiengineering.com/putting-ai-to-the-test/)

**Industry and vendor schematic-review material (no controlled frontier-model results):**
- AllSpice DRCY: a vendor arXiv paper and a trial claim 100% detection of injected errors plus 4 real issues missed by human review. These are vendor numbers, and the models are not named. — [AllSpice evaluation post](https://www.allspice.io/post/how-hardware-engineering-teams-evaluate-drcy), [arXiv 2603.15672](https://arxiv.org/pdf/2603.15672)
- E-Sharp "Probe" (Electronic Design, 10 Nov 2026), from a vendor. On one board it produced 16 rule hits. Six were relevant, four were real defects, and two of those were blocking. — [Electronic Design](https://www.electronicdesign.com/55417978)
- Open-source "claude-hardware-skills" PR: its scripted checks found 6/6 and 5/5 seeded defects on two boards. The author says the LLM reviewer agent itself has not been scored. — [GitHub PR](https://github.com/gabrielfrasantos/claude-hardware-skills/pull/12)

### Inferences
- PCBBench is the only source that gives defect-level, per-task outcomes for Opus 5.5 and GPT-6 Astra on PCB review and debug. It is the strongest evidence base for this project.
- The headline numbers in the brief were for different models or papers. The Arm figure is for Opus 5, not 5.5. The D3-C 0.400 is PCBRouteAgent, not PCBWorld. The 70.8% is GPT-6 Astra, not 6.2.

### Gaps
- I found no public results for GPT-6.2 Astra, Claude Fable 5.2 or Gemini 4 Argon/Neon on any complete hardware review benchmark.
- I could not get per-model numbers for the Analog Design Bench full paper or the HWE-Bench full paper.
- I could not find DAC, ICCAD or MLCAD 2026 proceedings entries, Siemens, Cadence, Synopsys, Flux, Quilter, Diode or JITX published seeded-defect studies, or a datasheet-QA benchmark with 2026 frontier results.

## Q2. Task formats, grading, and how false positives are controlled

### Takeaway
The benchmarks that measure finding defects use one of two grading methods. Some match a structured finding list against a seeded key (PCBBench review). Others ask for a binary verdict on matched buggy/clean pairs (RTLReviewBench). Both control "list everything" behaviour by including clean designs. Agentic verification studies (Arm) instead grade by fix-and-verify against the seeded list. The hidden-grader construction benchmarks (TicTacBench, EDA-bench) block self-checking by holding back the final check.

### Cited Findings
- PCBBench's review answer is structured findings (refdes, net, category). The tasks page describes the planned suite as about one in five designs being clean, so false alarms cost precision. A passing example finds a shared CC resistor that works in only one cable orientation and a missing EN RC delay, and does not flag the correct ESD array. Planned seeded types: swapped UART, missing pull-up, LDO in dropout, a SOT-23 pinout variant, a capacitor voltage rating below its rail, and a floating strapping pin. — [PCBBench tasks](https://pcbbench.org/tasks)
- In the current pilot data, 4 of the 16 review tasks are clean boards: c3-devkit-clean, esp32s3-usbc-clean, promini-clean and tp-s3-clean. They score 0 if failed. Seeded tasks get partial credit (for example 0.8 or 0.667), but a partial score is still a fail. The site does not publish the exact score formula or pass threshold. — [pilot.json](https://pcbbench.org/data/pilot.json); [methodology](https://pcbbench.org/methodology) (no formula given)
- PCBBench gate levels L0 to L3 are recorded for every attempt but are not defined anywhere on the site. — [methodology](https://pcbbench.org/methodology)
- RTLReviewBench uses paired buggy/correct siblings and reports miss rate and false-rejection rate separately. Abstentions count as wrong, and pair accuracy is also reported. — [arXiv 2611.21678](https://arxiv.org/html/2611.21678)
- In the Arm study, the agent iterates to its own sign-off, and the score is the detected fraction of 806 seeded bugs. False positives were not reported. — [SemiEngineering](https://semiengineering.com/putting-ai-to-the-test/)
- TicTacBench hides post-PnR STA from the agent, and EDA-bench grades in a separate offline verifier with a hidden reference project. Both stop the agent from running the pass/fail check itself. — [arXiv 2609.23363](https://arxiv.org/html/2609.23363), [GitHub eda-bench](https://github.com/EDA-bench/eda-bench)

### Inferences
- A seeded-key match plus clean controls is the established pattern for fair review tasks. PCBBench's 25% clean share shows that clean controls do separate models.

### Gaps
- PCBBench's review score formula, pass threshold and briefs are not published, and neither are the RTL designs from the Arm study.

## Q3. Which defects or task items did the top models miss, and what makes them hard?

### Takeaway
PCBBench gives the clearest picture. Opus 5.5 and GPT-6 Astra miss few seeded electrical defects, and their review failures are concentrated in a few areas. One is false alarms on clean boards. Another is two tasks on one board (tp-s3-io and tp-s3-power) where the best models got 0 at gate L0. A third is a single mode-dependent debug task (sleep current) that every GPT-6.x model failed while both Claude models passed. Layout and end-to-end board tasks fail far more often than review does. Across studies, the hard classes are data-path and encoding corner cases, ambiguous specs, quantities the agent never measures (current capacity, geometry), and global or ordering constraints in routing.

### Cited Findings
**PCBBench per-task outcomes (my tabulation of pilot.json across the 8 complete-run models):**
- Claude Opus 5.5 failed 3 review tasks:
  - promini-clean: score 0, a false alarm on a clean board.
  - review-tp-s3-io: 0, gate L0.
  - review-tp-s3-power: 0, gate L0.

  — [pilot.json](https://pcbbench.org/data/pilot.json)
- GPT-6 Astra failed 3 review tasks:
  - c3-devkit-buses: 0.8.
  - c3-devkit-clean: 0, a false alarm on a clean board.
  - tp-s3-io: 0, gate L0.

  — [pilot.json](https://pcbbench.org/data/pilot.json)
- Hardest review tasks, as models passing out of 8:
  - c3-devkit-buses 2/8 (most failures partial, 0.67 to 0.8)
  - tp-s3-io 2/8 (both Opus 5.5 and Astra scored 0)
  - gigabit-usb 3/8
  - tp-s3-clean 3/8
  - tp-s3-power 3/8

  Clean-board controls: esp32s3-usbc-clean 8/8, c3-devkit-clean 4/8, promini-clean 4/8, tp-s3-clean 3/8. So 13 of 32 clean-board attempts were failed false alarms. Weaker GPT models (gpt-6-sol 6/16) failed 3 of 4 clean boards. — [pilot.json](https://pcbbench.org/data/pilot.json)
- Debug suite: 5 of 6 tasks were passed 8/8 by every complete-run model, including a no-boot fault, slow I2C, a high rail, a USB2-only failure and a high Qwiic rail. debug-tp-s3-sleep-current was passed only by Opus 5.5, Sonnet 5.5 and two other models. GPT-6 Astra, GPT-6.1 Sol, GPT-6 Sol and GPT-6.1 Terra all failed it at L1 with score 0. — [pilot.json](https://pcbbench.org/data/pilot.json)
- Layout tasks:
  - layout-switchnsense-route and layout-uext-esp32-power: 0/8.
  - bms5s-control-place and mppt2420rc-route: 1/8.
  - Opus 5.5 and Astra each pass 5/12, but on different tasks. Opus passes the bms5s, mppt and lora routing tasks, and Astra passes the esp32c5 and uext-esp32c3 ones.
  - Almost all layout failures score 0 at L0 or L1, an all-or-nothing outcome.

  — [pilot.json](https://pcbbench.org/data/pilot.json); [results page](https://pcbbench.org/results)
- End-to-end boards: buck-24v-5v-3a and lipo-charger-usbc were 0/8. Many attempts stall at exactly 0.458 at L2, which suggests a common partial gate. — [pilot.json](https://pcbbench.org/data/pilot.json)
- The site publishes no defect-level reasons for these failures. It does flag that review prompts overstate ESD requirements, which may affect false alarms. The project's own earlier reading of this data, per the repo commit history, is that recorded failures are budget stops and catalogue lookups rather than electrical checks. I could not confirm that at the source, because gate levels are undefined there. — [PCBBench](https://pcbbench.org)

**Other studies:**
- Arm study: misses were high on the ECC memory, GPIO and AXI DMA designs. They clustered in data-path, encoding logic and functional corner cases, described as intent-level bugs that a stuck-at fault model would not catch. Some misses came from ambiguous specs where the agent never asked for clarification and declared sign-off anyway. All three models reached 100% of their self-chosen coverage goals while bugs remained. — [SemiEngineering](https://semiengineering.com/putting-ai-to-the-test/)
- RTLReviewBench:
  - Real LLM-made bugs were missed about 3x as often as synthetic mutants on the same designs: 28 of 504 against 9 of 504, p<0.001.
  - Among mutants, the most-missed operators were swapped ternary branches (5.0%) and flipped reset polarity (4.2%). Off-by-one literals were 2.8%, and swapped logical operators 0%.
  - Long multi-block sequential designs triggered the most false rejections.
  - Six pairs with simulator artifacts (explicit delays, time-zero behaviour) had caused half the misses before an audit.

  — [arXiv 2611.21678](https://arxiv.org/html/2611.21678)
- AnalogLayoutWorld:
  - GPT-6 Astra's VCO layouts passed DRC, LVS and simulation but had aspect ratios of 22.6 to 26.3 against a limit of 4. These geometry and morphology constraints account for most of the GPT gap between simulation and acceptance.
  - In one LDO layout, ten via3 cuts could carry about 4.8 mA against a 30 mA load, and the functional tests did not catch it. This is a current-capacity defect invisible to the provided checks.
  - Post-layout simulation is the stage with the lowest pass rate for every configuration.

  — [arXiv 2611.16991](https://arxiv.org/html/2611.16991)
- PCBRouteAgent on large boards:
  - A bad global allocation cannot be fixed by local retries. For example, routing sensor power first without reserving pad access blocked later clock and data vias.
  - One board reached 84 of 86 connections with 2 nets left open.

  Secondary source. — [explainx.ai](https://explainx.ai/blog/pcbrouteagent-llm-pcb-routing-kicad-agent-2026)
- TicTacBench failure modes:
  - "Unsound acceptance": agents accept weakly converged pre-PnR results that then fail the hidden post-PnR check.
  - "Unsound exploration": repeated, ineffective edit-and-STA loops.
  - Every agent degraded the area-delay product, by 2.5% to 11.9%.

  — [arXiv 2609.23363](https://arxiv.org/html/2609.23363)
- HWE-Bench traces failures to three stages: fault localization, hardware-semantic reasoning, and coordinating edits across RTL, config and verification files. Difficulty tracks project scope and bug type more than code size. — [arXiv 2604.14709](https://arxiv.org/abs/2604.14709)
- An industry vendor article lists failure modes of general LLMs in schematic review:
  - Describing the wrong part variant or package, for example a suffix that changes startup behaviour or a pinout that differs by package.
  - Mixing up datasheet conditions when table structure is lost in extraction, for example absolute maximum against recommended limits.
  - Filling gaps from general knowledge.

  These are anecdotal, with no measured rates. — [Electronic Design](https://www.electronicdesign.com/55417978)
- A Hacker News commenter on an LLM schematic checker reported the model wrongly assuming that external supply and battery share an input path. Masala-CHAI reports GPT-4o assuming that crossing wires are connected. Both are anecdotes. — [HN thread](https://news.ycombinator.com/item?id=46080737), [Masala-CHAI](https://arxiv.org/pdf/2411.14299)

### Inferences
- The best-supported defect properties that trip up top models are these, in order of evidence strength:
  1. Mode-dependent behaviour. Sleep current is the only PCBBench debug task that splits frontier models, and it splits them sharply by vendor.
  2. Quantitative limits that the provided checks do not test: via current capacity and aspect ratio in AnalogLayoutWorld, and performance constraints in build-a-chip-bench.
  3. Data-path, encoding and corner-case intent bugs, plus spec ambiguity resolved silently (Arm).
  4. Global ordering and resource constraints in layout.
- The clean-board false-alarm rate in PCBBench (13/32) shows the cost of over-flagging. A task built on a hidden subtle fault therefore also needs clean controls, or a precision penalty, to stay fair and discriminating.
- tp-s3-io and tp-s3-power (both 0 for Opus 5.5) sit on the same board as the sleep-current debug task. That board looks like the richest source of discriminating items, but the defect contents are not public.

### Gaps
- No public source names the seeded defects in the PCBBench tp-s3 or c3-devkit review tasks, or says why they were missed. Briefs and grader are not released.
- I found no published failure taxonomy that classifies items by "absent rather than wrong", "needs a datasheet parameter" or "cross-sheet".

## Q4. Human baselines

### Takeaway
None of the benchmarks above reports a human engineer baseline on the same tasks.

### Cited Findings
- No human baseline is reported for PCBBench (methodology page), the Arm study, AnalogLayoutWorld or TicTacBench. — [PCBBench methodology](https://pcbbench.org/methodology), [SemiEngineering](https://semiengineering.com/putting-ai-to-the-test/), [arXiv 2611.16991](https://arxiv.org/html/2611.16991), [arXiv 2609.23363](https://arxiv.org/html/2609.23363)
- The only human comparison is a vendor claim that AllSpice DRCY found 4 issues that had already passed human review. — [AllSpice](https://www.allspice.io/post/how-hardware-engineering-teams-evaluate-drcy)

### Gaps
- No engineer catch rate or time-to-find data exists for any seeded-defect hardware task in this period.

## Q5. Does more time or effort close the gap?

### Takeaway
The evidence is mixed. More time and reasoning help on construction tasks with electrical closure (Analog Design Bench). On review tasks, systematic misses do not go away with more reasoning or sampling (RTLReviewBench, Arm). All PCBBench runs were already at max reasoning.

### Cited Findings
- In Analog Design Bench, longer time budgets and higher reasoning effort improve pass rates. General skill documents give little benefit or hurt. A task-matched reference topology raised DeepSeek V4 Pro by 18.7 points but mainly sped up GPT-5.6 Sol. — [arXiv 2609.33356](https://arxiv.org/abs/2609.33356)
- RTLReviewBench findings on reasoning:
  - Reasoning-first output order helped short-answer models by 11 to 16 points, mostly by reducing false rejections.
  - Extended thinking left Claude Haiku 5.5's accuracy unchanged.
  - Five-sample majority vote did not help, because the errors were systematic.
  - Short-answer models were overconfident; Gemma 4 gave full confidence on 224 of 228 modules.

  — [arXiv 2611.21678](https://arxiv.org/html/2611.21678)
- In the Arm study, models had no time limit and still declared sign-off with about 20% of bugs undetected. — [SemiEngineering](https://semiengineering.com/putting-ai-to-the-test/)
- TicTacSkill, a procedure document, raised closure modestly: GPT-5.4 from 53.3% to 56.7% and MiniMax from 23.3% to 36.7%. — [arXiv 2609.23363](https://arxiv.org/html/2609.23363)
- In AnalogLayoutWorld, GLM-5.3 Flash hit the 3-hour limit in 51 of 120 attempts, while GPT-6 Astra never did and used fewer tokens per task (11.2M against 34.5M). — [arXiv 2611.16991](https://arxiv.org/html/2611.16991)
- Every PCBBench complete run used "max" reasoning, so its failures already reflect the highest effort setting. — [pilot.json](https://pcbbench.org/data/pilot.json)

### Inferences
- Misses that come from the agent never asking the right question survived unlimited time in the Arm study and multi-sampling in RTLReviewBench. Examples are an unchecked mode, a silently resolved ambiguity, and a quantity the provided tests do not exercise. Defects of that kind are the most likely to stay robust as effort increases.

### Gaps
- No study varies effort for Opus 5.5, GPT-6.x Astra or Gemini 4 on a review task.
