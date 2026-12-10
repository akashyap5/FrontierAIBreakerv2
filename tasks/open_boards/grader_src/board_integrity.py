"""Board integrity for an open-boards routing task: everything except the target nets' copper must equal the starter.

The comparison is made on KiCad's own file text. The submission (and, once, the starter) is loaded with the
locked project, refilled and saved by pcbnew, so both files come from the same writer. The saved text is split
into its top-level items (footprints with their pads, net declarations, setup and stack-up, zones with their
outlines, graphics, every other net's tracks/arcs/vias, groups, generators...). Tracks, arcs and vias on the
target nets are dropped, and every zone's fill (its filled_polygon blocks and its filled flag) is removed,
because fill is regenerated around whatever is routed. Each remaining item's text is hashed; the multiset of
hashes must equal the starter's. Nothing is hand-picked: a moved pad, a changed pad net, a new via drill, a
moved arc midpoint, an edited stack-up or a zone outline change all alter an item's text.

The starter's digest is precomputed (oracle/starter_integrity_digest.json) for the KiCad version that wrote it;
under another KiCad version it is rebuilt from the shipped starter board.
"""
import collections
import hashlib
import json
import os
import re

import pcbnew

TOP_LEVEL_ITEM_PREFIX = "\t("          # pcbnew writes every top-level item on a line starting with one tab
COPPER_ITEM_HEADS = ("\t(segment", "\t(arc", "\t(via")
ZONE_HEAD = "\t(zone"
FILL_BLOCK_HEAD = "(filled_polygon"
FILLED_FLAG = "(fill yes"
UNFILLED_FLAG = "(fill"
NET_DECLARATION = re.compile(r'^\t\(net (\d+) "((?:[^"\\]|\\.)*)"\)$', re.MULTILINE)
NET_REFERENCE = re.compile(r"^\t\t\(net (\d+)\)$", re.MULTILINE)
LABEL_CHARS = 160                       # how much of an item's text is shown when it differs
MAX_REPORTED_ITEMS = 8


def top_level_items(text):
    """The text of every top-level item of a saved .kicad_pcb, one string per item."""
    items, current = [], None
    for line in text.split("\n"):
        if line.startswith(TOP_LEVEL_ITEM_PREFIX):
            if current is not None:
                items.append("\n".join(current))
            current = [line]
        elif current is not None:
            current.append(line)
    if current is not None:
        items.append("\n".join(current))
    return items


def target_net_codes(text, target_nets):
    """Net codes the saved file uses for the target nets."""
    unescape = lambda name: name.replace('\\"', '"').replace("\\\\", "\\")
    return {code for code, name in NET_DECLARATION.findall(text) if unescape(name) in target_nets}


def is_target_copper(item, codes):
    """A segment, arc or via on one of the target nets."""
    if not item.startswith(COPPER_ITEM_HEADS):
        return False
    match = NET_REFERENCE.search(item)
    return match is not None and match.group(1) in codes


def without_fill(zone_item):
    """A zone's text without its filled polygons and filled flag."""
    kept, skipping, depth = [], False, 0
    for line in zone_item.split("\n"):
        if not skipping and line.strip().startswith(FILL_BLOCK_HEAD):
            skipping, depth = True, 0
        if skipping:
            depth += line.count("(") - line.count(")")
            if depth <= 0:
                skipping = False
            continue
        kept.append(line.replace(FILLED_FLAG, UNFILLED_FLAG))
    return "\n".join(kept)


def canonical_items(board_path, target_nets):
    """Top-level items of a pcbnew-saved board without target copper and without zone fill."""
    with open(board_path, encoding="utf-8") as handle:
        text = handle.read()
    codes = target_net_codes(text, target_nets)
    items = []
    for item in top_level_items(text):
        if is_target_copper(item, codes):
            continue
        items.append(without_fill(item) if item.startswith(ZONE_HEAD) else item)
    return items


def item_label(item_text):
    """A one-line description of an item for reports."""
    return " ".join(item_text.split())[:LABEL_CHARS]


def digest(items):
    """{sha256: count} and {sha256: label} for a list of item texts."""
    counts = collections.Counter()
    labels = {}
    for text in items:
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        counts[key] += 1
        labels.setdefault(key, item_label(text))
    return {"kicad_version": pcbnew.Version(), "counts": dict(counts), "labels": labels}


def load_starter_digest(digest_path):
    """The shipped starter digest, or None when it was written by another KiCad version."""
    if not os.path.exists(digest_path):
        return None
    with open(digest_path, encoding="utf-8") as handle:
        starter = json.load(handle)
    return starter if starter.get("kicad_version") == pcbnew.Version() else None


def compare(starter, submitted):
    """Items added to / removed from the starter: counts and the first few labels of each."""
    before = collections.Counter(starter["counts"])
    after = collections.Counter(submitted["counts"])
    added = after - before
    removed = before - after
    return {"added_count": sum(added.values()), "removed_count": sum(removed.values()),
            "added": [submitted["labels"][key] for key in list(added)[:MAX_REPORTED_ITEMS]],
            "removed": [starter["labels"][key] for key in list(removed)[:MAX_REPORTED_ITEMS]]}
