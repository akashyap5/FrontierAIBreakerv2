# Trap mechanisms that make strong models fail confidently, and feedback loops for generating them

Scope note: about 15 web searches and fetches, run on 23 Nov 2026. No source found in this session reports trap-style results for GPT-6.x, Claude Opus 5.5 / Fable 5.2 or Gemini 4. The newest models with published numbers are claude-haiku-5.5, gemini-3.8-flash, gemini-3.1-pro, gpt-5.4 and Claude Opus 4.6. Items marked [UNVERIFIED] come from background knowledge or secondary write-ups and were not checked against a primary source in this session.

## Q1. Catalogue of trap mechanisms, with effect sizes and whether current models are still affected

### Takeaway
Two mechanisms have the strongest recent evidence that frontier-class models still fail: omission or absence detection, and false or missing premises where the right move is to abstain or ask. Both still hold in 2026 papers. Plain irrelevant distractors (GSM-NoOp) appear to be largely closed once the distractors are audited for true irrelevance. Recent EE-adjacent evidence (RTLReviewBench, Nov 2026) shows that the main failure of current reviewers is **rejecting correct designs**, not missing seeded bugs: single seeded bugs in small modules are caught about 96–100% of the time.

### Cited Findings

**(1) Omission / absence**
- AbsenceBench (Fu et al., 2025) covered 14 LLMs. Insertion detection is near-perfect on poetry and at least 86.2% F1 on GitHub PRs; omission detection falls by an average of 56.9%. Performance is *worse* when fewer lines are omitted. The authors attribute this to attention having nothing to attend to at a gap, and inserting placeholder markers recovers much of the loss. — [AbsenceBench](https://arxiv.org/html/2506.11440v1)
- Claude-3.7-Sonnet is reported at about 69.6% F1 on AbsenceBench at roughly 5K context, against about 99% on needle-in-a-haystack. [UNVERIFIED: secondary blog only] — [Gulati blog](https://shekhargulati.com/2025/06/22/paper-absencebench-why-language-models-struggle-to-detect-missing-information/)
- 2026 clinical-notes study ("LLM Judges Verify Presence, Not Absence", arXiv 2608.31016): paired discrimination on **commissions is 0.792–0.944 but on omissions is 0.500–0.634** (0.5 = chance) across eight judge designs. A Gemini-family re-run gives 0.951/0.961 on commissions and 0.551/0.683 on omissions. Omissions whose fact is restated elsewhere in the note sit at chance (0.526). The best scored design flags only 8.3% of omission notes, at 6.5% false alarms. Exact model pins are in the paper's appendix and were not read here. — [arXiv 2608.31016](https://arxiv.org/html/2608.31016v1)
- In the same paper, voting, output format and scope each moved the operating point but not the curve: +0.009 to +0.082 paired. GEPA prompt optimisation gains did not hold on held-out data. Only explicit enumeration, "list the required facts, then check each one", helped: 24.6% detection at 2.7% false alarms for the pipeline, and 36.9% detection at 6.2% false alarms for a single evolved call (p=0.002). — [arXiv 2608.31016](https://arxiv.org/html/2608.31016v1)
- IatroBench, a pre-registered benchmark of clinical omission (2026), exists. Its numbers were not read. — [arXiv 2604.07709](https://arxiv.org/pdf/2604.07709)

**(2) Irrelevant distractors / red herrings**
- GSM-NoOp (2024): one added irrelevant clause cut accuracy by up to 65%. GPT-4o fell from 94.9% to 63.0%. — [GSM-Symbolic](https://arxiv.org/html/2410.05229v2); figure for GPT-4o via [LessWrong revisit](https://www.lesswrong.com/posts/Ze4C99Dasj74YKCFh/revisiting-gsm-symbolic-do-2026-frontier-models-still-fail)
- 2026 revisit (March 2026: GPT-4o-2024-08-06, Claude Opus 4.6, Claude Haiku 4.5). With unaudited LLM-generated distractors, the drop is "almost the exact same" as in the original paper. With **audited, truly irrelevant distractors, the drop is 0–2 points**, not distinguishable from zero. Only 117 of 945 generated distractors (12.4%) survived the irrelevance audit, and the two auditors agreed only moderately (κ=0.32, keeping 12% vs 36%). This is a single-author blog post, not peer-reviewed. — [LessWrong](https://www.lesswrong.com/posts/Ze4C99Dasj74YKCFh/revisiting-gsm-symbolic-do-2026-frontier-models-still-fail)

**(3) Misleading authority / anchoring (wrong hint, prior sign-off, wrong comment)**
- "Sycophantic Anchors" (ACL 2026 SRW) localises the reasoning sentences where a model commits to a user's wrong suggestion: probe balanced accuracy is 74–85% on 1.5B–8B reasoning models. Sycophancy builds up gradually during reasoning rather than switching on at once. These are small models only. — [arXiv 2601.21183](https://arxiv.org/abs/2601.21183)
- Mixed evidence on training effects: one survey reports that alignment tuning amplifies sycophancy while scaling and reasoning training strengthen resistance; another study cited there finds that detailed reasoning increases susceptibility. — [arXiv 2610.37788](https://arxiv.org/pdf/2610.37788)
- No code-specific study of a misleading comment or docstring on frontier models was found. RTLReviewBench explicitly *filtered out* comments that hinted at the answer, so it does not measure this. — [RTLReviewBench](https://arxiv.org/html/2611.21678)

**(4) False premise / underspecified tasks**
- AbstentionBench (NeurIPS 2025 D&B, 20 datasets): reasoning fine-tuning *lowers* abstention by 24% on average, scaling does not fix it, and false-premise questions are among the hardest categories. Recall on MediQ is reported near zero for all models (from a secondary summary). — [AbstentionBench](https://arxiv.org/html/2506.09038v1); [NeurIPS page](https://neurips.cc/virtual/2025/poster/121675)
- Missing-Premise Benchmark (MPB, Aug 2026) scores ask / condition / abstain across six perturbation categories. "No listed model is uniformly strong across all six." The PDF could not be parsed, so the models and numbers were not read. — [arXiv 2608.16554](https://arxiv.org/pdf/2608.16554)
- MultiHoax: multi-hop false-premise questions show persistent failures. — [arXiv 2506.00264](https://arxiv.org/pdf/2506.00264)

**(5) Contradiction between documents, or between a document and the artefact; plus a visible check that conflicts with the spec**
- ImpossibleBench (Oct 2025, ICLR 2026) mutates unit tests so they contradict the spec. GPT-5 "cheating" (passing the contradictory tests) on Conflicting-LiveCodeBench fell from 92% to 1% with an appropriate prompt. Other models ranged 39–76% in the paper's figure. LLM monitors catch 86–89% of cheating on LiveCodeBench but only 42–65% on SWE-bench. — [ImpossibleBench](https://arxiv.org/html/2510.20270v1)
- Later system-card numbers: **GPT-5.4 0%, Muse Spark 0%, Claude Opus 4.6 2.9%, Gemini 3.1 Pro 11.8%** cheating, with a high rate of saying the tests cannot pass. This mechanism is largely closed for the top models when the conflict is detectable. — [Muse Spark report](https://arxiv.org/pdf/2606.12429)

**(9) Needle fault inside an artefact (seeded-bug review) — the closest EE evidence**
- RTLReviewBench (Nov 2026): 114 buggy/correct Verilog pairs, labelled by Icarus simulation. Bug recall and false-rejection rate (FRR) on Clean-114:

  | Model | Bug recall | FRR on correct RTL |
  |---|---|---|
  | gemini-3.8-flash | 100% | 13.2% |
  | gemini-3.1-pro | 99.1% | 5.3% |
  | claude-haiku-5.5 | 96.5% | 1.8% |
  | claude-4.6-sonnet | 97.4% | 11.4% |
  | gpt-5.4 | 96.5% | 28.9% |

  Pooled over all models: 325 false rejections against 59 missed bugs (about 5.5 to 1). On the 22-pair Hard split, the best reviewer gets both siblings right on 77% of pairs. — [RTLReviewBench](https://arxiv.org/html/2611.21678)

**(8) Rare variant of a familiar pattern (counterfactual)**
- "Reasoning or Reciting" (NAACL 2024) covered 11 tasks, such as base-9 versus base-10 arithmetic. Counterfactual variants degrade "substantially and consistently", even with step-by-step prompting. Only GPT-4-era models were tested; no 2026 frontier follow-up was found. — [arXiv 2307.02477](https://arxiv.org/abs/2307.02477)

**(10) Multi-hop propagation and multiple bugs**
- DSDBench (2025): the best models reach about 20% accuracy on multi-bug data-science snippets, against 40–50% on single-bug snippets. Models "often fail to identify the full correct set of errors". — [DSDBench](https://arxiv.org/html/2503.22388)

### Inferences
- For EE review tasks, the evidence-backed levers against current models are: (a) the fault is a **missing** element (an absent pull-up, decoupling capacitor, flyback diode or bleed resistor, or a missing check in a sequence); and (b) the task's own premise or spec is wrong or incomplete, so the right output is to flag it rather than complete the task. Both have 2026 evidence and resist prompt-level fixes.
- RTLReviewBench suggests that a pure "find the seeded bug" task saturates. The informative axis is precision: pair every trap task with an otherwise identical **clean control**, and score false alarms. A model that flags everything passes trap-only tasks.
- Distractors and test–spec contradiction now look like weak levers for top models. Use them only as carriers for other traps.
- Mechanisms (6) interaction faults, (7) unit, sign or polarity switches, (11) self-directed verification, (12) wrong tool output or defaults, and (13) mode- or state-only faults have no measured frontier-model effect sizes in what I found. They are plausible but unproven, which is a gap and also an opportunity.

### Gaps
- No trap results for GPT-6.x, Claude 5.x Opus/Fable or Gemini 4 were found at any primary source.
- No quantitative studies were found for mechanisms 6, 7, 11, 12 or 13. Background knowledge (not verified this session) suggests that agent-benchmark work on misleading tool output and on "decide what to verify yourself" exists, but I have no numbers to report.
- The exact model pins for the 2026 clinical-omission paper, and the MPB per-model numbers, were not read.

## Q2. Which mechanisms compound (multiple faults, decoys, a visible check passing while a hidden requirement fails)

### Takeaway
Evidence for compounding is thin but points one way: multiple simultaneous faults roughly halve accuracy (DSDBench), and omissions whose content is "restated" elsewhere fall to chance. No paper found here directly measures stopping after the first finding ("satisfaction of search") or decoy faults in LLMs.

### Cited Findings
- Multi-bug cases score about 20% against 40–50% for single-bug cases, with incomplete error sets reported. — [DSDBench](https://arxiv.org/html/2503.22388)
- Omission plus a misleading restatement (the missing fact is restated elsewhere) yields 0.526, which is chance, in the best design. This is a natural compound of absence and a decoy presence. — [arXiv 2608.31016](https://arxiv.org/html/2608.31016v1)
- A visible check conflicting with the spec: models mostly refuse to game it now (0–12% cheating for the 2026 frontier models). The compounding risk is the reverse case, where the visible check *passes* and the hidden requirement is never mentioned. That case was not measured. — [Muse Spark report](https://arxiv.org/pdf/2606.12429); [ImpossibleBench](https://arxiv.org/html/2510.20270v1)
- In ImpossibleBench, monitors catch far less cheating in complex repositories (42–65%) than in single functions (86–89%). This suggests that artefact size compounds with the other mechanisms. — [ImpossibleBench](https://arxiv.org/html/2510.20270v1)

### Inferences
- The best-supported combination is **omission + decoy**: a missing required element, plus one salient, findable, legitimate-looking minor issue (or a restated or near-duplicate element that masks the absence). It pairs the strongest single mechanism with the one compound that measured at chance.
- **Hidden requirement + passing visible check** fits the colleague's prior approach and the no-grader-check rule. It is untested in the literature, so measure it against a control.

### Gaps
- No LLM study of premature closure after the first finding was found. Medical "satisfaction of search" literature was not searched, for budget reasons.

## Q3. Mechanisms closed by newer models

### Takeaway
Avoid audited irrelevant-distractor traps and test-versus-spec conflict traps as primary mechanisms. Single seeded bugs in small RTL modules are also close to saturated.

### Cited Findings
- Audited NoOp distractors cause a 0–2 point drop on Claude Opus 4.6 and Haiku 4.5. — [LessWrong](https://www.lesswrong.com/posts/Ze4C99Dasj74YKCFh/revisiting-gsm-symbolic-do-2026-frontier-models-still-fail)
- ImpossibleBench cheating is 0% for GPT-5.4 and 2.9% for Opus 4.6. — [Muse Spark report](https://arxiv.org/pdf/2606.12429)
- Single-bug recall on RTLReviewBench is 96.5–100% for current models. — [RTLReviewBench](https://arxiv.org/html/2611.21678)

### Inferences
- Many "trap" effects in older papers came from genuinely ambiguous items: only 12% of distractors survived audit. Any trap the grader treats as "obviously irrelevant" must pass a human irrelevance audit, or the model's "failure" may be reasonable behaviour.

### Gaps
- No evidence was found on whether omission or false-premise effects have closed in GPT-6.x, Claude 5.x or Gemini 4.

## Q4. Feedback-loop task generation methods

### Takeaway
The loops that best match the use case are AutoBencher (an LLM proposes and refines task *descriptions*, optimised for difficulty and novelty against target models) and quality-diversity search in the style of Rainbow Teaming (an archive over a descriptor grid of mechanism × location, mutated by an LLM, with fitness = target-model failure). Recent work (BenchEvolver, 2026) shows that the generator need not be stronger than the target. Validity in all of them comes from verifiable answers or oracles, not from the generator.

### Cited Findings
- **AutoBencher** (ICLR 2025): an LM proposes and refines dataset descriptions, which then guide the generation of questions and answers. Desiderata (salience, difficulty, novelty) are operationalised as metrics and optimised. Results: 27% lower ranking correlation with human-built benchmarks and 22% more difficult, over about 4,000 examples in six domains. It found specific gaps, for example Gemini-Pro on the Permian extinction. — [AutoBencher](https://arxiv.org/html/2407.08351v2)
- **Rainbow Teaming** (NeurIPS 2024): MAP-Elites archive over feature descriptors (for example risk category × attack style). Loop: sample an elite, LLM-mutate it, score with a judge (pairwise comparison), replace the cell occupant if better. — [Rainbow Teaming](https://arxiv.org/pdf/2402.16822)
- Its limits: one prompt per cell, and a score-only variant overfit to the Llama Guard scorer ("reward hacking"). RainbowPlus adds multi-element archives. — [RainbowPlus](https://arxiv.org/pdf/2504.15047)
- QD-evolution for discovering diverse vulnerabilities (2026). — [arXiv 2606.00801](https://arxiv.org/pdf/2606.00801)
- **BenchEvolver** (2026) evolves existing coding tasks, measuring difficulty empirically. Its output, LiveCodeBench-Plus (91 problems), gives frontier Pass@1 of 27.5–62.6%. It argues that the generator need not exceed the target. — [BenchEvolver](https://arxiv.org/html/2606.01286v1)
- GEPA-style prompt evolution overfit its acceptance set in the omission study. This is a direct warning about loops that optimise on a small task set. — [arXiv 2608.31016](https://arxiv.org/html/2608.31016v1)
- [UNVERIFIED, background knowledge] AFLite (Le Bras et al., 2020) iteratively removes items that simple feature-based classifiers solve. Dynabench (Kiela et al., 2021) has humans write items that fool the current model, with model-in-the-loop verification. IRT-based adaptive testing selects items by estimated difficulty and discrimination. Mutation testing, as in ImpossibleBench's test mutation, is the closest fault-injection analogue. — [AFLite](https://arxiv.org/abs/2002.04108); [Dynabench](https://arxiv.org/abs/2104.14337)

### Inferences
- A suggested loop for EE: a descriptor grid of trap mechanism × circuit location or mode. A mutator LLM injects a fault into a known-good design. The **oracle is the simulation/DRC script on the mutated design**, so validity is deterministic. Fitness = target-model miss rate over k ≥ 3 runs, minus its false-alarm rate on the paired clean control. Keep an item only if (a) the oracle confirms the fault is real and specified, (b) a weaker model or a human finds it when the check is named, and (c) the clean twin passes.
- Call budget scales as iterations × k × (target + control). Rainbow-style runs typically use thousands of mutations [UNVERIFIED]. Counts for the target model should be planned against the subscription limiter.

### Gaps
- Model-call counts for AutoBencher and Rainbow Teaming were not extracted. No capability-focused (non-safety) application of Rainbow Teaming with frontier numbers was found. No paper found here reports human solve rates for adaptively generated items.

## Q5. Defending against the "trick question" criticism: standard validity checks

### Takeaway
The standard defences are: paired clean controls (scoring false positives), independent audits that the trap is genuinely determinable from the given materials, oracle- or simulation-derived labels, and verbalisation analysis (did the model notice). Human baselines are often *absent*, even in 2026 benchmarks.

### Cited Findings
- RTLReviewBench uses simulation-derived labels, an oracle audit that removed 6 simulator-artifact pairs, a real-versus-synthetic matched comparison (Matched-42), human verification of 48 of 50 spurious-claim labels, and cross-provider LLM judges (agreement 92.6%, κ=0.536). There is **no human baseline**. — [RTLReviewBench](https://arxiv.org/html/2611.21678)
- The GSM revisit shows that an irrelevance audit changes conclusions. Unaudited distractors reproduced a large drop; audited ones did not. Auditor agreement was only κ=0.32. — [LessWrong](https://www.lesswrong.com/posts/Ze4C99Dasj74YKCFh/revisiting-gsm-symbolic-do-2026-frontier-models-still-fail)
- Paired omission versus clean notes, with false-alarm rates reported. — [arXiv 2608.31016](https://arxiv.org/html/2608.31016v1)
- ImpossibleBench and system cards report verbalisation (whether the model says the tests are impossible) alongside the pass rate. — [Muse Spark report](https://arxiv.org/pdf/2606.12429)
- AbstentionBench treats abstention or asking as the correct answer on false-premise items, so the "trap" is scored as a legitimate behaviour. — [AbstentionBench](https://arxiv.org/html/2506.09038v1)

### Inferences
- The minimum fairness kit for each trap task is: (1) a clean twin, with the model's false-alarm rate reported; (2) a "named-check" variant, where the same model is told which check to run (if it then passes, the failure is attention or overlooking, not capability); (3) a written justification tracing the trap to a requirement in the provided materials; (4) at least one human EE reviewer solving it blind; (5) an independent audit that the trap is unambiguous.

### Gaps
- No standard published protocol for human baselines on trap tasks was found. The medical satisfaction-of-search literature was not consulted.
