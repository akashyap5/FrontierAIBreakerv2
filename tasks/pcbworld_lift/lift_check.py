#!/usr/bin/env python3
"""Clean-pass check for the board lifted from PCBWorld: the same check for the solver and the grader.

  python3 check_board.py [board.kicad_pcb]

1. Fixed objects: footprints (with pads and their nets), net list, board outline and pour definitions must equal
   the unrouted board; no graphics on copper layers; tracks only on F.Cu and B.Cu.
2. Sizes: every track at least as wide as its net class, every via at least the class via (PCBWorld's router
   always uses the class sizes).
3. PCBWorld's clean pass: refill the pours, then `kicad-cli pcb drc --severity-error --all-track-errors` under the
   board's own project rules: zero violations and zero unconnected items.
"""
import json, os, shutil, subprocess, sys, tempfile
import eelib

REFILL = "import pcbnew,sys\nb=pcbnew.LoadBoard(sys.argv[1])\npcbnew.ZONE_FILLER(b).Fill(b.Zones())\npcbnew.SaveBoard(sys.argv[2],b)\n"
DROP = ("uuid", "tstamp", "filled_polygon", "filled_areas_thickness", "island")


def _canon(node, drop):
    if isinstance(node, list):
        return "(" + " ".join(_canon(c, drop) for c in node if not (isinstance(c, list) and c and c[0] in drop)) + ")"
    return str(node)


def _get(n, k):
    return next((c for c in n if isinstance(c, list) and c and c[0] == k), None)


def fingerprint(path):
    b = eelib.kicad_board(path)
    if not b["ok"]:
        return {"ok": False, "error": b["error"]}
    with open(path, errors="replace") as f:
        root = eelib.sexpr(f.read())
    zones = sorted(_canon(n, DROP) for n in root[1:] if isinstance(n, list) and n and n[0] == "zone")
    cu_gfx = sum(1 for n in root[1:] if isinstance(n, list) and n and str(n[0]).startswith("gr_")
                 and str((_get(n, "layer") or [0, ""])[1]).endswith(".Cu"))
    copper = []                                  # (kind, net name, width or via size, drill, layer)
    for n in root[1:]:
        if isinstance(n, list) and n and n[0] in ("segment", "arc"):
            copper.append((n[0], b["nets"].get((_get(n, "net") or [0, "0"])[1], ""), float(_get(n, "width")[1]), 0.0, (_get(n, "layer") or [0, ""])[1]))
        elif isinstance(n, list) and n and n[0] == "via":
            copper.append(("via", b["nets"].get((_get(n, "net") or [0, "0"])[1], ""), float(_get(n, "size")[1]), float(_get(n, "drill")[1]), ""))
    return {"ok": True, "error": "", "footprints": b["footprints"], "nets": b["nets"], "outline": b["outline"], "zones": zones,
            "copper_graphics": cu_gfx, "copper": copper}


def refill_and_drc(board, pro, timeout=280):
    d = tempfile.mkdtemp(prefix="lift_")
    try:
        shutil.copy(board, os.path.join(d, "in.kicad_pcb"))
        shutil.copy(pro, os.path.join(d, "in.kicad_pro"))            # the pours are filled under the project's clearances
        r = subprocess.run(["python3", "-c", REFILL, os.path.join(d, "in.kicad_pcb"), os.path.join(d, "board.kicad_pcb")],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not os.path.isfile(os.path.join(d, "board.kicad_pcb")):
            return {"ok": False, "error": "pour refill failed: " + (r.stderr or r.stdout)[-300:], "violations": [], "unconnected": []}
        shutil.copy(pro, os.path.join(d, "board.kicad_pro"))         # after the save, so the rules are the locked ones
        r = subprocess.run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-error", "--all-track-errors", "--units", "mm",
                            "--output", "drc.json", "board.kicad_pcb"], cwd=d, capture_output=True, text=True, timeout=timeout)
        rep = os.path.join(d, "drc.json")
        if not os.path.isfile(rep):
            return {"ok": False, "error": f"kicad-cli exited {r.returncode}: {(r.stderr or r.stdout)[-300:]}", "violations": [], "unconnected": []}
        data = json.load(open(rep))
        slim = lambda v: {"type": v.get("type"), "description": v.get("description"),
                          "items": [(i.get("description"), i.get("pos")) for i in v.get("items", [])]}
        return {"ok": True, "error": "", "violations": [slim(v) for v in data.get("violations", []) if v.get("severity") == "error"],
                "unconnected": [slim(v) for v in data.get("unconnected_items", [])]}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:300], "violations": [], "unconnected": []}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check(board, unrouted, pro, sizes):
    """sizes: {"default_width", "net_width": {net: mm}, "via_size", "via_drill"}"""
    out = {"parses": False, "error": "", "fixed": [], "size_errors": [], "drc_ok": False, "violations": [], "unconnected": [],
           "n_tracks": 0, "n_vias": 0}
    new, old = fingerprint(board), fingerprint(unrouted)
    if not new["ok"]:
        out["error"] = new["error"]
        return out
    out["parses"] = True
    out["fixed"] = [("footprints_unchanged", new["footprints"] == old["footprints"], "parts or pads were moved, edited, added or removed"),
                    ("nets_unchanged", new["nets"] == old["nets"], "the net list was edited"),
                    ("outline_unchanged", new["outline"] == old["outline"], "the board outline was edited"),
                    ("pours_unchanged", new["zones"] == old["zones"], "a copper pour was added, removed or redefined"),
                    ("no_copper_graphics_added", new["copper_graphics"] == old["copper_graphics"], "graphic items were added on a copper layer"),
                    ("allowed_layers_only", all(c[4] in ("F.Cu", "B.Cu") for c in new["copper"] if c[0] != "via"), "tracks are only allowed on F.Cu and B.Cu")]
    for kind, net, w, drill, layer in new["copper"]:
        if kind == "via":
            out["n_vias"] += 1
            if w < sizes["via_size"] - 1e-6 or drill < sizes["via_drill"] - 1e-6:
                out["size_errors"].append(f"via on {net}: {w}/{drill} mm, needs at least {sizes['via_size']}/{sizes['via_drill']} mm")
        else:
            out["n_tracks"] += 1
            need = sizes["net_width"].get(net, sizes["default_width"])
            if w < need - 1e-6:
                out["size_errors"].append(f"{kind} on {net} ({layer}): {w} mm wide, its net class needs {need} mm")
    drc = refill_and_drc(board, pro)
    out["drc_ok"], out["error"] = drc["ok"], drc["error"]
    out["violations"], out["unconnected"] = drc["violations"], drc["unconnected"]
    out["clean_pass"] = bool(drc["ok"] and all(ok for _, ok, _ in out["fixed"]) and not out["size_errors"]
                             and not drc["violations"] and not drc["unconnected"])
    return out


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    board = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "board.kicad_pcb")
    r = check(board, os.path.join(here, "board_unrouted.kicad_pcb"), os.path.join(here, "board.kicad_pro"),
              json.load(open(os.path.join(here, "sizes.json"))))
    if not r["parses"]:
        print("board does not parse:", r["error"])
        print("NOT A CLEAN PASS")
        sys.exit(1)
    for name, ok, detail in r["fixed"]:
        print(f"{name}: {'ok' if ok else 'FAILED: ' + detail}")
    print(f"tracks {r['n_tracks']}, vias {r['n_vias']}")
    print(f"undersized tracks or vias: {len(r['size_errors'])}")
    for e in r["size_errors"][:15]:
        print("   ", e)
    if not r["drc_ok"]:
        print("DRC did not run:", r["error"])
    print(f"DRC error-level violations: {len(r['violations'])}")
    for v in r["violations"][:25]:
        print("   ", v["type"], "|", v["description"], "|", "; ".join(f"{d} @ {p}" for d, p in v["items"])[:240])
    print(f"unconnected items: {len(r['unconnected'])}")
    for v in r["unconnected"][:40]:
        print("   ", "; ".join(f"{d} @ {p}" for d, p in v["items"])[:240])
    print("CLEAN PASS" if r.get("clean_pass") else "NOT A CLEAN PASS")
    sys.exit(0 if r.get("clean_pass") else 1)


if __name__ == "__main__":
    main()
