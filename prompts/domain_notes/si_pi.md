Tool: openEMS (FDTD full-wave field solver) through the verified helper `eelib.microstrip`. Task family:
the solver chooses microstrip geometry in a small JSON file; the grader re-simulates it.

`eelib.microstrip(width_mm, h_mm, er, length_mm=60.0, fmax_hz=6e9, z_ref=50.0)` simulates a straight
microstrip through-line (trace over a solid ground plane, lossless substrate, matched ports) and returns
{"z0_mean_ohm", "eps_eff", "s11_max_db", "freq_hz": [...], "z0_ohm": [...], "s11_db": [...]}.
- z0_mean_ohm: characteristic impedance extracted from the fields, averaged over 0.2*fmax..0.8*fmax.
- eps_eff: effective relative permittivity from the extracted phase constant, same band.
- s11_max_db: worst reflection the line presents to a z_ref system over that band,
  20*log10|(Z0 - z_ref)/(Z0 + z_ref)|. It carries the same information as Z0; use ONE of them for a
  matching limit, not both as if independent.
- Insertion loss is not available. Do not specify or grade S21, loss, or anything else not listed.
- Accuracy: within about 1-4 % of the Hammerstad closed-form Z0 (it reads slightly low for narrow
  traces). Windows must therefore be at least +/-5 % wide around the target (e.g. 50 ohm -> 47.5..52.5),
  and the reference width must be chosen from the simulator's behaviour, not the formula alone: aim the
  reference about 1 % ABOVE the formula width so it lands mid-window.
- Valid inputs: 0.05 <= width_mm <= 20, 0.1 <= h_mm <= 5, 1 <= er <= 15, width/h <= 20,
  length_mm >= 30*h_mm and >= 12*width_mm (max 150), 1e9 <= fmax_hz <= 2e10. Out-of-range raises ValueError.
- Run time 5-70 s per call; deterministic. Use at most 2 simulations per grading.
- Useful design relations (Hammerstad, u = w/h): eps_eff = (er+1)/2 + (er-1)/2/sqrt(1+12/u);
  u>=1: Z0 = 120*pi / (sqrt(eps_eff)*(u + 1.393 + 0.667*ln(u + 1.444)));
  u<1:  Z0 = 60/sqrt(eps_eff) * ln(8/u + u/4).
  Signal delay per length = sqrt(eps_eff)/c, so a delay or electrical-length limit constrains length.

Bundle shape (use exactly these names):
- `workspace/design.json`   the ONLY submission file, e.g. {"trace_width_mm": 0.5} (starter value clearly
  off-target; add "length_mm" only if the task has a delay/electrical-length requirement)
- `workspace/simulate.py`   public script: loads design.json, calls eelib.microstrip with the task's
  fixed substrate parameters, prints the measured quantities
- `reference_solution/design.json`
- `meta.json` "sanity_cmd": "python3 simulate.py"

Grader shape:
```python
import json, os, sys, eelib
H_MM, ER, LEN_MM, FMAX = 1.6, 4.3, 60.0, 6e9          # fixed by the task, stated in the prompt

def main(g):
    f = os.path.join(os.path.abspath(sys.argv[1]), "design.json")
    try:
        d = json.load(open(f))
        w = d["trace_width_mm"]
        ok = isinstance(d, dict) and set(d) == {"trace_width_mm"} and isinstance(w, (int, float)) and not isinstance(w, bool)
    except Exception:
        ok, w = False, None
    if not g.require("design_valid", ok, "design.json must be a JSON object with exactly the key trace_width_mm (number)"):
        return
    if not g.require("width_manufacturable", 0.15 <= w <= 6.0, "trace width must be 0.15..6.0 mm"):
        return
    r = eelib.microstrip(w, H_MM, ER, LEN_MM, FMAX)
    g.check("z0_ohm", r["z0_mean_ohm"], lo=47.5, hi=52.5, unit="ohm")

eelib.guard(main)
```
`workspace/simulate.py` must call `eelib.microstrip` with the same fixed parameters and print
`z0_mean_ohm`, `eps_eff`, `s11_max_db`. The prompt must state the substrate height and permittivity,
line length, fmax, reference impedance, the exact limit(s) with units, the manufacturable range of every
free parameter, that results come from `eelib.microstrip` (run `python3 simulate.py`), and that the
averaging band is 0.2*fmax..0.8*fmax. Do not give the target width or the Hammerstad formula in the
prompt (an engineer is expected to know or derive it). Vary substrate (h, er) and target impedance
(e.g. 50, 75, 90, 100 ohm) from theta. Trivial baselines: the starter width; an extreme width (e.g. 6.0).
