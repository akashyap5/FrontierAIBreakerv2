# Fable 5.2 xhigh on CM4-STK-1 (Ergo-authored from scratch), 12-13/14

Two parts: 40 replies, $21.39 (paused at the plan limit), then resumed: 10 replies, $24.33 list. Finished on its own.
The loop recorded VOID: the launcher crashed after the session because run_claude_64k.sh was edited while it ran
(bash reads scripts as it runs). The bridge's exit /finish pulled the final board into out/deliverable.

Hand-grade of that board with the task grader: 136/138 pass. Only skew_DSI.CLK fails: 0.146 mm on 33.32 mm (0.44 %,
limit 0.1 %); data lanes 0.7-7.5 um. Fable reports 0.000 mm skew on all five pairs. Measured with pcbnew: CLK_P and
CLK_N track lengths are both 34.0332 mm (pad centre to pad centre, one via each). The grader's pair length (33.32 mm)
trims at the pads, so the 0.146 mm is where the two tracks end inside their pads. Convention question for the EE
reviewer: match to pad centres (KiCad's tuner, what Fable did) or to pad edges (the grader)?
