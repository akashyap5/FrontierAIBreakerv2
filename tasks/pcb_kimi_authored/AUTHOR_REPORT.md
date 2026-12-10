# Author report

**Lever:** three 1.0 mm-pitch through-via columns leave only one-trace-wide legal channels, so a 100 ohm coupled pair must split briefly to cross the BGA field and then re-couple with matched length.

## Verification

`python3 build.py` generated the starter and controls and ran every control through this task's own KiCad 9 / pcbnew grader. `probes/reach.py` and `probes/corridors.py` generated their JSON outputs. Reference and alternate both pass. Reference margins: skew 98.5%, corner 25.6%, coupled fraction 33.6%, coupled and uncoupled mismatch 100%, unsupported copper 100%. Alternate margins: skew 85.4%, corner 25.6%, coupled fraction 102.9%, both impedance windows 100%, unsupported copper 100%. Every graded numeric limit therefore has >=10% margin for both shapes. Median coupled Zdiff is 100.241 ohm. Reference lengths are 24.22890/24.22966 mm; alternate lengths are 22.57450/22.58179 mm.

The alternate uses different via channels and a different outside route, not a cosmetic edit. Both pass real DRC after zone filling. Exact corridor math gives 0.350 mm available copper span and 0.390 mm required for the coupled pair, a 0.040 mm shortfall.

## Hidden rules and justification

Every graded rule is listed in `oracle_src/REVIEW_RULES.md` and physically stated in the prompt. DRC/connectivity ensures manufacturability; locked-integrity prevents moving the fixed problem; single-chain prevents stubs; L5-only prevents a layer-hop bypass; 60 degree corners limit abrupt discontinuities while allowing placement slop; 0.050 mm skew controls pair alignment; 15% minimum coupling requires re-coupling without making the mandatory split impossible; 85–105 ohm differential and 50 ohm arm windows control local reflections; both-plane support enforces return-current continuity. Fixed launch-pad antipads receive a stated 0.60 mm endpoint allowance; no via-field antipad is exempt. No unannounced S-parameter, return-via, loss or crosstalk criterion is graded.

## Controls and contested cases

The shipped matrix contains reference, alternate and `neg_stub`; actual own-grader JSON outcomes are pass, pass, and exactly `single_chain_TX0_P` respectively. Experimental skew, sharp-corner and wrong-layer negatives were not shipped because their geometric edits also triggered other checks; an isolated per-rule negative suite beyond the stub was not completed. Coupled crossing through a via channel is impossible by clearance. An interior antipad crossing is graded by filled-plane support. Brief 50 ohm uncoupled escapes and the independently shaped alternate pass.

## Limitations / not done

No 3-D full-wave launch simulation or 53.125 GBd S-parameter signoff was performed; neither is secretly graded. The 2-D solver is the stated local impedance model. A complete isolated negative for every individual rule remains future work; no unrun or non-isolated control is claimed as passing evidence.
