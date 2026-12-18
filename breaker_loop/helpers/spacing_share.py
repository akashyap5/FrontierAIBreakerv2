"""Spacing share of target routes on an original board: per net, the share of its track length whose edge gap to the
nearest other signal's track on the same layer meets the 2x-dielectric spacing of that layer, and the closest gap.

A rough author-side measure for choosing a tiered spacing limit; the grader's own check is the reference.
Usage: python spacing_share.py BOARD.kicad_pcb LAYER=REQUIRED_MM[,LAYER=REQUIRED_MM...] NET_PREFIX [NET_PREFIX ...]
"""
import sys

import numpy

from corridor_crowding import distance_to_segments, read_segments

SAMPLE_STEP_MM = 0.25
GROUND_MARK = "GND"


def is_signal(net):
    return net and GROUND_MARK not in net.upper()


def pair_partner(net):
    """The other leg's name for +/- and _P/_N pairs."""
    for plus, minus in (("+", "-"), ("_P", "_N")):
        if net.endswith(plus):
            return net[:-len(plus)] + minus
        if net.endswith(minus):
            return net[:-len(minus)] + plus
    return net


def spacing_share(segments, net, required_mm):
    """(length_mm, share of length meeting the layer's requirement, worst gap / requirement)."""
    partner = pair_partner(net)
    total_mm, meeting_mm, worst_ratio = 0.0, 0.0, float("inf")
    for x1, y1, x2, y2, width, layer, _ in (s for s in segments if s[6] == net):
        length = float(numpy.hypot(x2 - x1, y2 - y1))
        total_mm += length
        foreign = numpy.array([s[:5] for s in segments
                               if s[5] == layer and s[6] not in (net, partner) and is_signal(s[6])])
        required = required_mm.get(layer)
        if required is None or not len(foreign):
            meeting_mm += length
            continue
        samples = max(1, int(length / SAMPLE_STEP_MM))
        for k in range(samples):
            point = numpy.array([x1, y1]) + (numpy.array([x2, y2]) - [x1, y1]) * (k + 0.5) / samples
            gap = (distance_to_segments(point, foreign) - foreign[:, 4] / 2 - width / 2).min()
            worst_ratio = min(worst_ratio, gap / required)
            if gap >= required:
                meeting_mm += length / samples
    return total_mm, (meeting_mm / total_mm if total_mm else 1.0), worst_ratio


def main():
    segments = read_segments(sys.argv[1])
    required_mm = {item.split("=")[0]: float(item.split("=")[1]) for item in sys.argv[2].split(",")}
    nets = sorted({s[6] for s in segments if any(s[6].startswith(p) for p in sys.argv[3:])})
    for net in nets:
        total, share, worst = spacing_share(segments, net, required_mm)
        print(f"{net:44s} {total:7.1f} mm  meets 2h on {100 * share:5.1f}%  worst {worst:5.2f}x")


if __name__ == "__main__":
    main()
