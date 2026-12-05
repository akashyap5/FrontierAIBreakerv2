# Attempt budget for the four analog tasks

Use one budget across all four tasks. The existing $8.25 and 80 turns measure how often an agent can deliver a passing circuit at that price. For an engineering comparison, give each agent 120 replies and two hours on the same two-CPU pod. Keep a common $45 spending ceiling. Count one model reply as one turn across harnesses, including hand-in replies. A reply can launch a batch of simulations.

## Where the current budget binds

- **Neon usually runs short of turns.** GEN-A6 twice hit the turn limit under $5.50. Four of seven passing Neon rollouts still failed their turn-60 checkpoint, although GEN-A3 already passed by turn 30. GEN-B5 hit the dollar limit at turn 75 ($8.95 recorded). GEN-B1’s passing submission cost $8.63, so it cannot establish a pass within $8.25. Astra’s 17-turn, $0.51 GEN-A2 pass shows how much the path to a solution can vary.
- **Fable likely runs short of dollars.** At the stated $8/$40 per million input/output tokens, context length and caching matter. The only Fable trace spent $2.06 in six turns. At that rate $8.25 buys 24 turns and 120 turns cost $41.20. The $45 ceiling allows modest headroom. Six turns give little confidence about late-session costs.
- **Cheap open-weight models usually reach the turn cap first** among the three proposed limits. Mistral hit it on GEN-B5 for $0.41. Some GLM traces exhausted output tokens earlier. Slow inference or repeated full sweeps can make elapsed time bind for any model.

## Minimum credible work

These are planning estimates for a competent solver. Allow roughly 15–25 replies to build and debug benches, 4–7 per design revision to edit, simulate and diagnose, and 5–10 for final checks and hand-in. Each targeted sweep tests selected operating extremes. Allow one full validation and a second if a fix is needed. The builders also wrote graders and tested controls, work excluded here.

| Task | Evidence from the builder | Estimated revisions / targeted sweeps / turns |
|---|---|---|
| BGR-1 | d4 started across corners but missed headroom and 100 kHz supply rejection. The tuned design also needed 30 start-up transients and 40 mismatch seeds. | 4–6 / 3–5 / 45–75 |
| CMP-1 | Both single-polarity inputs missed a common-mode extreme. A complementary prototype still missed cold delay. Full validation covered 91 decision sequences and 30 offset seeds. | 4–7 / 3–5 / 55–85 |
| CP-1 | refA5 still missed the 2% mismatch limit. Bias tuning reached refA7, checked across 45 DC corners, nine transient corners and 20 seeds. | 5–7 / 3–5 / 45–75 |
| TIA-1 | The builder revised gain, hot-corner bias, noise decoupling and overload recovery before validating 31 corners in 134 seconds. | 4–6 / 2–4 / 35–65 |

Eighty turns leaves room on the TIA path but little for a mistaken topology or bench on CMP-1. Two comparator validations alone take about 18 minutes. Split long sweeps into batches below the 300-second command limit. Charge simulation time to the solver clock and run the independent grader afterward. Grader runtime alone poorly predicts the work of diagnosing a failing corner.

Report full-spec pass rate under the declared limits, actual spend, turns, elapsed time and the binding limit. Analog Design Bench reports pass rates over two-hour attempts. Terminal-Bench enforces published timeouts for comparable scores. [Analog Design Bench](https://arxiv.org/abs/2609.33356) · [Terminal-Bench](https://www.tbench.ai/news/leaderboard-integrity-and-timeouts)

Preserve all $8.25/80 verdicts under their original protocol, including budget failures. Score the new protocol with fresh attempts and publish it separately. At the first cap, freeze and grade the workspace. Only a design already passing at cutoff earns a pass. A verified infrastructure fault voids the trial.

RECOMMENDATION: 45 USD, 120 turns, 2 hours per attempt
