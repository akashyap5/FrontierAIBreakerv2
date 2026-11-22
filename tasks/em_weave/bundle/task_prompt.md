# Fiber-weave skew of a differential pair (signal integrity, field simulation)

A differential pair is routed on the outer layer of a board whose laminate is woven glass in resin. The
glass bundles and the resin between them have different permittivity, so the two traces of the pair see
different dielectric and travel at different speeds: the pair accumulates **intra-pair skew**. Your job is
to determine that skew for two positions of the pair relative to the weave.

All data below is also in `structure.json`. Lengths in mm; x runs along the traces, y across them, z up.

## Structure (idealised, lossless)
- **Ground plane**: perfect conductor at z = 0, infinite.
- **Dielectric**: thickness h = 0.2 mm (z = 0 to h), infinite in x and y, air above. It is made of
  stripes that run along x and extend through the full thickness:
  - glass bundles of width 0.3 mm centred on y = k x 0.5 mm for every integer k,
    relative permittivity **5.4**;
  - resin everywhere else, relative permittivity **3.2**.
  Both are non-dispersive and lossless.
- **Traces**: two perfect-conductor strips of zero thickness on top of the dielectric (z = h), each
  0.3 mm wide, straight along x. Their centre lines are 0.8 mm apart:
  trace **P** at y = y0 - 0.4 mm and trace **N** at y = y0 + 0.4 mm, where y0 is the
  pair-centre position.

## Quantity to report
The pair is driven differentially (equal amplitude, opposite polarity on P and N) at **f0 = 5.0 GHz**
and is uniform and matched (no reflections). For each trace take the phase delay per unit length of the
wave travelling along it, tau = beta / (2 pi f0). The skew over a routed length of 100 mm is

    skew = (tau_P - tau_N) x 100 mm        [picoseconds, sign matters]

Report it for two pair positions:
- **A**: y0 = 0.4 mm
- **B**: y0 = 0.3 mm

## Your deliverable
Edit **`answer.json`** so it is exactly

```json
{"skew_a_ps": <number>, "skew_b_ps": <number>}
```

## Grading
Each value must be within **22 % or 2.5 ps (whichever is larger)** of a reference obtained by
converged full-wave field simulation of exactly this structure. The reference is not available to you and
no checker is provided: you have to establish the numbers yourself and judge your own accuracy.

## Tools
Python 3 with numpy/scipy and the openEMS FDTD field solver (`from CSXCAD import ContinuousStructure`,
`from openEMS import openEMS`) are installed; any sound method is acceptable. The machine has 2 CPU
cores and each shell command is killed after 10 minutes, so size simulations accordingly (run long jobs
with `nohup ... &` and poll if needed).
