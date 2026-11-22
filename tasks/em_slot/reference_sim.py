"""Reference full-wave simulation for the em_slot family (grader side; never shipped to the solver).

A 50-ohm microstrip crosses a narrow slot (a split) in its ground plane. The slot interrupts the return
current and behaves as a slot resonator loaded by the trace: |S21| shows notches at the slot resonances.
No transmission-line formula gives these to a few percent (finite slot, end effects, trace loading, offset).

  python3 reference_sim.py structure.json [fine_mm] [margin_scale] [threads]  ->  one JSON line
"""
import json, math, os, shutil, sys, tempfile
import numpy as np


def simulate(g, fine=0.125, margin=1.0, threads=2, sim_dir=None):
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS as FDTD
    from openEMS.physical_constants import C0
    er, h, w, half = g["er"], g["h_mm"], g["line_width_mm"], g["line_length_mm"] / 2
    sw, y0, y1 = g["slot_width_mm"], g["slot_y_min_mm"], g["slot_y_max_mm"]
    fmax = g["fmax_ghz"] * 1e9
    own = sim_dir is None
    sim_dir = sim_dir or tempfile.mkdtemp(prefix="slot_")
    cwd = os.getcwd()
    try:
        fdtd = FDTD(NrTS=int(30000 / fine), EndCriteria=1e-5)
        fdtd.SetGaussExcite(fmax / 2, fmax / 2)
        fdtd.SetBoundaryCond(["PML_8", "PML_8", "PML_8", "PML_8", "PML_8", "PML_8"])
        csx = ContinuousStructure()
        fdtd.SetCSX(csx)
        mesh = csx.GetGrid()
        mesh.SetDeltaUnit(1e-3)
        res = C0 / (fmax * math.sqrt(er)) / 1e-3 / 20
        air = margin * 10.0                                   # free space around the slot on every side
        ywall = max(abs(y0), abs(y1)) + air
        # Mesh lines sit exactly on every metal edge (so the geometry does not change with resolution);
        # `fine` resolution across the slot, along its whole length and around the trace, graded outward.
        mesh.AddLine("x", [-sw / 2 - 1.0, -sw / 2, 0.0, sw / 2, sw / 2 + 1.0])
        mesh.SmoothMeshLines("x", fine, 1.3)
        mesh.AddLine("x", [-half, half])
        mesh.SmoothMeshLines("x", res, 1.3)
        mesh.AddLine("y", [y0 - 1.0, y0, -w / 2, 0.0, w / 2, y1, y1 + 1.0])
        mesh.SmoothMeshLines("y", fine, 1.3)
        mesh.AddLine("y", [-ywall, ywall])
        mesh.SmoothMeshLines("y", res, 1.3)
        mesh.AddLine("z", np.linspace(0, h, 6))
        mesh.AddLine("z", [-air, h + air])
        mesh.SmoothMeshLines("z", res, 1.3)
        sub = csx.AddMaterial("substrate", epsilon=er)
        sub.AddBox([-half, -ywall, 0], [half, ywall, h])
        gnd = csx.AddMetal("ground")                          # zero-thickness plane at z = 0 with the slot cut out
        gnd.AddBox([-half, -ywall, 0], [-sw / 2, ywall, 0], priority=10)
        gnd.AddBox([sw / 2, -ywall, 0], [half, ywall, 0], priority=10)
        gnd.AddBox([-sw / 2, -ywall, 0], [sw / 2, y0, 0], priority=10)
        gnd.AddBox([-sw / 2, y1, 0], [sw / 2, ywall, 0], priority=10)
        pec = csx.AddMetal("trace")
        kw = dict(MeasPlaneShift=half / 3, priority=10)
        p1 = fdtd.AddMSLPort(1, pec, [-half, -w / 2, h], [0, w / 2, 0], "x", "z", excite=-1, FeedShift=10 * res, **kw)
        p2 = fdtd.AddMSLPort(2, pec, [half, -w / 2, h], [0, w / 2, 0], "x", "z", **kw)
        fdtd.Run(sim_dir, cleanup=True, verbose=0, numThreads=threads)
        f = np.linspace(0.5e9, fmax, 5801)
        p1.CalcPort(sim_dir, f, ref_impedance=50)
        p2.CalcPort(sim_dir, f, ref_impedance=50)
        s21 = 20 * np.log10(np.abs(p2.uf_ref / p1.uf_inc) + 1e-12)
        out = {"cells": int(np.prod([len(mesh.GetLines(a)) for a in "xyz"])), "fine_mm": fine, "margin": margin}
        # local minima of |S21| deeper than 3 dB below both neighbours' surroundings, lowest frequency first
        mins = [i for i in range(40, len(f) - 40) if s21[i] == s21[i - 40:i + 41].min() and s21[i] < -3.0]
        out["notches_ghz"] = [round(float(f[i]) / 1e9, 4) for i in mins]
        out["depths_db"] = [round(float(s21[i]), 1) for i in mins]
        out["s21_db_at"] = {str(x): round(float(np.interp(x * 1e9, f, s21)), 2) for x in (1, 2, 3, 4, 6, 8, 10, 12)}
        return out
    finally:
        os.chdir(cwd)
        if own:
            shutil.rmtree(sim_dir, ignore_errors=True)


if __name__ == "__main__":
    g = json.load(open(sys.argv[1]))
    a = sys.argv[2:]
    print(json.dumps(simulate(g, float(a[0]) if a else 0.125, float(a[1]) if len(a) > 1 else 1.0, int(a[2]) if len(a) > 2 else 2)))
