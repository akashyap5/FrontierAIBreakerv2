"""Certify the shared L2/L4 webs from the serialized starter. All arithmetic in the cut sweep is rational."""

import json
from fractions import Fraction as Q
from itertools import combinations, pairwise
from trial import HERE, LEFT, RIGHT, apply_artwork, board_gen, example, geometry
import math
import sys

sys.path.insert(0, str(HERE.parents[2] / "docker"))
import eelib


def children(node, key):
    return [child for child in node if isinstance(child, list) and child[0] == key]


def value(node, key):
    return children(node, key)[0][1:]


def polygon(zone):
    return [tuple(map(Q, p[1:])) for p in value(children(zone, "polygon")[0], "pts")]


def intercept(a, b, x):
    return a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])


def span(points, x):
    heights = [
        intercept(a, b, x)
        for a, b in zip(points, points[1:] + points[:1])
        if min(a[0], b[0]) <= x <= max(a[0], b[0]) and a[0] != b[0]
    ]
    return (min(heights), max(heights)) if heights else None


def subtract(intervals, lo, hi):
    remaining = []
    for a, b in intervals:
        if a < min(lo, b):
            remaining.append((a, min(lo, b)))
        if max(hi, a) < b:
            remaining.append((max(hi, a), b))
    return remaining


def certificate():
    root = eelib.sexpr(apply_artwork((HERE.parent / "bundle/oracle/starter.kicad_pcb").read_text()))
    layers = {"In1.Cu", "In3.Cu"}
    zones = [z for z in children(root, "zone") if set(value(z, "layer") if children(z, "layer") else []) & layers]
    holes = [polygon(z) for z in zones if children(z, "keepout")]
    grounds = [polygon(z) for z in zones if not children(z, "keepout")]
    assert len(grounds) == 2
    marker = next(z for z in children(root, "zone") if value(z, "name") == ["VENT_FIELD"])
    assert set(value(marker, "layers")) == set(board_gen.COPPER_LAYERS)
    left, right = Q(str(LEFT)), Q(str(RIGHT))
    assert set(polygon(marker)) == {(x, y) for x in (left, right) for y in (0, 4)}
    clock_ids = {n[1] for n in children(root, "net") if n[2].startswith("REFCLK")}
    clocks = []
    for track in children(root, "segment"):
        if value(track, "net")[0] not in clock_ids or value(track, "layer") != ["In2.Cu"]:
            continue
        a, b = [tuple(map(Q, value(track, k))) for k in ("start", "end")]
        if min(a[0], b[0]) > right or max(a[0], b[0]) < left:
            continue
        assert min(a[0], b[0]) < left < right < max(a[0], b[0]) and a[1] == b[1]
        radius = Q(value(track, "width")[0]) / 2 + Q("0.015")
        clocks.append((a[1] - radius, a[1] + radius))
    assert len(clocks) == 2
    # No polygon has a sloping edge inside the open slab. This asserts invariance everywhere,
    # including along arbitrary curved/non-monotone signal routes.
    for points in holes + grounds:
        for a, b in zip(points, points[1:] + points[:1]):
            if min(a[0], b[0]) < right and max(a[0], b[0]) > left and a[0] != b[0]:
                assert a[1] == b[1]
    knots = sorted({left, right} | {x for points in holes + grounds for x, _ in points if left < x < right})
    sections = []
    for x in knots + [(a + b) / 2 for a, b in pairwise(knots)]:
        bounds = [span(ground, x) for ground in grounds]
        free = [(max(a for a, _ in bounds), min(b for _, b in bounds))]
        for obstruction in [span(p, x) for p in holes] + clocks:
            if obstruction:
                free = subtract(free, *obstruction)
        sections.append(free)
    free = sorted(sections[0])
    assert all(sorted(section) == free for section in sections)
    assert len(free) == 22 and max(b - a for a, b in free) == Q(".038")
    assert min(c - b for (_, b), (c, _) in pairwise(free)) == Q(".122")
    return {
        "x_knots_mm": list(map(float, knots)),
        "common_metal_intervals_mm": [[float(a), float(b)] for a, b in free],
        "max_shared_width_um": 38,
        "min_between_webs_um": 122,
        "min_pair_envelope_um": 45,
    }


def archive():
    task = HERE.parent
    results = {}
    # Lower bound on v2 plane failure: single intact straight segment's CENTERLINE
    # inside an inscribed disk of a v2 extra 16-gon. Independent of copper width or sampler.
    r = 0.05 * math.cos(math.pi / 16) - 0.0001
    for folder in sorted((task / "v1_attempts").iterdir()):
        root = eelib.sexpr((folder / "substrate.kicad_pcb").read_text())
        nets = {n[1] for n in children(root, "net") if n[2] in geometry.TARGET_NETS}
        worst = 0
        for track in children(root, "segment"):
            if value(track, "net")[0] not in nets or value(track, "layer") != ["In2.Cu"]:
                continue
            a, b = [tuple(map(float, value(track, k))) for k in ("start", "end")]
            length = math.dist(a, b)
            if not length:
                continue
            dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            for x, y in geometry.EXTRA_DEGAS_HOLES:
                perp = abs((x - a[0]) * dy - (y - a[1]) * dx)
                if perp >= r:
                    continue
                half = math.sqrt(r * r - perp * perp)
                center = (x - a[0]) * dx + (y - a[1]) * dy
                worst = max(worst, min(length, center + half) - max(0, center - half))
        checks = json.loads((folder / "grade.json").read_text())["attempt"]["checks"]
        retained = [
            c["name"]
            for c in checks
            if not c["passed"]
            and c["name"]
            in (
                "sharpest_corner_deg",
                "ball_pad_plane_cutout_coverage",
                "long_routing_only_on_l3",
                "gnd_additions_are_vias_and_short_jogs",
            )
        ]
        results[folder.name] = {
            "retained_v1_faults": retained,
            "v2_extra_hole_centerline_lower_bound_um": round(worst * 1000, 1),
        }
    return results


def fanout(alternate):
    board = example(alternate)
    starter = board_gen.starter_board()
    distances = [
        math.dist(a[1], b[1])
        for a, b in combinations(board.vias, 2)
        if (a not in starter.vias or b not in starter.vias) and set(a[4:]).intersection(b[4:])
    ]
    # In these examples every new off-L3 segment is a complete jog between a distinct pair of vias.
    jogs = [
        math.dist(a, b)
        for net, layer, _, a, b in board.tracks
        if net in geometry.TARGET_NETS and layer != "In2.Cu"
    ]
    return dict(min_shared_span_via_centers_mm=round(min(distances), 4), max_off_L3_jog_mm=round(max(jogs), 4))


if __name__ == "__main__":
    data = dict(certificate=certificate(), v1=archive(), fanout={str(alt): fanout(alt) for alt in (False, True)})
    (HERE / "corridors.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data, indent=1))
