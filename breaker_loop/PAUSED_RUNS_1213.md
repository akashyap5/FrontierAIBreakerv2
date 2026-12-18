# Runs paused 12-13 night for the Claude plan limit (resume, never restart)

| Run | Paused at | Claude session | Out folder |
|---|---|---|---|
| Fable xhigh on CM4-STK-1 (Ergo-authored, loop cm4_stk2) | 40 replies, $21.39, 64 min, 22:2x | a833082a-a592-4fa7-841f-f530602833cb | breaker_loop/rounds/cm4_stk2/runs/cm4_stk2_r1_fable/out |
| Fable xhigh on Ergo's Jetson stack-up task (jetson_erg_ergostk_fable) | 24 replies, $11.18, 21:59 | f5586ec5-cf81-4c14-92f0-fbee0ce489f5 | breaker_loop/rounds/jetson_erg_ergostk_fable/runs/jetson_erg_ergostk_fable_r1_fable_xhigh_ergostk/out |

Resume after the 5-hour window resets (00:20 PST): CM4 first. Each run's latest board is in its out/deliverable.
After CM4's Fable verdict, the cm4_stk2 loop continues to Astra xhigh if Fable failed.

## User decisions (12-13, 22:3x)
- If Fable passes CM4-STK-1 after resuming, run Neon xhigh on it (agy only, never OpenRouter), one run.
- If Fable fails, the loop's ladder continues to Astra xhigh.
- At pause, Fable's CM4 board failed only skew_DSI.CLK (0.146 mm on 33.3 mm, 0.44 % vs 0.1 %); 136 of 138 checks passed.

## Resume gap
run_claude_64k.sh has no way to restart a killed main session (only the hand-in phase uses --resume). Resuming needs:
a fresh bridge and pod with the out/deliverable board uploaded as the workspace board, then `claude -p ... --resume
<session>` in the run's work folder, with the limiter and watchdog counting from the saved limits_state.json.
