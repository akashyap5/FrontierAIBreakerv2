# Design and fairness record

## Stated / blacked-out / hidden

**Stated:** 53.125 GBd PAM4, 100 ohm termination, 12-layer PCB, L5-only routing, fixed endpoints and via field, 0.100 mm dielectric heights, Dk/Df, 0.060–0.100 mm widths, 0.100 mm clearance, 45 degree corners, 85–105 ohm coupled and 50 ohm arm budgets, 0.25/0.50 mm mismatch window, 15% coupling, 0.050 mm skew, both-plane support and 0.030/0.50 mm unsupported window. Sources: user inspiration for protocol/BGA/edge connector; ordinary stripline return-current and differential-pair practice for physical budgets. The SI review is announced explicitly.

**Blacked out:** exact solver discretisation, semantic locked-object snapshot implementation, route graph implementation, and exact coordinates of reference/alternate solutions. No physical pass condition is concealed from the prompt.

**Hidden but documented in `oracle_src/REVIEW_RULES.md`:** DRC and no unconnected copper; locked-object integrity; exactly one simple path per net; L5-only/no target vias; width/corner limits; impedance windows; coupling; skew; both-plane support. Each is directly stated above or is the mechanical implementation of a stated condition. There are no return-via, stub-length, S-parameter, insertion-loss or crosstalk vetoes.

## Lever and pre-run proof statement

**Lever:** the three 1.0 mm-pitch columns of 0.45 mm through-via pads each leave only one-trace-wide channels, so a 100 ohm coupled pair cannot cross a column together; it must split briefly, preserve both-plane support, and regain coupling without exceeding skew.

Contested cases named before runs: (1) tightly coupled traces crossing an antipad fail return support even with good Zdiff; (2) brief uncoupled arms at 50 ohm pass rather than being rejected merely for splitting; (3) a matched-length alternate using the opposite channel ordering passes; (4) a two-trace coupled crossing fails DRC; (5) a layer hop fails integrity/L5-only; (6) an unequal-length escape fails skew.

`probes/reach.py` uses exact inflated-disc/capsule geometry to enumerate channels and test both one- and two-trace corridor feasibility. `probes/corridors.py` evaluates the same constraints as a manufacturing corridor sweep. Expected pre-run result: single traces fit, a coupled pair does not, and the route remains reachable by splitting.

## Controls plan

Positive: reference and independently shaped alternate, plus a raw KiCad-edit round trip. Negatives: coupled-through-vias (DRC), plane-crossing (reference support), skew, sharp corner, stub, wrong layer/via, wide uncoupled arm (impedance), and locked-via edit (integrity). Each negative is intended to fail only its target check unless DRC necessarily exposes the same geometric fault; any collision will be recorded rather than hidden.
