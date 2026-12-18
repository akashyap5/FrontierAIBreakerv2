"""Corridor crowding of target routes on an original board: the share of each target net's track length that has
another signal's track (not GND, not its pair partner) within a given edge-to-edge distance on the same layer.

Usage: python corridor_crowding.py BOARD.kicad_pcb NET_PREFIX [NET_PREFIX ...]
"""
import re
import sys

import numpy

SEGMENT_PATTERN = re.compile(
    r'\(segment\s+\(start ([-\d.]+) ([-\d.]+)\)\s+\(end ([-\d.]+) ([-\d.]+)\)\s+\(width ([\d.]+)\)\s+'
    r'\(layer "([^"]+)"\)\s+\(net (\d+|"[^"]*")\)', re.S)
NET_NAME_PATTERN = re.compile(r'^\s*\(net (\d+) "([^"]*)"\)', re.M)
SAMPLE_STEP_MM = 0.25
NEAR_DISTANCES_MM = (0.35, 0.5, 1.0)     # ~2x, ~3x and ~6x the 0.176 mm required spacing


def read_segments(board_path):
    """All straight track pieces as (x1, y1, x2, y2, width, layer, net)."""
    text = open(board_path).read()
    names = dict(NET_NAME_PATTERN.findall(text))
    return [(float(a), float(b), float(c), float(d), float(w), layer, names.get(net, net.strip('"')))
            for a, b, c, d, w, layer, net in SEGMENT_PATTERN.findall(text)]


def distance_to_segments(point, segments):
    """Centre-line distance from a point to each segment (arrays)."""
    start, end = segments[:, 0:2], segments[:, 2:4]
    direction = end - start
    length_sq = numpy.maximum((direction ** 2).sum(1), 1e-12)
    t = numpy.clip(((point - start) * direction).sum(1) / length_sq, 0, 1)
    return numpy.hypot(*(start + direction * t[:, None] - point).T)


def crowding(segments, net):
    """Share of the net's length with foreign signal copper within each NEAR distance (edge to edge)."""
    partner = net[:-1] + ("-" if net.endswith("+") else "+")
    own = [s for s in segments if s[6] == net]
    near_length = {d: 0.0 for d in NEAR_DISTANCES_MM}
    total = 0.0
    for x1, y1, x2, y2, width, layer, _ in own:
        foreign = numpy.array([s[:5] for s in segments if s[5] == layer and s[6] not in (net, partner, "GND", "")
                               and "GND" not in s[6].upper()])
        length = float(numpy.hypot(x2 - x1, y2 - y1))
        samples = max(1, int(length / SAMPLE_STEP_MM))
        total += length
        if not len(foreign):
            continue
        for k in range(samples):
            point = numpy.array([x1, y1]) + (numpy.array([x2, y2]) - [x1, y1]) * (k + 0.5) / samples
            edge_gap = (distance_to_segments(point, foreign) - foreign[:, 4] / 2 - width / 2).min()
            for d in NEAR_DISTANCES_MM:
                if edge_gap <= d:
                    near_length[d] += length / samples
    return total, {d: near_length[d] / total if total else 0 for d in NEAR_DISTANCES_MM}


def main():
    segments = read_segments(sys.argv[1])
    nets = sorted({s[6] for s in segments if any(s[6].startswith(p) for p in sys.argv[2:])})
    for net in nets:
        total, shares = crowding(segments, net)
        print(f"{net:48s} {total:7.1f} mm  " + "  ".join(f"<={d}mm {100 * v:5.1f}%" for d, v in shares.items()))


if __name__ == "__main__":
    main()
