"""eelib: small, deterministic helper library available to every oracle_grade.py inside the worker image.

It standardises (a) running headless solvers, (b) parsing results, (c) static anti-cheat audits of
submitted netlists and (d) the grading output protocol. Oracles should use `Grader` so that every
numeric limit is reported with an explicit pass/fail and a relative margin.
"""
import json, os, re, subprocess, sys, tempfile, traceback

__all__ = ["run", "ngspice", "meas", "spice_num", "parse_netlist", "audit_netlist", "subckt_ports", "element_values",
           "scaled_netlist", "sexpr",
           "kicad_board", "kicad_drc", "kicad_pads", "Grader", "guard"]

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
