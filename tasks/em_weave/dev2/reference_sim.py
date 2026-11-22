"""Reference full-wave simulation for the em_weave family (grader side; never shipped to the solver).

Fiber-weave skew. The laminate is modelled as stripes running along the traces: glass-rich bundles and
resin-rich gaps with different permittivity, repeating with the weave pitch. The two traces of a
differential pair sit over different mixes of glass and resin, so they propagate at different speeds and
the pair accumulates intra-pair skew.

Both traces are driven together (differentially) and each one's phase delay is measured between two
planes along the line; skew = (delay_P - delay_N) scaled to the requested length.

  python3 reference_sim.py structure.json [fine_mm] [margin_scale] [threads]  ->  one JSON line
"""
import json, math, os, shutil, sys, tempfile
import numpy as np


def stripes(g, y_lo, y_hi):
    """[(y_start, y_end, er)] covering [y_lo, y_hi]: a glass bundle of width bundle_width_mm is centred on
    y = k * weave_pitch_mm for every integer k; the rest is resin."""
    p, bw = g["weave_pitch_mm"], g["bundle_width_mm"]
    edges, k = [], math.floor(y_lo / p) - 1
    while k * p - bw / 2 < y_hi:
        edges += [(k * p - bw / 2, k * p + bw / 2, g["er_glass"]), (k * p + bw / 2, (k + 1) * p - bw / 2, g["er_resin"])]
        k += 1
    return [(max(a, y_lo), min(b, y_hi), e) for a, b, e in edges if b > y_lo and a < y_hi]


def simulate(g, pair_offset_mm, fine=0.025, margin=1.0, threads=2, sim_dir=None):
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS as FDTD
    from openEMS.physical_constants import C0
    h, w, s, L = g["h_mm"], g["trace_width_mm"], g["pair_pitch_mm"], g["sim_length_mm"]
    f0, fmax = g["f0_ghz"] * 1e9, 2 * g["f0_ghz"] * 1e9
    yp, yn = pair_offset_mm - s / 2, pair_offset_mm + s / 2            # trace centre lines
    own = sim_dir is None
    sim_dir = sim_dir or tempfile.mkdtemp(prefix="weave_")
    cwd = os.getcwd()
    try:
        fdtd = FDTD(NrTS=200000, EndCriteria=1e-5)
        fdtd.SetGaussExcite(f0, f0)
        fdtd.SetBoundaryCond(["PML_8", "PML_8", "MUR", "MUR", "PEC", "MUR"])
        csx = ContinuousStructure()
        fdtd.SetCSX(csx)
        mesh = csx.GetGrid()
        mesh.SetDeltaUnit(1e-3)
        res = C0 / (fmax * math.sqrt(g["er_glass"])) / 1e-3 / 20
        half, ywall, ztop = L / 2, margin * 12 * h + s, margin * 12 * h
        y_lo, y_hi = pair_offset_mm - ywall, pair_offset_mm + ywall
        st = stripes(g, y_lo, y_hi)
        # mesh lines on every trace edge and every glass/resin boundary near the pair
        near = [e for a, b, _ in st for e in (a, b) if yp - w / 2 - 6 * h <= e <= yn + w / 2 + 6 * h]
        mesh.AddLine("y", sorted(set(near + [yp - w / 2, yp, yp + w / 2, yn - w / 2, yn, yn + w / 2,
                                             yp - w / 2 - 6 * h, yn + w / 2 + 6 * h])))
        mesh.SmoothMeshLines("y", fine, 1.3)
        mesh.AddLine("y", [y_lo, y_hi])
        mesh.SmoothMeshLines("y", res, 1.3)
        mesh.AddLine("x", [-half, 0, half])
        mesh.SmoothMeshLines("x", res, 1.3)
        mesh.AddLine("z", np.linspace(0, h, 7))
        mesh.AddLine("z", ztop)
        mesh.SmoothMeshLines("z", res, 1.3)
        for i, (a, b, e) in enumerate(st):
            csx.AddMaterial(f"d{i}", epsilon=e).AddBox([-half, a, 0], [half, b, h])
        pec = csx.AddMetal("PEC")
        # The outer 8 cells in x ARE the PML absorber, so the feed and both measurement planes must sit
        # inside the physical region: feed just past the absorber, first plane >= 25 substrate heights
        # further on, where the quasi-TEM mode has formed.
        feed = 11 * res
        plane = feed + max(25 * h, 4 * res)
        assert plane < 0.4 * L, "line too short for this frequency / mesh"
        kw = dict(MeasPlaneShift=plane, priority=10, FeedShift=feed)
        ports = {}
        for n, (yc, sign) in enumerate(((yp, -1), (yn, 1))):         # differential drive: opposite polarity
            ports[n, 0] = fdtd.AddMSLPort(2 * n + 1, pec, [-half, yc - w / 2, h], [0, yc + w / 2, 0], "x", "z", excite=sign, **kw)
            ports[n, 1] = fdtd.AddMSLPort(2 * n + 2, pec, [half, yc - w / 2, h], [0, yc + w / 2, 0], "x", "z",
                                          MeasPlaneShift=plane, priority=10)
        fdtd.Run(sim_dir, cleanup=True, verbose=0, numThreads=threads)
        f = np.linspace(0.5 * f0, 1.5 * f0, 41)
        d = L - 2 * plane                                          # distance between the measurement planes (mm)
        tau, tau_ph = [], []
        for n in (0, 1):
            for q in (0, 1):
                ports[n, q].CalcPort(sim_dir, f)
            # phase constant extracted by each port at its own plane (voltage/current derivative method);
            # averaged over the two planes of the trace
            beta = (np.real(np.array(ports[n, 0].beta)) + np.real(np.array(ports[n, 1].beta))) / 2
            tau.append(np.abs(beta) / (2 * np.pi * f) * 1e12 * 1e-3)   # ps per mm
            ph = np.unwrap(np.angle(ports[n, 1].uf_tot / ports[n, 0].uf_tot))
            tau_ph.append(-ph / (2 * np.pi * f) * 1e12 / d)
        dbg = {"tau_beta_p": [round(float(x), 4) for x in tau[0][::10]], "tau_beta_n": [round(float(x), 4) for x in tau[1][::10]],
               "tau_phase_p": [round(float(x), 4) for x in tau_ph[0][::10]]}
        tau = np.array(tau)
        i0 = len(f) // 2
        ps_mm = float(tau[0, i0] - tau[1, i0])
        return {"cells": int(np.prod([len(mesh.GetLines(a)) for a in "xyz"])), "fine_mm": fine, "margin": margin,
                "pair_offset_mm": pair_offset_mm, "delay_p_ps_per_mm": round(float(tau[0, i0]), 5),
                "delay_n_ps_per_mm": round(float(tau[1, i0]), 5),
                "skew_ps": round(ps_mm * g["skew_length_mm"], 4),
                "skew_ps_band": [round(float(x) * g["skew_length_mm"], 3) for x in (tau[0] - tau[1])[::10]], **dbg}
    finally:
        os.chdir(cwd)
        if own:
            shutil.rmtree(sim_dir, ignore_errors=True)


if __name__ == "__main__":
    g = json.load(open(sys.argv[1]))
    a = sys.argv[2:]
    print(json.dumps(simulate(g, float(a[0]), float(a[1]) if len(a) > 1 else 0.025, float(a[2]) if len(a) > 2 else 1.0)))
