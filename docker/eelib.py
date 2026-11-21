"""eelib: small, deterministic helper library available to every oracle_grade.py inside the worker image.

It standardises (a) running headless solvers, (b) parsing results, (c) static anti-cheat audits of
submitted netlists and (d) the grading output protocol. Oracles should use `Grader` so that every
numeric limit is reported with an explicit pass/fail and a relative margin.
"""
import json, os, re, subprocess, sys, tempfile, traceback

__all__ = ["run", "ngspice", "meas", "spice_num", "parse_netlist", "audit_netlist", "subckt_ports", "element_values",
           "scaled_netlist", "microstrip", "sexpr",
           "kicad_board", "kicad_drc", "kicad_pads", "seg_dist", "seg_rect_dist", "route_report", "Grader", "guard"]

_SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "mil": 25.4e-6, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
_NUM = re.compile(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(meg|mil|t|g|k|m|u|n|p|f)?[a-z]*$")


def run(cmd, cwd=None, timeout=60):
    """Run a shell command. Returns (exit_code, combined stdout+stderr). exit_code is 124 on timeout."""
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        return 124, ((e.stdout or b"") + (e.stderr or b"")).decode("utf-8", "replace") + "\n[timeout]"


def ngspice(netlist_text, cwd=None, timeout=60):
    """Write `netlist_text` to a temp .cir file in `cwd` and run `ngspice -b`. Returns (exit_code, output).

    Relative `.include` paths inside the netlist resolve against `cwd`."""
    cwd = cwd or os.getcwd()
    fd, path = tempfile.mkstemp(suffix=".cir", dir=cwd, text=True)
    with os.fdopen(fd, "w") as f:
        f.write(netlist_text if netlist_text.endswith("\n") else netlist_text + "\n")
    try:
        return run(["ngspice", "-b", path], cwd=cwd, timeout=timeout)
    finally:
        os.unlink(path)


def meas(output):
    """Parse `.meas` results ("name = 1.234e+00 ...") from ngspice batch output -> {lowercase_name: float}."""
    res = {}
    for line in output.splitlines():
        m = re.match(r"^\s*([a-z_][\w.]*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(?:\s|$)", line.lower())
        if m:
            res[m.group(1)] = float(m.group(2))
    return res


def spice_num(tok):
    """'4.7k' -> 4700.0, '100n' -> 1e-07, '1meg' -> 1e6, '10uF' -> 1e-05. Returns None if not a plain number."""
    m = _NUM.match(str(tok).strip().lower())
    if not m:
        return None
    return float(m.group(1)) * _SUFFIX.get(m.group(2), 1.0)


def parse_netlist(path, has_title=False):
    """Parse a SPICE file -> list of {"name","kind","tokens","raw"}; kind is the first letter (lowercase)
    for elements or the directive (e.g. ".subckt"). Handles comments and '+' continuations.
    Set has_title=True for top-level decks whose first line is a title; leave False for .include'd files."""
    with open(path, "r", errors="replace") as f:
        lines = f.read().splitlines()
    if has_title and lines:
        lines = lines[1:]
    joined = []
    for ln in lines:
        ln = re.split(r"\s;|\s\$\s|^;", ln, maxsplit=1)[0].rstrip()
        s = ln.strip()
        if not s or s.startswith("*"):
            continue
        if s.startswith("+") and joined:
            joined[-1] += " " + s[1:].strip()
        else:
            joined.append(s)
    out = []
    for ln in joined:
        toks = ln.lower().replace("=", " = ").split()
        name = toks[0]
        out.append({"name": name, "kind": name if name.startswith(".") else name[0], "tokens": toks, "raw": ln})
    return out


def subckt_ports(path, name):
    """Return the ordered port list of `.subckt <name> ...` in file, or None if not defined."""
    for e in parse_netlist(path):
        if e["kind"] == ".subckt" and len(e["tokens"]) > 1 and e["tokens"][1] == name.lower():
            ports = []
            for t in e["tokens"][2:]:
                if t == "=" or t.startswith("params:"):
                    break
                ports.append(t)
            return ports
    return None


def element_values(path, kinds="rlc"):
    """[(name, kind, value)] for every two-terminal element whose kind letter is in `kinds`; value is
    None when it is not a plain number. Uses parse_netlist, so continuation lines, comments and case are
    handled exactly as in audit_netlist — use this (never ad-hoc line splitting) for value rules such as
    E-series membership."""
    return [(e["name"], e["kind"], spice_num(e["tokens"][3]) if len(e["tokens"]) > 3 else None)
            for e in parse_netlist(path) if e["kind"] in kinds.lower()]


def scaled_netlist(path, factors):
    """Netlist text with every element value of kind k multiplied by factors[k] (e.g. {"r": 1.02,
    "l": 0.9, "c": 1.1}) — for tolerance corners. Continuation-aware; raises ValueError if a value that
    should be scaled is not a plain number, so nothing can silently escape scaling."""
    out = []
    for e in parse_netlist(path):
        f = factors.get(e["kind"])
        if f is None or e["kind"].startswith("."):
            out.append(e["raw"])
            continue
        v = spice_num(e["tokens"][3]) if len(e["tokens"]) > 3 else None
        if v is None:
            raise ValueError(f"cannot scale {e['name']}: value is not a plain number")
        out.append(" ".join(e["tokens"][:3] + [repr(v * f)] + e["tokens"][4:]))
    return "* scaled netlist\n" + "\n".join(out) + "\n"


def audit_netlist(path, allowed_kinds="rcl", allowed_directives=(".subckt", ".ends"), bounds=None,
                  max_count=None, min_count=None):
    """Static physical-realism / anti-cheat audit. Returns a list of issue strings (empty == clean).

    allowed_kinds      element letters permitted (e.g. "rcl"); anything else (sources, B/E/G, X, ...) is an issue
    allowed_directives whitelist of dot-directives (everything else, e.g. .control/.include/.model/.param, is an issue)
    bounds             {"r": (lo, hi), "c": (lo, hi), ...} inclusive SI bounds on two-terminal element values;
                       values must be plain numbers (no expressions/params)
    max_count/min_count {"c": 3, ...} limits on the number of elements of a kind; key "total" counts all elements
    """
    issues, counts = [], {}
    try:
        els = parse_netlist(path)
    except OSError as e:
        return [f"cannot read {os.path.basename(path)}: {e.strerror}"]
    for e in els:
        k = e["kind"]
        if k.startswith("."):
            if k not in allowed_directives:
                issues.append(f"directive not allowed: {e['raw'][:60]}")
            continue
        counts[k] = counts.get(k, 0) + 1
        counts["total"] = counts.get("total", 0) + 1
        if k not in allowed_kinds.lower():
            issues.append(f"element type '{k.upper()}' not allowed: {e['raw'][:60]}")
            continue
        if bounds and k in bounds:
            if len(e["tokens"]) < 4:
                issues.append(f"malformed element: {e['raw'][:60]}")
                continue
            if len(e["tokens"]) > 4:
                issues.append(f"extra parameters not allowed on {e['name']}: {e['raw'][:60]}")
            v = spice_num(e["tokens"][3])
            lo, hi = bounds[k]
            if v is None:
                issues.append(f"{e['name']}: value '{e['tokens'][3]}' is not a plain number")
            elif not (lo <= v <= hi):
                issues.append(f"{e['name']}: value {v:g} outside allowed range [{lo:g}, {hi:g}]")
    for k, n in (max_count or {}).items():
        if counts.get(k, 0) > n:
            issues.append(f"too many '{k}' elements: {counts.get(k, 0)} > {n}")
    for k, n in (min_count or {}).items():
        if counts.get(k, 0) < n:
            issues.append(f"too few '{k}' elements: {counts.get(k, 0)} < {n}")
    return issues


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


def sexpr(text):
    """Parse KiCad s-expression text -> nested Python lists of strings (quoted strings lose their quotes)."""
    toks = re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', text)
    stack, cur = [], []
    for t in toks:
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            if not stack:
                raise ValueError("unbalanced ')'")
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1] if t.startswith('"') else t)
    if stack or len(cur) != 1:
        raise ValueError("unbalanced s-expression")
    return cur[0]


def _canon(node, drop=("uuid", "tstamp")):
    if isinstance(node, list):
        return "(" + " ".join(_canon(c) for c in node if not (isinstance(c, list) and c and c[0] in drop)) + ")"
    return str(node)


def kicad_board(path):
    """Structural summary of a .kicad_pcb for integrity checks (works for KiCad 7-9 text formats):
      {"ok": bool, "error": str,
       "nets": {"1": "VIN", ...},
       "footprints": {"R1": canonical text of the whole footprint incl. position, pads, pad nets},
       "tracks": [{"net": "VIN", "width": 0.25, "layer": "F.Cu", "start": [x, y], "end": [x, y], "length": mm}],
       "vias": [{"net": "GND", "at": [x, y], "size": mm, "drill": mm}],
       "outline": canonical text of all Edge.Cuts graphics, "zones": count, "arcs": count of arc tracks}
    Comparing "footprints", "nets" and "outline" of a submission with the locked original proves that
    parts were not moved, deleted, re-netted or reshaped and that the board outline is untouched."""
    out = {"ok": False, "error": "", "nets": {}, "footprints": {}, "tracks": [], "vias": [], "outline": "", "zones": 0, "arcs": 0}
    try:
        with open(path, errors="replace") as f:
            root = sexpr(f.read())
        if not root or root[0] != "kicad_pcb":
            raise ValueError("not a kicad_pcb file")
        get = lambda n, key: next((c for c in n if isinstance(c, list) and c and c[0] == key), None)
        edges = []
        for n in root[1:]:
            if not isinstance(n, list) or not n:
                continue
            k = n[0]
            if k == "net" and len(n) >= 3:
                out["nets"][n[1]] = n[2]
            elif k == "footprint":
                ref = None
                for c in n:
                    if isinstance(c, list) and len(c) >= 3 and ((c[0] == "fp_text" and c[1] == "reference") or
                                                                (c[0] == "property" and c[1] == "Reference")):
                        ref = c[2]
                out["footprints"][ref or f"?{len(out['footprints'])}"] = _canon(n)
            elif k == "segment":
                st, en = get(n, "start"), get(n, "end")
                a, b = [float(st[1]), float(st[2])], [float(en[1]), float(en[2])]
                out["tracks"].append({"net": out["nets"].get((get(n, "net") or [0, "0"])[1], ""),
                                      "width": float(get(n, "width")[1]), "layer": get(n, "layer")[1], "start": a,
                                      "end": b, "length": round(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5, 6)})
            elif k == "via":
                at = get(n, "at")
                out["vias"].append({"net": out["nets"].get((get(n, "net") or [0, "0"])[1], ""),
                                    "at": [float(at[1]), float(at[2])], "size": float(get(n, "size")[1]),
                                    "drill": float(get(n, "drill")[1])})
            elif k == "zone":
                out["zones"] += 1
            elif k == "arc":
                out["arcs"] += 1
            elif k.startswith("gr_") and (get(n, "layer") or [0, ""])[1] == "Edge.Cuts":
                edges.append(_canon(n))
        out["outline"] = " ".join(sorted(edges))
        out["ok"] = True
    except Exception as e:                       # malformed board -> ok False, never an exception
        out["error"] = f"{type(e).__name__}: {e}"[:300]
    return out


def kicad_drc(board_path, rules_path=None, timeout=180):
    """Run `kicad-cli pcb drc` (KiCad 9) on a COPY of the board, optionally with a locked custom-rules
    file (.kicad_dru syntax) that replaces any rules shipped next to the submission.
      -> {"ok": bool, "error": str, "violations": [{"type", "severity", "description", "items": [str]}],
          "unconnected": [same shape], "n_errors": int, "n_warnings": int, "n_unconnected": int}
    n_errors counts error-severity violations (e.g. clearance, track_width, shorting_items);
    n_unconnected counts nets that are not fully routed. Warnings (e.g. track_dangling,
    silk_overlap, lib_footprint_issues) are reported but should not normally be graded."""
    import shutil, tempfile
    res = {"ok": False, "error": "", "violations": [], "unconnected": [], "n_errors": 0, "n_warnings": 0, "n_unconnected": 0}
    d = tempfile.mkdtemp(prefix="drc_")
    try:
        shutil.copy(board_path, os.path.join(d, "board.kicad_pcb"))
        if rules_path:
            shutil.copy(rules_path, os.path.join(d, "board.kicad_dru"))
        rc, out = run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm",
                       "--output", "drc.json", "board.kicad_pcb"], cwd=d, timeout=timeout)
        rep = os.path.join(d, "drc.json")
        if rc != 0 or not os.path.isfile(rep):
            res["error"] = f"kicad-cli exited {rc}: {out[-400:]}"
            return res
        with open(rep) as f:
            data = json.load(f)
        slim = lambda v: {"type": v.get("type"), "severity": v.get("severity"), "description": v.get("description"),
                          "items": [i.get("description") for i in v.get("items", [])]}
        res["violations"] = [slim(v) for v in data.get("violations", [])]
        res["unconnected"] = [slim(v) for v in data.get("unconnected_items", [])]
        res["n_errors"] = sum(v["severity"] == "error" for v in res["violations"])
        res["n_warnings"] = sum(v["severity"] == "warning" for v in res["violations"])
        res["n_unconnected"] = len(res["unconnected"])
        res["ok"] = True
        return res
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {e}"[:300]
        return res
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ----------------------------------------------------------------------------- routing geometry
# Pure-geometry measurements on the straight track segments of a board (no simulation). Used by
# high-speed routing tasks: length matching, spacing for crosstalk, reference-plane voids, bend angles.

def kicad_pads(path):
    """[{"ref", "pad", "net", "at": [x, y], "size": [w, h]}] with ABSOLUTE pad-centre coordinates (mm).
    Footprint rotation is applied (KiCad convention: positive angle = counter-clockwise on screen, y down)."""
    import math
    with open(path, errors="replace") as f:
        root = sexpr(f.read())
    get = lambda n, key: next((c for c in n if isinstance(c, list) and c and c[0] == key), None)
    pads = []
    for n in root[1:]:
        if not (isinstance(n, list) and n and n[0] == "footprint"):
            continue
        at = get(n, "at") or ["at", "0", "0"]
        fx, fy, rot = float(at[1]), float(at[2]), math.radians(float(at[3])) if len(at) > 3 else 0.0
        ref = next((c[2] for c in n if isinstance(c, list) and len(c) >= 3 and
                    ((c[0] == "fp_text" and c[1] == "reference") or (c[0] == "property" and c[1] == "Reference"))), "?")
        for c in n:
            if isinstance(c, list) and c and c[0] == "pad":
                pa, sz, net = get(c, "at") or ["at", "0", "0"], get(c, "size") or ["size", "0", "0"], get(c, "net")
                px, py = float(pa[1]), float(pa[2])
                x = fx + px * math.cos(rot) + py * math.sin(rot)
                y = fy - px * math.sin(rot) + py * math.cos(rot)
                pads.append({"ref": ref, "pad": c[1], "net": net[2] if net and len(net) > 2 else "",
                             "at": [round(x, 6), round(y, 6)], "size": [float(sz[1]), float(sz[2])]})
    return pads


def _pt_seg(p, a, b):
    """Distance from point p to segment a-b."""
    ax, ay, bx, by, px, py = a[0], a[1], b[0], b[1], p[0], p[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def _seg_cross(a, b, c, d):
    o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = o(a, b, c), o(a, b, d), o(c, d, a), o(c, d, b)
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0) and o1 * o2 != 0 and o3 * o4 != 0


def seg_dist(a, b, c, d):
    """Minimum distance between centre-lines of segments a-b and c-d (0 if they cross)."""
    if _seg_cross(a, b, c, d):
        return 0.0
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def seg_rect_dist(a, b, rect):
    """Minimum distance between segment a-b and the axis-aligned rectangle [x0, y0, x1, y1] (0 if it
    touches or lies inside the rectangle)."""
    x0, y0, x1, y1 = min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return 0.0
    cs = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return min(seg_dist(a, b, cs[i], cs[(i + 1) % 4]) for i in range(4))


def route_report(board_path, nets, gap_other=None, gap_same=None, voids=(), void_margin=0.0, snap=1e-4):
    """Geometry report for the routed tracks of the named `nets` (list of net names) on a .kicad_pcb.

    Returns {"ok": bool, "error": str, "nets": {name: {...}}, "min_gap_other": {...}|None,
             "gap_other_violations": [...], "void_violations": [...], "length_spread": float|None}
    Per net:
      "n_segments", "length" (mm, sum of straight segment lengths), "widths" (sorted distinct widths),
      "layers" (sorted distinct layers), "n_vias",
      "simple_path": True iff the segments form ONE unbranched chain (every segment end meets exactly one
                     other segment end, except the two chain ends) — no stubs, forks, loops or gaps,
      "ends": the two chain end points [[x, y], [x, y]] (None unless simple_path),
      "ends_on_pads": True iff the two chain ends coincide (within 0.005 mm) with the centres of the
                      net's two pads,
      "max_angle_error_deg": largest deviation of any segment direction from a multiple of 45 degrees,
      "min_segment": shortest segment length,
      "min_joint_angle_deg": smallest interior angle between two segments that meet at a shared end point
                      (180 = straight on, 90 = right-angle bend, 0 = the track doubles back on itself);
                      None if the net has no joint,
      "min_gap_same": smallest EDGE-TO-EDGE distance between two segments of this net that do not share
                      an end point (None if fewer than 3 segments); "gap_same_violations" lists pairs
                      below `gap_same` as [i, j, gap] with i, j = segment order in the file for this net.
    Between nets (same layer only): "min_gap_other" = {"gap": mm, "nets": [a, b]} is the smallest
    edge-to-edge distance between tracks of two DIFFERENT listed nets; "gap_other_violations" lists
    [net_a, i, net_b, j, gap] for every pair below `gap_other`.
    "void_violations": [net, i, void_index, clearance] for every segment whose copper edge comes closer
    than `void_margin` to (or overlaps) one of the `voids` rectangles [x0, y0, x1, y1].
    "length_spread" = max - min of "length" over the listed nets.
    Edge-to-edge distance = centre-line distance minus half of each track width. Arc tracks are not
    measured; graders should reject boards where kicad_board()["arcs"] > 0."""
    import math
    out = {"ok": False, "error": "", "nets": {}, "min_gap_other": None, "gap_other_violations": [],
           "void_violations": [], "length_spread": None}
    b = kicad_board(board_path)
    if not b["ok"]:
        out["error"] = b["error"]
        return out
    try:
        pads = kicad_pads(board_path)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"[:300]
        return out
    key = lambda p: (round(p[0] / snap), round(p[1] / snap))
    segs = {n: [t for t in b["tracks"] if t["net"] == n] for n in nets}
    for n in nets:
        ts = segs[n]
        r = {"n_segments": len(ts), "length": round(sum(t["length"] for t in ts), 6),
             "widths": sorted({t["width"] for t in ts}), "layers": sorted({t["layer"] for t in ts}),
             "n_vias": sum(v["net"] == n for v in b["vias"]), "simple_path": False, "ends": None,
             "ends_on_pads": False, "max_angle_error_deg": None, "min_segment": None, "min_joint_angle_deg": None,
             "min_gap_same": None,
             "gap_same_violations": []}
        if ts:
            r["min_segment"] = round(min(t["length"] for t in ts), 6)
            errs = []
            for t in ts:
                if t["length"] > 0:
                    a = math.degrees(math.atan2(t["end"][1] - t["start"][1], t["end"][0] - t["start"][0])) % 45.0
                    errs.append(min(a, 45.0 - a))
                else:
                    errs.append(45.0)
            r["max_angle_error_deg"] = round(max(errs), 4)
            deg = {}
            for t in ts:
                for p in (t["start"], t["end"]):
                    deg.setdefault(key(p), []).append(p)
            ends = [v[0] for v in deg.values() if len(v) == 1]
            away = {}                                   # node -> unit vectors pointing away along each segment
            for t in ts:
                if t["length"] > 0:
                    ux, uy = (t["end"][0] - t["start"][0]) / t["length"], (t["end"][1] - t["start"][1]) / t["length"]
                    away.setdefault(key(t["start"]), []).append((ux, uy))
                    away.setdefault(key(t["end"]), []).append((-ux, -uy))
            angs = [math.degrees(math.acos(max(-1.0, min(1.0, v[i][0] * v[j][0] + v[i][1] * v[j][1]))))
                    for v in away.values() for i in range(len(v)) for j in range(i + 1, len(v))]
            r["min_joint_angle_deg"] = round(min(angs), 3) if angs else None
            if all(len(v) <= 2 for v in deg.values()) and len(ends) == 2 and len(deg) == len(ts) + 1 \
                    and all(t["length"] > 0 for t in ts):
                # a forest with n+1 nodes, n edges, max degree 2 and exactly two leaves is a single chain
                r["simple_path"], r["ends"] = True, ends
                pc = [p["at"] for p in pads if p["net"] == n]
                near = lambda e, c: abs(e[0] - c[0]) <= 0.005 and abs(e[1] - c[1]) <= 0.005
                r["ends_on_pads"] = len(pc) == 2 and ((near(ends[0], pc[0]) and near(ends[1], pc[1])) or
                                                     (near(ends[0], pc[1]) and near(ends[1], pc[0])))
            best = None
            for i in range(len(ts)):
                for j in range(i + 1, len(ts)):
                    ki, kj = {key(ts[i]["start"]), key(ts[i]["end"])}, {key(ts[j]["start"]), key(ts[j]["end"])}
                    if ki & kj or ts[i]["layer"] != ts[j]["layer"]:
                        continue
                    g = seg_dist(ts[i]["start"], ts[i]["end"], ts[j]["start"], ts[j]["end"]) - (ts[i]["width"] + ts[j]["width"]) / 2
                    best = g if best is None else min(best, g)
                    if gap_same is not None and g < gap_same - 1e-6:
                        r["gap_same_violations"].append([i, j, round(g, 4)])
            r["min_gap_same"] = None if best is None else round(best, 6)
            for i, t in enumerate(ts):
                for vi, rect in enumerate(voids):
                    c = seg_rect_dist(t["start"], t["end"], rect) - t["width"] / 2
                    if c < void_margin - 1e-6:
                        out["void_violations"].append([n, i, vi, round(c, 4)])
        out["nets"][n] = r
    best = None
    for ia, na in enumerate(nets):
        for nb in nets[ia + 1:]:
            for i, s in enumerate(segs[na]):
                for j, t in enumerate(segs[nb]):
                    if s["layer"] != t["layer"]:
                        continue
                    g = seg_dist(s["start"], s["end"], t["start"], t["end"]) - (s["width"] + t["width"]) / 2
                    if best is None or g < best["gap"]:
                        best = {"gap": round(g, 6), "nets": [na, nb]}
                    if gap_other is not None and g < gap_other - 1e-6:
                        out["gap_other_violations"].append([na, i, nb, j, round(g, 4)])
    out["min_gap_other"] = best
    ls = [out["nets"][n]["length"] for n in nets if out["nets"][n]["n_segments"]]
    if len(ls) == len(nets) and ls:
        out["length_spread"] = round(max(ls) - min(ls), 6)
    out["ok"] = True
    return out


class Grader:
    """Accumulates checks and emits the grading protocol: the LAST stdout line is a JSON object
    {"passed": bool, "reward": 0.0|1.0, "checks": [...], "margins": {...}, "errors": [...]}."""

    def __init__(self):
        self.checks, self.errors = [], []

    def check(self, name, value, lo=None, hi=None, unit=""):
        """Numeric limit check: passes iff value is a finite number with lo <= value <= hi."""
        ok, margin = False, None
        if isinstance(value, (int, float)) and value == value and abs(value) != float("inf"):
            # margin: distance to the nearest limit, relative to the window width for two-sided
            # limits (0 = on an edge, 0.5 = centred) and to |limit| for one-sided limits.
            if lo is not None and hi is not None and hi > lo:
                margin = min(value - lo, hi - value) / (hi - lo)
            elif lo is not None:
                margin = (value - lo) / (abs(lo) if lo else 1.0)
            elif hi is not None:
                margin = (hi - value) / (abs(hi) if hi else 1.0)
            else:
                margin = 0.0
            ok = margin >= 0
        else:
            value = None
        self.checks.append({"name": name, "value": value, "lo": lo, "hi": hi, "unit": unit, "passed": ok,
                            "margin": None if margin is None else round(margin, 6)})
        return ok

    def count(self, name, value, max=0):
        """Integer budget check (e.g. number of DRC errors <= 0). Unlike check() it carries no margin."""
        ok = isinstance(value, int) and not isinstance(value, bool) and value <= max
        self.checks.append({"name": name, "value": value if isinstance(value, int) else None, "hi": max,
                            "kind": "count", "passed": ok, "margin": None})
        return ok

    def require(self, name, cond, detail=""):
        """Boolean structural / anti-cheat check."""
        self.checks.append({"name": name, "passed": bool(cond), "detail": str(detail)[:500], "margin": None})
        return bool(cond)

    def error(self, msg):
        self.errors.append(str(msg)[:1000])

    def finish(self):
        passed = bool(self.checks) and all(c["passed"] for c in self.checks) and not self.errors
        margins = {c["name"]: c["margin"] for c in self.checks if c.get("margin") is not None}
        print(json.dumps({"passed": passed, "reward": 1.0 if passed else 0.0, "checks": self.checks,
                          "margins": margins, "errors": self.errors}))
        sys.stdout.flush()
        sys.exit(0)


def guard(main):
    """Run main(grader); any uncaught exception becomes a graded failure with oracle_exception=True."""
    g = Grader()
    try:
        main(g)
    except SystemExit:
        raise
    except Exception:
        print(json.dumps({"passed": False, "reward": 0.0, "checks": g.checks, "margins": {},
                          "errors": g.errors + [traceback.format_exc()[-1500:]], "oracle_exception": True}))
        sys.exit(0)
    g.finish()
