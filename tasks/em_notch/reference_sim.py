"""Reference full-wave simulation for the em_notch family (grader side; never shipped to the solver).

A microstrip through-line with an L-shaped open stub folded back parallel to the line. The stub is a
quarter-wave resonator, so |S21| has notches near odd multiples of its fundamental; folding it next to the
line adds coupling that simple transmission-line formulas do not capture.

  python3 reference_sim.py structure.json [fine_mm] [margin_scale] [threads]  ->  one JSON line
"""
import json, math, os, shutil, sys, tempfile
import numpy as np


def simulate(g, fine=0.1, margin=1.0, threads=2, sim_dir=None):
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS as FDTD
    from openEMS.physical_constants import C0
    er, h, w, half = g["er"], g["h_mm"], g["line_width_mm"], g["line_length_mm"] / 2
    ws, yc, lp = g["stub_width_mm"], g["stub_run_centre_y_mm"], g["stub_run_length_mm"]
    fmax = g["fmax_ghz"] * 1e9
    own = sim_dir is None
    sim_dir = sim_dir or tempfile.mkdtemp(prefix="notch_")
    cwd = os.getcwd()
    try:
        fdtd = FDTD(NrTS=int(40000 / fine), EndCriteria=1e-5)      # same physical time window at every mesh
        fdtd.SetGaussExcite(fmax / 2, fmax / 2)
        fdtd.SetBoundaryCond(["PML_8", "PML_8", "MUR", "MUR", "PEC", "MUR"])
        csx = ContinuousStructure()
        fdtd.SetCSX(csx)
        mesh = csx.GetGrid()
        mesh.SetDeltaUnit(1e-3)
        res = C0 / (fmax * math.sqrt(er)) / 1e-3 / 20
        ywall, ztop = margin * max(12 * h, 6 * w) + yc, margin * 12 * h
        # fine uniform mesh over the stub + junction, graded out to lambda/20 elsewhere
        mesh.AddLine("x", np.arange(-1.5, lp + 1.5 + 1e-9, fine))
        mesh.AddLine("x", [-half, half])
        mesh.SmoothMeshLines("x", res, 1.3)
        mesh.AddLine("y", np.arange(-w / 2 - 1.0, yc + ws / 2 + 1.0 + 1e-9, fine))
        mesh.AddLine("y", [-ywall, ywall])
        mesh.SmoothMeshLines("y", res, 1.3)
        mesh.AddLine("z", np.linspace(0, h, 6))
        mesh.AddLine("z", ztop)
        mesh.SmoothMeshLines("z", res, 1.3)
        sub = csx.AddMaterial("substrate", epsilon=er)
        sub.AddBox([-half, -ywall, 0], [half, ywall, h])
        pec = csx.AddMetal("PEC")
        pec.AddBox([-ws / 2, w / 2, h], [ws / 2, yc + ws / 2, h], priority=10)            # stub leg
        pec.AddBox([-ws / 2, yc - ws / 2, h], [lp, yc + ws / 2, h], priority=10)          # folded run
        kw = dict(MeasPlaneShift=half / 3, priority=10)
        p1 = fdtd.AddMSLPort(1, pec, [-half, -w / 2, h], [0, w / 2, 0], "x", "z", excite=-1, FeedShift=10 * res, **kw)
        p2 = fdtd.AddMSLPort(2, pec, [half, -w / 2, h], [0, w / 2, 0], "x", "z", **kw)
        fdtd.Run(sim_dir, cleanup=True, verbose=0, numThreads=threads)
        f = np.linspace(0.5e9, fmax, 5801)
        p1.CalcPort(sim_dir, f, ref_impedance=50)
        p2.CalcPort(sim_dir, f, ref_impedance=50)
        s21 = 20 * np.log10(np.abs(p2.uf_ref / p1.uf_inc) + 1e-12)
        out = {"cells": int(np.prod([len(mesh.GetLines(a)) for a in "xyz"])), "fine_mm": fine, "margin": margin}
        for name, (lo, hi) in (("f_notch1_ghz", g["notch1_band_ghz"]), ("f_notch2_ghz", g["notch2_band_ghz"])):
            m = (f >= lo * 1e9) & (f <= hi * 1e9)
            i = int(np.argmin(s21[m])) + int(np.argmax(m))
            out[name] = round(float(f[i]) / 1e9, 4)
            out[name.replace("f_", "depth_").replace("_ghz", "_db")] = round(float(s21[i]), 1)
        return out
    finally:
        os.chdir(cwd)
        if own:
            shutil.rmtree(sim_dir, ignore_errors=True)


if __name__ == "__main__":
    g = json.load(open(sys.argv[1]))
    a = sys.argv[2:]
    print(json.dumps(simulate(g, float(a[0]) if a else 0.1, float(a[1]) if len(a) > 1 else 1.0, int(a[2]) if len(a) > 2 else 2)))
