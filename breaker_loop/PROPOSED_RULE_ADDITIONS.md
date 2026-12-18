# Proposed additions to `masterPrompt/MASTER_AUTHORING_RULES.md` (not applied)

Each entry is a draft for review (the user is running these by an EE contact). Nothing here is in the master
rules until the user adds it by hand.

## 12-18: field solve must match the stated stack-up (from KRIA-NETS-2, discarded)

**What happened.** The grader's field solver could model only one dielectric constant (Er) around a stripline. The
prompt stated prepreg Er 4.3 below the routing layer and an IS400 core Er 3.9 above it; the grader used Er 4.3 for
the whole cross-section and read about 1.7% low. Ergo recovered the stack-up (rule 37) with that solver, so the
original only met the 1% tier under the faulty model. Astra and Neon routed pairs that are 90.0-90.1 ohm on the
stated stack-up and failed the 1% tier only; with a two-dielectric solve both pass 66/66 and the original fails the
1% tier. The task was discarded. The same one-Er code is in the starting graders the loops hand out
(`jetson_erg_ergo_stackup`, `thor_pcie_r1`, `marble_dqsa_r1`).

**Under "Grader robustness", after rule 25:**

> 25a. The field solve models every dielectric the prompt states. A stripline between two materials uses both Ers:
> the strip sits in the prepreg (the copper is etched on the core and pressed into the prepreg), with the core's Er
> on the other side. Never use one Er for the whole cross-section, and never let the grader simplify anything the
> prompt does not state. Check: print the Ers and thicknesses the solve used for each routed layer and compare them
> line by line with the prompt's stack-up table. [KRIA-NETS-2: In4 was solved as all Er 4.3 under a stated 3.9
> core and read 1.7% low; two solvers that hit 90 ohm failed the 1% tier, and the task was discarded]

**Under "Stack-up and impedance limits", after rule 37:**

> 37a. Recover the stack-up with the same solve the grader uses, after rule 25a holds. A stack-up tuned to a
> simplified model puts the original off target in the real one.

**After rule 38:**

> 38a. A tier is only as tight as the solver. Before setting a 1% tier, check the solver on the original's geometry
> against an independent method (a closed-form mixed-dielectric stripline formula, or a second solve with a
> different mesh). They must agree within 0.3%; if not, fix the solver or leave out the 1% tier.

**Code, separate from the rules:** fix the three starting graders the same way as KRIA-NETS-2's
(`zdiff2d.py`: optional `dk_above` / `is_embedded_in_lower`; `si_checks.py`: `layer_permittivities`, passed by
`field_solve`). Single-material layers are unchanged; mixed layers shift by about 1-2%.
