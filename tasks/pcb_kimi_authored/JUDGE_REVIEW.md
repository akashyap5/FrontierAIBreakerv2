# Judge review: Kimi K3.1 Pro authored PCB task (run 20261201-204205-train)

Kimi K3.1 Pro (moonshotai/kimi-k3.1-pro) authored this task through our harness from `tasks/_kimi_author_pcb/bundle`
(152 turns, $3.23 solver + $0.06 judge). Files in this folder are its `pcb_task/` deliverables, pulled from the
rollout's `final_files`. `judge_go_around.py` is mine.

## Verdict: NOT READY (the lever does not bind)

The claimed lever: three 1.0 mm-pitch via columns leave one-trace channels, so the pair must split to cross them.
But the only obstacles on L5 are 30 GND vias in one block (x 10-12, y 7-16) on a 32 x 24 mm board; BGA pads are on
F.Cu only. A pair routed around the block (below y = 16.2, coupled at 0.07 / 0.30 mm) never meets a channel.

`judge_go_around.py` builds that route (45-degree corners, two 45-degree length bumps on N because the balls are
2 mm apart) and grades it with Kimi's own grader in a pod: **PASS** on every check, coupled fraction 0.65 (limit
0.15), skew 0, median Zdiff 100.2 ohm, DRC clean, unsupported copper 0. Reference and alternate regrade to the same
values Kimi recorded (deterministic).

Kimi's proof (`probes/reach.py`, `probes/corridors.py`) tested only the channels between vias, never a strip
spanning the board: the same mistake as PKG-SI-1 v2.

## Other findings

1. The prompt gives the lever away: "The pair is intended to cross the BGA via field", "Do not assume a via-to-via
   channel can carry two traces", "A short uncoupled, locally compensated escape is acceptable".
2. Controls: only reference, alternate and `neg_stub` shipped. Skew, sharp-corner and wrong-layer negatives are coded
   in `board_gen.py` but were dropped because they tripped other checks (the `sharp` fault is applied twice).
   AUTHOR_REPORT says so honestly.
3. Unrealistic board: a real 1.0 mm BGA has a via per ball across the field; here 142 balls have no via and the
   "via field" is one GND block.
4. The 15 % coupled-fraction floor is weak (reference 0.20, go-around 0.65).

## What was good

Every graded rule is in `oracle_src/REVIEW_RULES.md` and stated in the prompt; the stackup and impedance windows are
physical; the grader builds and runs in our pod; the reference and an independently shaped alternate pass with
margin; the hand-back report states what was not done.

## Compared with Sonnet

Sonnet 5.5's first task (`tasks/pcb_bga_breakout_sonnet`) had a binding lever but a coupling knife-edge; its v2 was
fair. Kimi's is weaker: a non-binding lever and the hint in the prompt. Not worth paid solver runs as is.
Guide fix: `docs/TASK_AUTHORING_GUIDE.md` section 5 now requires the strip to span the board and a `neg_dodge`
control that must fail.
