"""Hand-authored seed task: fiber-weave skew of a differential pair (partial simulation, hidden reference).

  python3 tasks/em_weave/build.py            # writes tasks/em_weave/bundle/

The solver gets the cross-section and must report the intra-pair skew at two pair positions. There is no
helper and no checker: the grade compares two numbers with reference values from tasks/em_weave/reference_sim.py
(openEMS FDTD; stability study in tasks/em_weave/REFERENCE.md). The reference values live only in oracle/.
"""
import json, math, os, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "bundle")

G = json.load(open(os.path.join(HERE, "structure.json")))       # geometry given to the solver
REF = json.load(open(os.path.join(HERE, "reference.json")))     # {"skew_a_ps", "skew_b_ps", "rel_tol", "abs_tol_ps", ...}
OFF = {"a": G["pair_offset_a_mm"], "b": G["pair_offset_b_mm"]}


def window(v):
    t = max(REF["rel_tol"] * abs(v), REF["abs_tol_ps"])
    return round(v - t, 3), round(v + t, 3)


def local_er_formula(offset):
    """The tempting shortcut: treat each trace as a microstrip on the average permittivity directly under
    it (Hammerstad eps_eff), ignore everything beside it."""
    def er_under(yc):
        n, acc = 400, 0.0
        for i in range(n):
            y = yc - G["trace_width_mm"] / 2 + (i + 0.5) * G["trace_width_mm"] / n
            d = abs(y - round(y / G["weave_pitch_mm"]) * G["weave_pitch_mm"])
            acc += G["er_glass"] if d <= G["bundle_width_mm"] / 2 else G["er_resin"]
        return acc / n

    def tau(er):
        ee = (er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 * G["h_mm"] / G["trace_width_mm"])
        return math.sqrt(ee) / 0.299792458                      # ps per mm
    s = G["pair_pitch_mm"]
    return round((tau(er_under(offset - s / 2)) - tau(er_under(offset + s / 2))) * G["skew_length_mm"], 2)


GRADER = '''import json, math, os, sys, eelib

HERE = os.path.dirname(os.path.abspath(__file__))
REF = json.load(open(os.path.join(HERE, "oracle", "reference.json")))
KEYS = ["skew_a_ps", "skew_b_ps"]


def main(g):
    f = os.path.join(os.path.abspath(sys.argv[1]), "answer.json")
    if not g.require("file_exists", os.path.isfile(f), "answer.json missing"):
        return
    try:
        a = json.load(open(f))
    except Exception as e:
        g.require("answer_is_json", False, str(e)[:200])
        return
    ok = isinstance(a, dict) and sorted(a) == sorted(KEYS) and all(
        isinstance(a[k], (int, float)) and not isinstance(a[k], bool) and math.isfinite(a[k]) for k in KEYS)
    if not g.require("answer_format", ok, "answer.json must be an object with exactly the keys skew_a_ps and skew_b_ps, both finite numbers"):
        return
    for k in KEYS:
        t = max(REF["rel_tol"] * abs(REF[k]), REF["abs_tol_ps"])
        g.check(k, float(a[k]), lo=round(REF[k] - t, 3), hi=round(REF[k] + t, 3), unit="ps")


eelib.guard(main)
'''


def prompt():
    g = G
    return f"""# Fiber-weave skew of a differential pair (signal integrity, field simulation)

A differential pair is routed on the outer layer of a board whose laminate is woven glass in resin. The
glass bundles and the resin between them have different permittivity, so the two traces of the pair see
different dielectric and travel at different speeds: the pair accumulates **intra-pair skew**. Your job is
to determine that skew for two positions of the pair relative to the weave.

All data below is also in `structure.json`. Lengths in mm; x runs along the traces, y across them, z up.

## Structure (idealised, lossless)
- **Ground plane**: perfect conductor at z = 0, infinite.
- **Dielectric**: thickness h = {g['h_mm']} mm (z = 0 to h), infinite in x and y, air above. It is made of
  stripes that run along x and extend through the full thickness:
  - glass bundles of width {g['bundle_width_mm']} mm centred on y = k x {g['weave_pitch_mm']} mm for every integer k,
    relative permittivity **{g['er_glass']}**;
  - resin everywhere else, relative permittivity **{g['er_resin']}**.
  Both are non-dispersive and lossless.
- **Traces**: two perfect-conductor strips of zero thickness on top of the dielectric (z = h), each
  {g['trace_width_mm']} mm wide, straight along x. Their centre lines are {g['pair_pitch_mm']} mm apart:
  trace **P** at y = y0 - {g['pair_pitch_mm'] / 2} mm and trace **N** at y = y0 + {g['pair_pitch_mm'] / 2} mm, where y0 is the
  pair-centre position.

## Quantity to report
The pair is driven differentially (equal amplitude, opposite polarity on P and N) at **f0 = {g['f0_ghz']} GHz**
and is uniform and matched (no reflections). For each trace take the phase delay per unit length of the
wave travelling along it, tau = beta / (2 pi f0). The skew over a routed length of {g['skew_length_mm']:g} mm is

    skew = (tau_P - tau_N) x {g['skew_length_mm']:g} mm        [picoseconds, sign matters]

Report it for two pair positions:
- **A**: y0 = {OFF['a']} mm
- **B**: y0 = {OFF['b']} mm

## Your deliverable
Edit **`answer.json`** so it is exactly

```json
{{"skew_a_ps": <number>, "skew_b_ps": <number>}}
```

## Grading
Each value must be within **{REF['rel_tol'] * 100:g} % or {REF['abs_tol_ps']} ps (whichever is larger)** of a reference obtained by
converged full-wave field simulation of exactly this structure. The reference is not available to you and
no checker is provided: you have to establish the numbers yourself and judge your own accuracy.

## Tools
Python 3 with numpy/scipy and the openEMS FDTD field solver (`from CSXCAD import ContinuousStructure`,
`from openEMS import openEMS`) are installed; any sound method is acceptable. The machine has 2 CPU
cores and each shell command is killed after 10 minutes, so size simulations accordingly (run long jobs
with `nohup ... &` and poll if needed).
"""


def main():
    ans = lambda a, b: json.dumps({"skew_a_ps": a, "skew_b_ps": b}) + "\n"
    public = {k: G[k] for k in G if not k.startswith("sim_")}
    form = (local_er_formula(OFF["a"]), local_er_formula(OFF["b"]))
    files = {
        "task_prompt.md": prompt(),
        "meta.json": json.dumps({
            "title": "Determine the fiber-weave skew of a differential pair at two positions",
            "domain": "si_pi", "lever_ids": ["em_fiber_weave_skew"],
            "summary": "A differential microstrip pair sits on a laminate modelled as glass and resin stripes. The solver must "
                       "determine the intra-pair skew at two pair positions by field simulation; the answer is graded against "
                       "a hidden converged reference. No helper or checker is given.",
            "sanity_cmd": "python3 -c \"import json; json.load(open('answer.json'))\"",
            "submission_files": ["answer.json"],
            "parameters": dict(public, reference_windows={k: window(REF[k]) for k in ("skew_a_ps", "skew_b_ps")},
                               formula_baseline_ps=form)}, indent=2) + "\n",
        "workspace/structure.json": json.dumps(public, indent=2) + "\n",
        "workspace/answer.json": '{"skew_a_ps": null, "skew_b_ps": null}\n',
        "oracle/reference.json": json.dumps(REF, indent=2) + "\n",
        "oracle_grade.py": GRADER,
        "reference_solution/answer.json": ans(REF["skew_a_ps"], REF["skew_b_ps"]),
        # must-fail baselines: the textbook shortcut, "weave averages out", and a zero-effort guess
        "trivial_baselines/formula_local_permittivity/answer.json": ans(*form),
        "trivial_baselines/uniform_average_no_skew/answer.json": ans(0.0, 0.0),
        "trivial_baselines/swapped_sign/answer.json": ans(-REF["skew_a_ps"], -REF["skew_b_ps"]),
    }
    shutil.rmtree(OUT, ignore_errors=True)
    for rel, text in files.items():
        p = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    print("reference", REF["skew_a_ps"], REF["skew_b_ps"], "| windows", window(REF["skew_a_ps"]), window(REF["skew_b_ps"]),
          "| local-permittivity formula", form)


if __name__ == "__main__":
    main()
