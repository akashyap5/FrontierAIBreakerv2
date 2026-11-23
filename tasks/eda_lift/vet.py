"""Objective-defect report for a submitted KiCad project. Runs inside a worker pod:

  python3 vet.py PROJECT_DIR STEM          -> one JSON object on stdout

EDA Bench's score compares a submission with one reference board and is known to reject some valid designs, so a
low score alone is not counted as a real failure. This report lists defects that do not depend on the reference:
copper shorts and open connections on the board (KiCad DRC), board and schematic that disagree (KiCad's
schematic-parity test), electrical-rule errors in the schematic (KiCad ERC), and an inventory of parts, nets and
copper so that a required function that is simply absent can be seen.
"""
import collections, json, os, subprocess, sys


def run(cmd, cwd):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=240)
        return r.returncode, (r.stdout + r.stderr)[-400:]
    except Exception as e:
        return -1, f"{type(e).__name__}: {e}"[:300]


def main(d, stem):
    out = {"files": {e: os.path.getsize(os.path.join(d, stem + e)) if os.path.isfile(os.path.join(d, stem + e)) else 0
                     for e in (".kicad_pro", ".kicad_sch", ".kicad_pcb")}}
    rc, msg = run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--schematic-parity",
                   "--output", "/tmp/vet_drc.json", stem + ".kicad_pcb"], d)
    if os.path.isfile("/tmp/vet_drc.json"):
        j = json.load(open("/tmp/vet_drc.json"))
        errs = [v for v in j.get("violations", []) if v.get("severity") == "error"]
        out["board"] = {"errors_by_type": dict(collections.Counter(v["type"] for v in errs)),
                        "unconnected": len(j.get("unconnected_items", [])),
                        "shorts": [v["description"][:120] + " | " + "; ".join(i.get("description", "")[:60] for i in v.get("items", []))
                                   for v in errs if v["type"] in ("shorting_items", "tracks_crossing")][:12],
                        "open": ["; ".join(i.get("description", "")[:60] for i in v.get("items", [])) for v in j.get("unconnected_items", [])][:12],
                        "parity": [v.get("description", "")[:160] for v in j.get("schematic_parity", [])][:20],
                        "parity_count": len(j.get("schematic_parity", []))}
    else:
        out["board"] = {"drc_failed": msg}
    rc, msg = run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "--output", "/tmp/vet_erc.json", stem + ".kicad_sch"], d)
    if os.path.isfile("/tmp/vet_erc.json"):
        j = json.load(open("/tmp/vet_erc.json"))
        vs = [v for s in j.get("sheets", []) for v in s.get("violations", [])]
        out["schematic"] = {"errors_by_type": dict(collections.Counter(v["type"] for v in vs if v.get("severity") == "error")),
                            "warnings_by_type": dict(collections.Counter(v["type"] for v in vs if v.get("severity") == "warning"))}
    else:
        out["schematic"] = {"erc_failed": msg}
    try:
        import pcbnew
        b = pcbnew.LoadBoard(os.path.join(d, stem + ".kicad_pcb"))
        bb = b.GetBoardEdgesBoundingBox()
        nets = collections.defaultdict(list)
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname():
                    nets[p.GetNetname()].append(f"{fp.GetReference()}.{p.GetNumber()}")
        out["inventory"] = {"outline_mm": [round(pcbnew.ToMM(bb.GetWidth()), 1), round(pcbnew.ToMM(bb.GetHeight()), 1)],
                            "parts": {fp.GetReference(): [fp.GetValue()[:24], len(list(fp.Pads()))] for fp in b.GetFootprints()},
                            "nets": {k: sorted(v) for k, v in sorted(nets.items())},
                            "tracks": len([t for t in b.GetTracks() if t.GetClass() != "PCB_VIA"]),
                            "vias": len([t for t in b.GetTracks() if t.GetClass() == "PCB_VIA"]), "zones": len(list(b.Zones())),
                            "track_widths_mm": dict(collections.Counter(round(pcbnew.ToMM(t.GetWidth()), 3) for t in b.GetTracks() if t.GetClass() != "PCB_VIA"))}
    except Exception as e:
        out["inventory"] = {"error": f"{type(e).__name__}: {e}"[:300]}
    print(json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
