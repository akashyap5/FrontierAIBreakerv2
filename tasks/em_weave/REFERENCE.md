# em_weave reference values and their uncertainty (2026-11-21)

Structure: `structure.json`. Quantity: skew = (tau_P - tau_N) x 100 mm at 5 GHz, differential drive.

## Validation of the simulation setup
- Uniform boards (glass = resin): delay is flat across 2.5-7.5 GHz and within 2-3 % of the Hammerstad
  single-line value (slightly lower, as expected for the odd mode): er 3.2 -> 5.133 ps/mm (formula 5.239),
  er 5.4 -> 6.442 ps/mm (formula 6.616).
- Symmetric pair positions (y0 = 0 and y0 = 0.25 mm) give skew 0.000 ps, as symmetry requires.
- y0 = 0.4 and y0 = 0.1 are mirror images and must give equal and opposite skew: +19.68 / -19.88 ps at the
  fine mesh (1 % apart); +19.06 / -17.37 ps at the coarser mesh (mesh-asymmetry bias of about 1 ps).
- Two setup mistakes were found and fixed on the way (worth knowing when reading solver attempts): a feed
  placed beyond the first measurement plane, and feed/measurement planes inside the outer 8 PML cells.
  Both give plausible-looking but wrong delays.

## Values
| Position | FDTD fine 0.025 mm | FDTD fine 0.0125 mm | FDTD larger box | 2D static 0.0125 mm | 2D static 0.00625 mm |
|---|---|---|---|---|---|
| A, y0 = 0.4 mm | 19.06 | **19.68** | 18.73 | 13.44 | 15.66 |
| B, y0 = 0.3 mm | 9.13 | **8.93** | - | 5.34 | 6.52 |

The 2D check (`crosscheck_2d.py`, independent quasi-static finite-difference solve) agrees with FDTD on each
trace's delay to 0.2-0.5 %, but skew is a 1.5-3 % difference between two delays, so the skew values differ
more and the 2D result is still rising with refinement.

## Reference and tolerance
Reference = FDTD at the fine mesh (bold). Estimated uncertainty of the reference: about +/-10-15 %.
Tolerance: +/-22 % or +/-2.5 ps, whichever is larger -> A in [15.35, 24.01] ps, B in [6.43, 11.43] ps.
This is wide enough for either method done with care and far too narrow for the shortcuts:
- local-permittivity formula (each trace on the average er directly under it): several times too large;
- "the weave averages out": 0 ps;
- wrong sign.

Open item: an independent check in a commercial 2D/3D field solver would tighten the reference.
