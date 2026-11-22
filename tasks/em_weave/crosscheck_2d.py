"""Independent cross-check of the em_weave reference: 2D quasi-static finite-difference solve.

Solves div(eps grad V) = 0 on the cross-section with P = +1 V, N = -1 V (differential drive), once with the
striped dielectric and once with everything replaced by air. Per trace, eps_eff = Q / Q_air and
tau = sqrt(eps_eff) / c (exact for a single quasi-TEM line; a good approximation for a weakly coupled pair).

  python3 crosscheck_2d.py structure.json offset_mm [cell_mm]
"""
import json, math, sys
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl


def solve(g, offset, d=0.01, ymargin=4.0, ztop=3.0, air=False):
    h, w, s, p, bw = g["h_mm"], g["trace_width_mm"], g["pair_pitch_mm"], g["weave_pitch_mm"], g["bundle_width_mm"]
    ny, nz = int(round((2 * ymargin + s) / d)) + 1, int(round(ztop / d)) + 1
    y = offset - s / 2 - ymargin + d * np.arange(ny)
    kh = int(round(h / d))
    # permittivity per CELL (between nodes): cell (j, k) spans y[j]..y[j+1], z[k]..z[k+1]
    yc = y[:-1] + d / 2
    dist = np.abs(yc - np.round(yc / p) * p)
    er_col = np.where(dist <= bw / 2, g["er_glass"], g["er_resin"])
    eps = np.ones((ny - 1, nz - 1))
    if not air:
        eps[:, :kh] = er_col[:, None]
    idx = np.arange(ny * nz).reshape(ny, nz)
    fixed = np.full((ny, nz), np.nan)
    fixed[:, 0] = 0.0; fixed[:, -1] = 0.0; fixed[0, :] = 0.0; fixed[-1, :] = 0.0
    for yc0, v in ((offset - s / 2, 1.0), (offset + s / 2, -1.0)):
        m = np.abs(y - yc0) <= w / 2 + 1e-9
        fixed[m, kh] = v
    # edge weights: average of the two cells sharing the edge
    def cell(j, k):
        return eps[np.clip(j, 0, ny - 2), np.clip(k, 0, nz - 2)]
    J, K = np.meshgrid(np.arange(ny), np.arange(nz), indexing="ij")
    wy_p = (cell(J, K - 1) + cell(J, K)) / 2            # edge to (j+1, k)
    wy_m = (cell(J - 1, K - 1) + cell(J - 1, K)) / 2    # edge to (j-1, k)
    wz_p = (cell(J - 1, K) + cell(J, K)) / 2            # edge to (j, k+1)
    wz_m = (cell(J - 1, K - 1) + cell(J, K - 1)) / 2    # edge to (j, k-1)
    free = np.isnan(fixed)
    rows, cols, vals, rhs = [], [], [], np.zeros(ny * nz)
    A_diag = (wy_p + wy_m + wz_p + wz_m)
    nb = [((1, 0), wy_p), ((-1, 0), wy_m), ((0, 1), wz_p), ((0, -1), wz_m)]
    fi = idx[free]
    rows.append(fi); cols.append(fi); vals.append(A_diag[free])
    for (dj, dk), wgt in nb:
        jj, kk = J[free] + dj, K[free] + dk
        nf = free[jj, kk]
        rows.append(fi[nf]); cols.append(idx[jj[nf], kk[nf]]); vals.append(-wgt[free][nf])
        np.add.at(rhs, fi[~nf], wgt[free][~nf] * fixed[jj[~nf], kk[~nf]])
    A = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(ny * nz, ny * nz))
    keep = fi
    V = fixed.copy().ravel()
    V[keep] = spl.spsolve(A[keep][:, keep].tocsc(), rhs[keep])
    V = V.reshape(ny, nz)
    q = []
    for yc0 in (offset - s / 2, offset + s / 2):        # charge on each strip = flux out of its nodes
        m = np.where(np.abs(y - yc0) <= w / 2 + 1e-9)[0]
        tot = 0.0
        for j in m:
            for (dj, dk), wgt in nb:
                tot += wgt[j, kh] * (V[j, kh] - V[j + dj, kh + dk])
        q.append(tot)
    return q


if __name__ == "__main__":
    g = json.load(open(sys.argv[1])); off = float(sys.argv[2]); d = float(sys.argv[3]) if len(sys.argv) > 3 else 0.01
    q, q0 = solve(g, off, d), solve(g, off, d, air=True)
    tau = [math.sqrt(a / b) / 0.299792458 for a, b in zip(q, q0)]
    print(json.dumps({"offset": off, "cell_mm": d, "eps_eff_p": round(q[0] / q0[0], 4), "eps_eff_n": round(q[1] / q0[1], 4),
                      "tau_p": round(tau[0], 4), "tau_n": round(tau[1], 4), "skew_ps": round((tau[0] - tau[1]) * g["skew_length_mm"], 3)}))
