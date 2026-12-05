# Post-mortem: the four hand-built analog tasks (12-01 to 12-02)

Written 12-02 after the user stopped all task generation. Covers BGR-1 (bandgap), CMP-1 (comparator), TIA-1
(optical transimpedance amplifier) and CP-1 (PLL charge pump). Sources: each task's `astra_review/REVIEW.md`,
`PROGRESS.md`, `tasks/bgr_startup/RESULTS.md`, `docs/LEVER_HISTORY.md`.

## 1. Outcome in one table

| Task | Build (from PROGRESS.md) | Astra rounds | Final verdict | Model runs | Hard? |
|---|---|---|---|---|---|
| BGR-1 bandgap | 20:53 start, reference by 21:51, fix rounds to ~04:20 | 3 (2 NOT READY, then harness-only P0) | cleared | Fable pass, Neon fail then pass, Opus pass ($2.55, 15 min) | No: every frontier model passes |
| CMP-1 comparator | evening 12-01 to 09:55 12-02 | 2, a new P0 each time | NOT READY; round-3 fixes written (34/34 unit tests) but the builder was stopped before regrading controls | none | unknown |
| TIA-1 optical TIA | 23:13 to 05:01 | 1 (recheck cut off by usage limit) | NOT READY, fixes unverified | none | unknown |
| CP-1 charge pump | 20:55 to 01:07 | 1 (finished on the third try) | NOT READY (2 P0) | none | unknown |

One night of building, four graders, one usable task, and that task does not separate the frontier models.

## 2. What failed in the design (root causes, most important first)

1. **Not built from real designs.** The user's rule was to start from a real design (a published circuit, board or
   benchmark task with its verifier) and make a one-lever variant. Instead each builder picked a textbook topology
   (Banba bandgap, StrongARM, cascode TIA, current-steering pump), invented its own reference netlist, and set every
   limit from that reference's worst case plus 10-15 %. Analog Design Bench's bandgap was deliberately avoided.
   Consequences: no proven reference, no proven verifier, and limits fitted to a design the builder itself found,
   which is why frontier models met them easily.
2. **A new grader per task, written from scratch.** Each grader re-implemented the hardest part of analog grading:
   deciding what a broken simulation means (bad design, broken grader, or partial credit). 12 of the roughly 20
   serious findings are in that one place (section 3A). After BGR-1's review I wrote the lessons into
   LEVER_HISTORY.md but never turned them into one shared, tested module, so every builder solved it again and
   left a different hole.
3. **Too much surface per task.** 18-31 corners, Monte Carlo seeds, hidden benches, retry ladders, up to 121
   simulation decks per grade. Each grade took 1-7 minutes, so every fix took long to verify, and every extra
   mechanism (retries, censoring, interpolation, time budgets) was a new place for an edge case.
4. **Four built in parallel.** BGR-1's lessons reached the other builders only as notes, after their graders were
   written. Built one at a time on a shared grader, the second task would have inherited working code.
5. **Difficulty was guessed, not measured.** The levers (start-up traps, mismatch vs parasitics, operating extremes)
   were chosen from a list, not mined from a model's near miss on a real task. The method that did break Neon
   (GEN-A6, B2, B5: tighten where the target barely cleared and make that limit fight another) was not used.
6. **Review depended on one rate-limited reviewer.** Astra (via a Codex subscription) hit its usage limit twice and
   cut off five jobs, so reviews and rechecks queued for hours.

## 3. Bug catalogue (what Astra found), grouped by kind

### 3A. Broken simulations judged wrongly (12 findings, the main failure)

| Task | Severity | What went wrong, in plain words |
|---|---|---|
| BGR-1 | P0 | Under cluster load a slow simulation hit its time-out and a *passing* design scored zero. |
| BGR-1 | P0 | A simulation that stopped early still earned credit: the grader scored whatever partial table it got. |
| CMP-1 | P0 | ngspice's `linearize` padded a stopped transient out to the full time, hiding that it had stopped. |
| CMP-1 | P0 | A grader time-out was recorded as the solver's failure (reward 0, counted in the pass rate). |
| CMP-1 | P0 (round 2) | A legal transistor size (32 fingers) crashes the simulator's model check; the grader called that its own infrastructure fault, so the design escapes a fail. |
| CMP-1 | P1 (round 2) | When a run was interrupted, the grader blamed an earlier warning ngspice had recovered from and failed a working design. |
| TIA-1 | P0 | The last-resort retry produced complete results, but the coverage check rejected them for starting at 0.1 ps. |
| TIA-1 | P1 | Whether a time-out was infra or design was decided by elapsed time alone. |
| CP-1 | P0 | A DC sweep with a missing point earned full reward (a 3.25 % mismatch disappeared). |
| CP-1 | P0 | A killed simulator was counted as a design failure. |
| CP-1 | P1 | A transient with only its last two samples was scored by interpolating across the gap. |
| Harness | P0 | Our run scripts counted void or empty grades as fails (found on BGR-1 and Ergo; fixed in the Claude runner, orchestrator and dashboard). |

### 3B. Measurements that flip at a boundary

- BGR-1: settling was read at the next saved sample, not the interpolated crossing, so 99.8 us scored as 100.25 us
  and failed a 100 us limit. Also a trace ending exactly on the +/-1 % band edge can fail through floating point.
- TIA-1: recovery time had two reasonable interpolation rules giving 3.996 ns (pass) or 4.043 ns (fail) at a 4 ns limit.
- CMP-1: a crossing between grid points could be missed.

### 3C. Parsing and legality

- BGR-1: thirty 200 kOhm resistors (exactly the 6 MOhm budget) were rejected; duplicate parameter keys slipped through.
- CMP-1: three capacitors totalling exactly 2000 fF were rejected because of rounding before summing.
- CP-1: `5p` passed but `5000f` and `0.005n` (the same value) failed; `l=500m` was accepted against the stated rule.
- TIA-1: malformed simulator tables crashed the grader instead of failing cleanly.

### 3D. Loopholes and gaps in the rules

- CMP-1: a decision could reverse after crossing threshold and still pass; input-pin power escaped the energy budget;
  the test patterns were predictable from the cycle number.
- BGR-1: start-up current is attributed by the solver's own labels, so it relies on honest labelling.
- CP-1: the current is only specified at mid-rail, so a pump that drops to 20 % at the window edges still passes.
- TIA-1: both passing reference designs use one topology, so the task may only admit one family.

## 4. My own operational mistakes

- Wrote wait scripts whose process match never fired, so a queued job never started.
- Read Fable's cost from the wrong log first ($2.84 instead of about $8.24).
- Neon's memory restore collided with a folder the run had recreated.
- Wrote a noon stop that would have deleted the pod of the Opus run the user wanted to finish.
- Gave agents a shell on the host without denying process-kill commands. Opus ran `pkill -f cat` and took down
  Docker, the cluster and every background job (now denied for Claude Code agents; not yet for agy and Codex).
- Planned around Astra without allowing for its usage limit.

## 5. What the runs did show

- BGR-1's grader held: five graded runs, all consistent, and Neon's single failure was a fair but soft one (a
  simulator convergence abort that a 10 fF capacitor fixes; Neon passed cleanly on the rerun).
- The tightest margins of the passing designs are temperature drift (28-30 vs 36 ppm/C) and PSRR at 100 kHz
  (-38.6 to -45 vs -32 dB). Those are where a one-lever variant would bite, if this family is ever reopened.
- A frontier model with a host shell can damage shared infrastructure by accident; that is a harness risk, not a
  task result.

## 6. What to do differently if task generation resumes

1. Name the real source first (public repo, paper netlist, or benchmark task with its verifier) and tell the user.
2. Make one-lever variants of a grader that already works; do not write a new grader per task.
3. If a new grader is unavoidable, first extract one shared, unit-tested module for run classification (complete,
   interrupted, timed out, crashed by the design, recovered warning) and reuse it everywhere.
4. Mine difficulty from a real near miss, then make the tightened limit fight an existing one.
5. Build one task at a time; park any task that fails review twice.
6. Keep grades fast (under a minute) so fixes can be checked quickly.
7. Deny process-kill and other host-damaging commands in every outside runner before the next paid run.
