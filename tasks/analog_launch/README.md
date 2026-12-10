# Analog task launch kit (12-02)

**Parked 12-02 ~09:55: the user stopped all task generation.** CMP-1, TIA-1 and CP-1 are not cleared and should not
be launched without a new go-ahead. CMP-1's builder was stopped partway through its fixes, so its grader may be mid-edit.

Ready-to-run Fable + Neon attempts for the three analog tasks still waiting on Astra. Both models are remote, so this
needs internet. Run one task at a time (two model runs at once is the compute rule); each pair takes 1-3 h.

Status at 09:35 12-02 (Codex usage limit until 14:19, internet off after noon):
- CMP-1: Astra re-check 2 NOT READY (multi-finger BSIM abort voids instead of failing; retry classifier blames a
  recovered warning). Builder fixing by 11:20; needs a third Astra re-check.
- TIA-1: Astra re-check not run (usage limit). Brief: `tasks/tia_optical/ASTRA_RECHECK_BRIEF.md`.
- CP-1: Astra review not run (usage limit, three tries). Brief: `tasks/chargepump_pll/ASTRA_REVIEW_BRIEF.md`;
  probes from the cut-off tries are in its `astra_review/` folder.
- Astra command: `scratchpad/astra_morning2.sh` (copy in `helpers/`); one Codex job each, two at once at most.

1. Check Astra's verdict: the last line of `tasks/<task>/astra_review/REVIEW.md` must be `READY TO RUN`
   (the script refuses otherwise). If it says NOT READY, send the findings to the builder first.
2. Launch (one at a time, in the background):

```bash
bash tasks/analog_launch/launch_task_pair.sh comparator_strongarm "[HAND-CRAFTED 12-02] CMP-1: SKY130 rail-to-rail clocked comparator (stated specs, hidden bench)"
```

```bash
bash tasks/analog_launch/launch_task_pair.sh tia_optical "[HAND-CRAFTED 12-02] TIA-1: SKY130 optical-receiver TIA (stated specs, hidden bench)"
```

```bash
bash tasks/analog_launch/launch_task_pair.sh chargepump_pll "[HAND-CRAFTED 12-02] CP-1: SKY130 PLL charge pump (stated specs, hidden bench)"
```

3. Pipeline after each pair (the user's rule): both pass -> one Muse run; both fail -> one Astra solver run; every
   failure goes to Astra for a fairness ruling. Record in `tasks/<task>/RESULTS.md`, `docs/LEVER_HISTORY.md` and
   `runs/curation.json`.

What is here:
- `launch_task_pair.sh`: load gate (5-min load < 12), agy memory moved aside and restored, Neon via agy,
  Fable 5.2 via `scripts/run_claude_local.sh`, $8.25 / 80 replies / 3 h, hand-in replies after a reply limit.
- `helpers/`: copies of the scratchpad runner and watchdogs (`run_agy_bundle.sh`, `agy_watch.py`,
  `watchdog_eda.py`, `limiter.py`) and BGR-1's launcher. They hard-code the session scratchpad path; the launcher
  copies them back there if the scratchpad was cleared.
- Env sections: `tasks/<task>/env_neon.md` and `env_claude.md` (same as BGR-1, with each task's workspace files and
  deliverable: `comparator.cir`, `tia.cir`, `chargepump.cir`).
- Grade time-outs: Claude runner 900 s, agy runner 1700 s; CMP-1 needs >= 880 s, TIA-1 >= 700 s.
