"""Straight-microstrip openEMS helper, moved out of the worker image on 2026-11-21 so solvers cannot copy a
working simulation setup. Known issue: Z0 is not smooth in trace width (mesh snapping). Ship it in a
task's oracle/ folder if a grader needs it."""
import os, tempfile


def microstrip(width_mm, h_mm, er, length_mm=60.0, fmax_hz=6e9, z_ref=50.0, sim_dir=None, threads=2,
               mesh_div=40):
    """Full-wave FDTD (openEMS) simulation of a straight microstrip through-line on a lossless substrate
    over a solid ground plane, driven and terminated by matched microstrip ports.

    width_mm   trace width            h_mm  substrate height           er  relative permittivity
    length_mm  total line length (>= 30*h_mm and >= 12*width_mm)
    fmax_hz  highest frequency of interest (Gaussian pulse 0..fmax)
    z_ref      reference impedance for the S-parameters (ohm)

    Returns {"freq_hz": [...], "z0_ohm": [...], "s11_db": [...],
             "z0_mean_ohm": float, "s11_max_db": float, "eps_eff": float}
    z0 is the characteristic impedance extracted from the port fields; s11 is the reflection the line
    presents to a z_ref system, i.e. 20*log10|(z0 - z_ref)/(z0 + z_ref)|; eps_eff comes from the extracted
    phase constant. The scalar summaries are taken over 0.2*fmax .. 0.8*fmax (where the excitation has
    good energy). Validated against the Hammerstad closed form: Z0 within about 1-4 %, eps_eff within
    about 3 %, so limits built on it should leave at least +/-5 % of room. Insertion loss (S21) is NOT
    reported: the fast side-wall absorbers used here make it unreliable.
    Deterministic for fixed arguments. Typical run time 5-70 s; raises ValueError on out-of-range input."""
    import math, shutil, tempfile
    import numpy as np
    if not (0.05 <= width_mm <= 20 and 0.1 <= h_mm <= 5 and 1 <= er <= 15 and 10 <= length_mm <= 150
            and 1e9 <= fmax_hz <= 2e10 and width_mm / h_mm <= 20 and length_mm >= 30 * h_mm
            and length_mm >= 12 * width_mm):
        raise ValueError("microstrip(): argument out of supported range")
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS as _FDTD
    from openEMS.physical_constants import C0
    own = sim_dir is None
    sim_dir = sim_dir or tempfile.mkdtemp(prefix="msl_")
    cwd = os.getcwd()                       # openEMS chdir()s into sim_dir and does not come back
    try:
        unit, half = 1e-3, length_mm / 2.0
        fdtd = _FDTD(NrTS=60000, EndCriteria=1e-4)
        fdtd.SetGaussExcite(fmax_hz / 2, fmax_hz / 2)
        fdtd.SetBoundaryCond(["PML_8", "PML_8", "MUR", "MUR", "PEC", "MUR"])     # z-min PEC = ground plane
        csx = ContinuousStructure()
        fdtd.SetCSX(csx)
        mesh = csx.GetGrid()
        mesh.SetDeltaUnit(unit)
        res = C0 / (fmax_hz * math.sqrt(er)) / unit / mesh_div
        third = np.array([2 * res / 3, -res / 3]) / 4                      # 1/3-2/3 rule at the strip edges
        mesh.AddLine("x", [-half, 0, half])
        mesh.SmoothMeshLines("x", res, 1.4)
        mesh.AddLine("y", 0)
        mesh.AddLine("y", width_mm / 2 + third)
        mesh.AddLine("y", -width_mm / 2 - third)
        mesh.SmoothMeshLines("y", res / 4, 1.4)
        ywall = max(8 * width_mm, 12 * h_mm)
        mesh.AddLine("y", [-ywall, ywall])
        mesh.SmoothMeshLines("y", res, 1.3)
        mesh.AddLine("z", np.linspace(0, h_mm, 5))
        mesh.AddLine("z", max(12 * h_mm, 4 * width_mm))
        mesh.SmoothMeshLines("z", res, 1.3)
        sub = csx.AddMaterial("substrate", epsilon=er)
        sub.AddBox([-half, -ywall, 0], [half, ywall, h_mm])
        pec = csx.AddMetal("PEC")
        # Feed close to the port end, measurement plane well clear of it: the impedance extraction is
        # only valid where the quasi-TEM mode has formed (>= ~6 substrate heights from the excitation).
        kw = dict(MeasPlaneShift=0.6 * half, priority=10)
        p1 = fdtd.AddMSLPort(1, pec, [-half, -width_mm / 2, h_mm], [0, width_mm / 2, 0], "x", "z", excite=-1,
                             FeedShift=0.15 * half, **kw)
        p2 = fdtd.AddMSLPort(2, pec, [half, -width_mm / 2, h_mm], [0, width_mm / 2, 0], "x", "z", **kw)
        fdtd.Run(sim_dir, cleanup=True, verbose=0, numThreads=threads)
        f = np.linspace(0.05 * fmax_hz, fmax_hz, 96)
        p1.CalcPort(sim_dir, f)                                            # no reference -> line impedance
        z0, beta = np.real(np.array(p1.Z_ref)), np.real(np.array(p1.beta))
        p1.CalcPort(sim_dir, f, ref_impedance=z_ref)
        s11 = 20 * np.log10(np.abs(p1.uf_ref / p1.uf_inc) + 1e-12)
        band = (f >= 0.2 * fmax_hz) & (f <= 0.8 * fmax_hz)
        eps_eff = (beta[band] * C0 / (2 * math.pi * f[band])) ** 2
        r = lambda a, n=4: [round(float(x), n) for x in a]
        return {"freq_hz": [float(x) for x in f], "z0_ohm": r(z0, 3), "s11_db": r(s11, 3),
                "z0_mean_ohm": round(float(np.mean(z0[band])), 3), "s11_max_db": round(float(np.max(s11[band])), 3), "eps_eff": round(float(np.mean(eps_eff)), 4)}
    finally:
        os.chdir(cwd)
        if own:
            shutil.rmtree(sim_dir, ignore_errors=True)
