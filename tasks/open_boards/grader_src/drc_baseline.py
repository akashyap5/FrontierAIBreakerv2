"""DRC of a submitted board against the starter's DRC baseline, for an open-boards routing task (from JETSON-PCIE-X4 v2).

Both boards are graded the same way: the board is copied into a scratch folder next to the oracle's locked
.kicad_pro / .kicad_dru, loaded by pcbnew (so net classes and custom rules apply to the fill), every zone is
refilled, the board is saved, and kicad-cli runs DRC on the saved file with --severity-all.

KiCad 9 writes the report as {"violations": [...], "unconnected_items": [...]}, each entry with "type",
"severity", "description" and a nested "items" list ({"description", "pos": {"x", "y"}, "uuid"}).

An entry is identified by its type and its affected items (each item's UUID and position, rounded to
POSITION_DECIMALS). A submission fails on every entry, on any net and of any severity, whose identity is not in
the starter's baseline (counted as a multiset, so a second copy of a pre-existing entry is new too), and on every
unconnected item that involves a target net, whether or not the starter had it.

The starter's baseline is precomputed (oracle/starter_drc_baseline.json) for the KiCad version that wrote it;
under another KiCad version it is rebuilt from the shipped starter board.
"""
import collections
import json
import os
import shutil
import subprocess

import pcbnew

DRC_TIMEOUT_S = 200
POSITION_DECIMALS = 3                   # 1 um: positions of unchanged items are written identically
REPORT_TAIL_CHARS = 800
MAX_REPORTED_ENTRIES = 12
SCRATCH_STEM = "graded"
BOARD_SUFFIX = ".kicad_pcb"
PROJECT_SUFFIX = ".kicad_pro"
RULES_SUFFIX = ".kicad_dru"
REPORT_NAME = "drc.json"


def stage_board(board_path, locked_project, locked_rules, work_dir):
    """Copy the board next to the locked project and rules; return the scratch board path."""
    os.makedirs(work_dir, exist_ok=True)
    staged = os.path.join(work_dir, SCRATCH_STEM + BOARD_SUFFIX)
    shutil.copyfile(board_path, staged)
    shutil.copyfile(locked_project, os.path.join(work_dir, SCRATCH_STEM + PROJECT_SUFFIX))
    shutil.copyfile(locked_rules, os.path.join(work_dir, SCRATCH_STEM + RULES_SUFFIX))
    return staged


def load_and_refill(staged_board_path):
    """Load the staged board (with its locked project), refill every zone, save it in place; return the board."""
    board = pcbnew.LoadBoard(staged_board_path)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(staged_board_path, board)
    return board


def run_drc(staged_board_path):
    """kicad-cli DRC on the saved, refilled board: (report dict or None, log tail)."""
    report_path = os.path.join(os.path.dirname(staged_board_path), REPORT_NAME)
    command = ["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--output", report_path,
               staged_board_path]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=DRC_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return None, "kicad-cli DRC timed out after %d s" % DRC_TIMEOUT_S
    log = (completed.stdout + completed.stderr)[-REPORT_TAIL_CHARS:]
    if not os.path.exists(report_path):
        return None, "kicad-cli DRC produced no report: " + log
    with open(report_path, encoding="utf-8") as handle:
        report = json.load(handle)
    os.remove(report_path)
    return report, log


def entries(report):
    """Every violation and unconnected item of a KiCad 9 DRC report."""
    return list(report.get("violations", [])) + list(report.get("unconnected_items", []))


def entry_identity(entry):
    """Type plus the sorted (uuid, x, y) of every affected item."""
    items = []
    for item in entry.get("items", []):
        position = item.get("pos") or {}
        items.append((str(item.get("uuid", "")),
                      round(float(position.get("x", 0.0)), POSITION_DECIMALS),
                      round(float(position.get("y", 0.0)), POSITION_DECIMALS)))
    return json.dumps([entry.get("type", ""), sorted(items)])


def baseline_from_report(report):
    """{identity: count} of a starter report, with the KiCad version that produced it."""
    counts = collections.Counter(entry_identity(entry) for entry in entries(report))
    return {"kicad_version": pcbnew.Version(), "kicad_cli_version": report.get("kicad_version"),
            "counts": dict(counts)}


def load_baseline(baseline_path):
    """The shipped starter baseline, or None when it was written by another KiCad version."""
    if not os.path.exists(baseline_path):
        return None
    with open(baseline_path, encoding="utf-8") as handle:
        baseline = json.load(handle)
    return baseline if baseline.get("kicad_version") == pcbnew.Version() else None


def mentions_target_net(entry, target_nets):
    """True when any affected item of the entry is on one of the target nets."""
    descriptions = [str(item.get("description", "")) for item in entry.get("items", [])]
    return any("[%s]" % net in description for net in target_nets for description in descriptions)


def compare(report, baseline, target_nets):
    """New entries versus the baseline, and unconnected items on the target nets."""
    remaining = collections.Counter(baseline["counts"])
    new_entries = []
    for entry in entries(report):
        identity = entry_identity(entry)
        if remaining[identity] > 0:
            remaining[identity] -= 1
        else:
            new_entries.append(entry)
    target_unconnected = [entry for entry in report.get("unconnected_items", [])
                          if mentions_target_net(entry, target_nets)]
    return {"new": new_entries, "target_unconnected": target_unconnected}


def summarise(entry):
    """A compact, JSON-safe description of one DRC entry for the grade detail."""
    return {"type": entry.get("type"), "severity": entry.get("severity"),
            "description": entry.get("description"),
            "items": [str(item.get("description", "")) + " @ " + json.dumps(item.get("pos"))
                      for item in entry.get("items", [])]}
