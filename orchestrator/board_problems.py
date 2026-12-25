"""Turns a grade's failing checks into the problems a person sees on the board.

Several checks usually fail for one reason in one place (both legs of a pair, a ratio and its list), so checks are
grouped by cause and place. Each problem says which layer to look at, what to box and what to draw there.
"""
import functools
import math
import re

from orchestrator import board_measure as measure
from orchestrator.board_checks import (detail_json, detail_records, leg_name, limit_text, pair_label, pair_name, plain_detail,
                                       short_name, text_places)
from orchestrator.board_copper import is_inside, layer_rank

BOX_MARGIN_MM = 0.15
PLACE_BOX_HALF_MM = 0.5             # box drawn around a place the grader gives as one point
GAP_TOLERANCE_MM = 0.001            # re-measured gaps this far under the grader's smallest are ones it skipped
REFERENCE_SEARCH_MM = 1.0           # how far around the grader's distance the missing ground is looked for
PLANE_VIEW_MARGIN_MM = 8.0          # ground copper drawn around a reference-plane problem
GOLD_REACH_MM = 5.0                 # the original "passes near" a problem within this distance
PARALLEL_BELOW_DEG = 15             # tracks meeting under this angle run along each other
EDGE_SHARES = (-1, -0.5, 0, 0.5, 1)   # places across a track's width, in half widths
KIND_ORDER = ("connection", "overlap", "spacing", "reference", "place", "track", "none")
TRACK_FAMILIES = ("electrical_skew", "skew", "impedance", "coupled_fraction", "reference_plane", "spacing", "broadside", "length")
FIRST_ENDPOINT = re.compile(r'"endpoints":.*?\(\(\s*"(\w+)"', re.S)   # the component a grader measures routes from
PAIR_WORD_BEFORE_NET = r"(?:_(?:clk|[rt]x\d*|module\d*|m2(?:_\d+)?(?:_C)?))?_"   # "..._rx2_PCIE0_RX2_P": the "_rx2_"
PAD_CENTRE_NOTE = " The neighbour is a pad: this grader measures to its centre, so the real gap is smaller."
MISSING_PAD = re.compile(r"pad (\w+)\.(\w+) unconnected")


class ProblemFinder:
    """Finds the problems of one graded board; `original` is the task's own routing (or None)."""

    def __init__(self, checks, board, original, grader_text=""):
        self.checks, self.board, self.original = checks, board, original
        first_endpoint = FIRST_ENDPOINT.search(grader_text)
        self.neighbour_rule = measure.NeighbourRule(grader_text)
        self.route_start = first_endpoint.group(1) if first_endpoint else None
        self.smallest_gap_mm = functools.lru_cache(maxsize=None)(self.smallest_gap_mm)
        self.explained = set()          # names of failing checks some problem already covers

    def find(self):
        """Every problem, the ones with a place first; each failing check is in at least one."""
        problems = []
        for finder in (self.connections, self.overlaps, self.spacings, self.references, self.recorded_places, self.whole_tracks, self.unplaced):
            found = finder()
            self.explained |= {name for problem in found for name in problem["checks"]}
            problems += found
        problems.sort(key=lambda problem: (KIND_ORDER.index(problem["kind"]), problem.pop("severity", 0)))
        for problem in problems:
            self.add_original(problem)
            problem["id"] = "-".join([problem["kind"], problem["checks"][0], *(f"{value:.0f}" for value in problem["box"] or [])])
        return problems

    def open_checks(self):
        """Failing checks no problem covers yet."""
        return [check for check in self.checks.failed if check["name"] not in self.explained]

    # ---- broken or branching connections -------------------------------------------------------------------
    def connections(self):
        """One problem per net that is not a clean single path, with the checks that fail because of it."""
        by_pair = {}
        for check in self.checks.failed:
            if check["name"].startswith("connectivity"):
                nets = self.checks.nets_of(check["name"])
                by_pair.setdefault(pair_name(nets[0]) if nets else pair_label(check["name"]), []).append((check, nets))
        problems = [self.connection(label, members) for label, members in by_pair.items()]
        for check in self.checks.failed:
            for problem in self.blocked_by(check["name"], problems):
                problem["checks"].append(check["name"])
        return problems

    def connection(self, label, members):
        """The problem for one pair's failing connectivity checks."""
        places = [place for check, _ in members for place in text_places(check) or self.missing_pads(check)]
        nets = sorted({net for _, names in members for net in names})
        branches = any("branch" in str(check.get("detail")) for check, _ in members)
        name = leg_name(nets[0]) if len(nets) == 1 else label
        title = f"{name} branches or loops" if branches else f"{name} is not connected end to end"
        routed_layer = self.layer_near(nets, places)
        layer = routed_layer or (longest_layer(self.original, set(nets), None) if self.original else None)
        return {"kind": "connection", "title": title, "sub": routed_layer or "no track was drawn",
                "label": title, "layer": layer, "nets": nets, "box": box_around(places, PLACE_BOX_HALF_MM),
                "text": "; ".join(f"{leg_name(names[0]) if names else label}: {check.get('detail')}" for check, names in members)
                        + ". The grader needs one unbranched path from pad to pad.",
                "checks": [check["name"] for check, _ in members]}

    def missing_pads(self, check):
        """Centres of the pads a detail calls unconnected."""
        pads = [self.board.pads(reference).get(pad) for reference, pad in MISSING_PAD.findall(str(check.get("detail")))]
        return [pad for pad in pads if pad]

    @staticmethod
    def blocked_by(name, problems):
        """The connection problems that make this check fail too (a pair's geometry, the count of open nets)."""
        if name.startswith("pair_geometry_"):
            label = pair_label(name)
            return [problem for problem in problems if any(f"_{label}_" in check.lower() + "_" for check in problem["checks"])]
        return problems if name.startswith("drc_unconnected") else []

    # ---- signals over or under each other ------------------------------------------------------------------
    def overlaps(self):
        """One problem per bunch of signals crossing a pair on the neighbouring layer."""
        found = {}
        for check in self.checks.failed:
            layer_pairs = {(record["layer"], record["adjacent"]) for record in detail_records(check)
                           if isinstance(record.get("adjacent"), str)}      # a missing-ground record lists several layers here
            for net in self.checks.nets_of(check["name"]) if layer_pairs else []:
                for layer, adjacent in layer_pairs:
                    for overlap in self.overlaps_of(net, layer, adjacent):
                        found.setdefault((pair_name(net), layer, adjacent), []).append(overlap | {"net": net, "check": check["name"]})
        return [self.overlap(*key, bunch) for key, members in found.items() for bunch in bunches(members, lambda one: [one["centre"]])]

    def overlaps_of(self, net, layer, adjacent):
        """This net's overlaps, measured once per layer pair."""
        return measure.overlaps(self.board, net, layer, adjacent, (net, measure.pair_partner(net)))

    def overlap(self, name, layer, adjacent, members):
        """The problem for one bunch of crossings."""
        others = sorted({member["other"] for member in members})
        angles = [member["angle_deg"] for member in members]
        meeting = "run along" if max(angles) < PARALLEL_BELOW_DEG else "cross"
        side = "under" if layer_rank(adjacent) > layer_rank(layer) else "over"
        angle = f"{min(angles):.0f}°" + (f" to {max(angles):.0f}°" if max(angles) - min(angles) >= 2 else "")
        signals = signal_group(others)
        verb = meeting if len(others) > 1 else ("runs along" if meeting == "run along" else "crosses")
        box = box_around([corner for member in members for corner in member["outline"]], BOX_MARGIN_MM)
        centre = measure.middle_of([member["centre"] for member in members])
        return {"kind": "overlap", "title": f"{signals} {verb} {side} {name}", "sub": f"{adjacent} right {side} {layer}, at {angle}",
                "label": f"{signals} on {adjacent}", "layer": layer, "nets": sorted({member["net"] for member in members}), "box": box,
                "outlines": unique([rounded(member["outline"]) for member in members]), "other_layer": adjacent, "other_tracks": self.drawn_tracks(adjacent, others),
                "side_view": self.side_view(layer, adjacent, name, signals, centre),
                "text": f"{', '.join(short_name(net) for net in others)} on {adjacent} {verb} at {angle} right {side} {name} on {layer}. "
                        "The two layers are neighbours, so no ground plane separates them.",
                "checks": unique([member["check"] for member in members])}

    def side_view(self, layer, adjacent, name, signals, centre):
        """The layers around an overlap from the top down: [{layer, what, role}]."""
        top, bottom = sorted((layer, adjacent), key=layer_rank)
        stack, first, last = self.board.layers, self.board.layers.index(top), self.board.layers.index(bottom)
        rows = []
        for i in range(max(0, first - 1), min(len(stack), last + 2)):
            if stack[i] in (layer, adjacent):
                rows.append({"layer": stack[i], "what": name if stack[i] == layer else signals, "role": "net" if stack[i] == layer else "other"})
            else:
                has_ground = self.has_ground(stack[i], centre)
                rows.append({"layer": stack[i], "what": "ground plane" if has_ground else "no ground here", "role": "plane" if has_ground else "gap"})
        return rows

    def has_ground(self, layer, place):
        """Whether filled ground copper covers a place on a layer."""
        nearby = tuple(box_around([place], BOX_MARGIN_MM))
        return any(is_inside(outline, place) for outline in self.board.ground_fill(layer, nearby))

    # ---- too close on the same layer -----------------------------------------------------------------------
    def spacings(self):
        """One problem per place where two signals are closer than allowed."""
        found = {}
        for net in sorted({net for check in self.checks.failed for net in self.checks.nets_of(check["name"])}):
            for layer, required_mm in self.checks.wanted_gaps_mm(net).items():
                for sample in measure.close_samples(self.board, net, layer, required_mm, self.neighbour_rule):
                    if self.grader_saw(sample, net, layer):
                        pair = tuple(sorted((net, sample["other"])))
                        found.setdefault((pair, layer), []).append(sample | {"net": net, "required_mm": required_mm})
        return [self.spacing(*key, bunch) for key, members in found.items()
                for bunch in bunches(members, lambda one: [one["place"], one["nearest"]])]

    def grader_saw(self, sample, net, layer):
        """Whether the grader counted this sample: its own smallest gap for either net is not larger (graders skip
        connector breakouts and stretches shielded by stitched ground)."""
        smallest_gaps = [self.smallest_gap_mm(name, layer) for name in (net, sample["other"])]
        return all(smallest is None or sample["gap_mm"] >= smallest - GAP_TOLERANCE_MM for smallest in smallest_gaps)

    def smallest_gap_mm(self, net, layer):
        """GradeChecks.smallest_gap_mm, looked up once."""
        return self.checks.smallest_gap_mm(net, layer)

    def spacing(self, pair, layer, members):
        """The problem for one place."""
        worst = min(members, key=lambda member: member["gap_mm"])
        required_mm = worst["required_mm"]
        first, second = sorted(pair, key=lambda net: net not in self.checks.nets)
        nets_at_fault = {member["net"] for member in members}
        length_mm = max(sum(member["length_mm"] for member in members if member["net"] == net) for net in nets_at_fault)
        gap = f"{worst['gap_mm']:.3f} mm"
        return {"kind": "spacing", "severity": worst["gap_mm"] / required_mm, "title": f"{leg_name(first)} too close to {leg_name(second)}",
                "sub": f"{layer}, gap {gap}, needs {required_mm:.3f}", "label": f"{gap} gap, needs {required_mm:.3f}", "layer": layer, "nets": list(pair),
                "box": box_around([place for member in members for place in (member["place"], member["nearest"])], BOX_MARGIN_MM),
                "stretches": [rounded(stretch) for net in sorted(nets_at_fault) for stretch in unbroken([m["place"] for m in members if m["net"] == net])],
                "gap_line": rounded(edge_to_edge(worst)), "other_tracks": self.drawn_tracks(layer, [net for net in pair if net not in self.checks.nets]),
                "text": f"{leg_name(first)} to {leg_name(second)} on {layer}: the gap narrows to {gap}, and the rule needs {required_mm:.3f} mm. "
                        f"About {length_mm:.1f} mm of track is too close." + (PAD_CENTRE_NOTE if worst["is_pad"] else ""),
                "checks": [check["name"] for check in self.checks.failed if check["name"].startswith("spacing")
                           and set(self.checks.nets_of(check["name"])) & nets_at_fault]}

    # ---- no ground under the track -------------------------------------------------------------------------
    def references(self):
        """One problem per net with a stretch that has no ground under it, where the route can be followed."""
        problems = []
        for check in self.checks.failed:
            net = self.checks.net_ending(check["name"])
            detail = self.checks.by_name.get(check["name"].replace("reference_plane_", "reference_plane_detail_", 1))
            if check["name"].startswith("reference_plane_") and net and detail and self.route_start:
                problems += self.reference(check, net, detail_records(detail))
        return problems

    def reference(self, check, net, intervals):
        """The problem for one net's longest stretch without ground, as a list (empty when it cannot be placed)."""
        route = measure.route_from(self.board, net, list(self.board.pads(self.route_start).values()))
        if not route or not intervals:
            return []
        worst = max(intervals, key=lambda interval: interval["end"] - interval["start"])
        layer, planes = worst["layer"], worst["references"]
        nearby = measure.route_stretch(route, worst["start"] - REFERENCE_SEARCH_MM, worst["end"] + REFERENCE_SEARCH_MM)
        view = tuple(box_around(nearby, PLANE_VIEW_MARGIN_MM))
        ground = [outline for plane in planes for outline in self.board.ground_fill(plane, view)]
        bare = self.bare_places(net, layer, nearby, ground)
        places = bare or measure.route_stretch(route, worst["start"], worst["end"])
        value, limit = check.get("value"), check.get("hi")
        return [{"kind": "reference", "title": f"{leg_name(net)} loses its ground plane", "sub": f"{layer} over {'/'.join(planes)}, {value:.4g} mm bare, limit {limit:g}",
                 "label": f"{value:.4g} mm without ground, limit {limit:g}", "layer": layer, "nets": [net], "box": box_around(places, BOX_MARGIN_MM),
                 "ground": [rounded(outline) for outline in ground], "bare": rounded(bare), "other_layer": "/".join(planes),
                 "text": f"{leg_name(net)} on {layer} runs {value:.4g} mm without ground copper on {' or '.join(planes)}; the limit is {limit:g} mm. "
                         "The ground copper is drawn in blue: the box is where it stops under the track.",
                 "checks": [check["name"]]}]

    def bare_places(self, net, layer, nearby, ground):
        """Places across the track's width, near a stretch of route, that no ground copper covers."""
        tracks = self.board.tracks_on(layer, {net})
        half_mm = min((track["width_mm"] for track in tracks), default=0) / 2
        bare = []
        for start, end in zip(nearby, nearby[1:]):
            length_mm = math.dist(start, end)
            for i in range(int(length_mm / measure.SAMPLE_STEP_MM) + 1 if length_mm else 0):
                share = min(1, i * measure.SAMPLE_STEP_MM / length_mm)
                across = (-(end[1] - start[1]) / length_mm * half_mm, (end[0] - start[0]) / length_mm * half_mm)
                centre = [start[k] + (end[k] - start[k]) * share for k in (0, 1)]
                edges = [(centre[0] + across[0] * edge, centre[1] + across[1] * edge) for edge in EDGE_SHARES]
                bare += [place for place in edges if not any(is_inside(outline, place) for outline in ground)]
        return bare

    # ---- places the grader recorded itself -----------------------------------------------------------------
    def recorded_places(self):
        """One problem per check that records places nothing above explains."""
        problems = []
        for check in self.open_checks():
            records = [record for record in detail_records(check) if "p" in record]
            places = [record["p"] for record in records] or text_places(check)
            if places:
                nets = self.checks.nets_of(check["name"])
                layer = next((record["layer"] for record in records if record.get("layer")), None) or self.layer_near(nets, places)
                problems.append({"kind": "place", "title": plain_name(check["name"], nets), "sub": value_text(check) or plain_detail(check),
                                 "label": value_text(check), "layer": layer, "nets": nets, "box": box_around(places, PLACE_BOX_HALF_MM),
                                 "text": "The box is drawn around the points the grader saved, which can be only the first part of the problem.",
                                 "checks": [check["name"]]})
        return problems

    # ---- whole tracks --------------------------------------------------------------------------------------
    def whole_tracks(self):
        """One problem per pair and kind of fail that belongs to a whole track (length match, impedance, coupling)."""
        grouped = {}
        for check in self.open_checks():
            nets = [net for net in self.checks.nets_of(check["name"]) if self.main_layer(net)]
            if nets:
                family = next((family for family in TRACK_FAMILIES if family in check["name"]), check["name"])
                grouped.setdefault((pair_name(nets[0]), family), []).append((check, nets))
        return [self.whole_track(name, family, members) for (name, family), members in grouped.items()]

    def whole_track(self, name, family, members):
        """The problem for one pair and one kind of fail."""
        nets, checks = sorted({net for _, names in members for net in names}), [check for check, _ in members]
        layer = self.main_layer(nets[0])
        points = [place for track in self.board.tracks_on(layer, set(nets)) for place in track["points"]]
        title, sub, text = self.track_words(name, family, nets, checks)
        return {"kind": "track", "title": title, "sub": sub, "label": sub, "layer": layer, "nets": nets, "box": box_around(points, 0),
                "anchor": rounded([points[len(points) // 2]])[0], "text": text + " This is about the whole track, not one spot.",
                "checks": [check["name"] for check in checks]}

    def track_words(self, name, family, nets, checks):
        """(title, short line, explanation) of a whole-track problem."""
        measured = next((check for check in checks if check.get("value") is not None), checks[0])
        summary = f"{number_text(measured.get('value'))}, needs {limit_text(measured)}" if measured.get("value") is not None else plain_detail(measured)
        tiers = next((detail_json(check) for check in checks if "shares" in detail_json(check)), None)
        if family == "impedance" and tiers:
            low, high, target = tiers["min_z_diff"], tiers["max_z_diff"], tiers.get("target_ohm", 85)
            missed = [f"{100 * tiers['shares'][str(round(100 * band))]:.1f}% of the length is within {100 * band:g}% of {target:g} Ω, needs {100 * share:g}%"
                      for band, share in tiers["limits"] if tiers["shares"][str(round(100 * band))] < share]
            return f"{name} impedance is off", missed[0] if missed else summary, f"{'; '.join(missed)}. It ranges from {low:.1f} to {high:.1f} Ω."
        if family in ("skew", "electrical_skew"):
            kind = "delays" if family == "electrical_skew" else "lengths"
            return f"{name} leg {kind} don't match", summary, f"{self.leg_lengths_text(nets, family)}The mismatch is {summary}."
        if family == "coupled_fraction":
            return f"{name} legs drift apart", summary, f"The two legs run side by side for {number_text(measured.get('value'))} of the route; the rule is {limit_text(measured)}."
        if family == "reference_plane":
            return f"{name if len(nets) > 1 else leg_name(nets[0])} loses its ground plane", summary, f"The longest stretch without ground is {summary}. The route has branches, so the place could not be worked out."
        return plain_name(checks[0]["name"], nets), summary, f"{plain_name(checks[0]['name'], nets)}: {summary}."

    def leg_lengths_text(self, nets, family):
        """'RX2_P is 51.80 mm and RX2_N is 51.58 mm. ' from the grade's length checks, or ''."""
        prefix, unit = ("electrical_length_", "ps") if family == "electrical_skew" else ("length_", "mm")
        lengths = [(leg_name(net), next((self.checks.value(name) for name in self.checks.by_name
                    if name.startswith(prefix) and self.checks.net_ending(name) == net and self.checks.value(name) is not None), None)) for net in nets]
        return " and ".join(f"{leg} is {length:.3f} {unit}" for leg, length in lengths) + ". " if lengths and all(length for _, length in lengths) else ""

    # ---- everything else -----------------------------------------------------------------------------------
    def unplaced(self):
        """The failing checks that have no place or net on the board."""
        return [{"kind": "none", "title": plain_name(check["name"], []), "sub": value_text(check) or "not tied to a place", "label": "", "layer": None, "nets": [], "box": None,
                 "text": " ".join(filter(None, [value_text(check), str(check.get("detail") or "")])), "checks": [check["name"]]} for check in self.open_checks()]

    # ---- shared helpers ------------------------------------------------------------------------------------
    def main_layer(self, net):
        """The layer that carries most of a net's length, or None when it has no track."""
        return longest_layer(self.board, {net}, None)

    def layer_near(self, nets, places):
        """The layer these nets use around some places."""
        near = box_around(places, GOLD_REACH_MM) if places else None
        return longest_layer(self.board, set(nets), near) or longest_layer(self.board, set(nets), None)

    def drawn_tracks(self, layer, nets):
        """Tracks of other nets the viewer draws for a problem."""
        return [{"net": track["net"], "width_mm": track["width_mm"], "points": rounded(track["points"])} for track in self.board.tracks_on(layer, set(nets))]

    def add_original(self, problem):
        """Which layer the original board uses for the problem's nets, and whether it passes near the place."""
        problem["original_layer"], problem["is_original_near"] = problem["layer"], False
        nets = {net for net in problem["nets"] if net in self.checks.nets or problem["kind"] == "connection"}
        nets |= {measure.pair_partner(net) for net in nets} - {None}
        if self.original is None or not nets or not problem["box"]:
            return
        near = longest_layer(self.original, nets, box_around([problem["box"][:2], problem["box"][2:]], GOLD_REACH_MM))
        problem["original_layer"] = near or longest_layer(self.original, nets, None) or problem["layer"]
        problem["is_original_near"] = near is not None


# ---- words -------------------------------------------------------------------------------------------------
def signal_group(nets):
    """'4 CAN signals', or the net's name when there is one."""
    if len(nets) == 1:
        return leg_name(nets[0])
    words = {(re.match(r"[A-Za-z]+", leg_name(net)) or [""])[0] for net in nets}
    return f"{len(nets)} {words.pop()} signals" if len(words) == 1 else f"{len(nets)} signals"


def plain_name(name, nets):
    """'coupled_fraction_rx2' -> 'RX2: coupled fraction'."""
    label = leg_name(nets[0]) if len(nets) == 1 else pair_name(nets[0]) if nets else ""
    ending = next((short_name(net) for net in nets if name.endswith("_" + short_name(net))), None)
    words = re.sub(PAIR_WORD_BEFORE_NET + re.escape(ending) + "$", "", name) if ending else name
    return (f"{label}: " if label else "") + words.replace("_", " ")


def number_text(value):
    """A value with four significant digits."""
    return f"{value:.4g}" if isinstance(value, (int, float)) else str(value)


def value_text(check):
    """'0.744, needs at least 0.85 fraction', or ''."""
    return f"{number_text(check['value'])}, needs {limit_text(check)}" if check.get("value") is not None else ""


# ---- places ------------------------------------------------------------------------------------------------
def box_around(places, margin_mm):
    """[x0, y0, x1, y1] around some places, or None when there are none."""
    if not places:
        return None
    return [round(value, 3) for value in (min(p[0] for p in places) - margin_mm, min(p[1] for p in places) - margin_mm,
                                          max(p[0] for p in places) + margin_mm, max(p[1] for p in places) + margin_mm)]


def bunches(members, places_of):
    """Members grouped so that each group is one place: within SAME_PLACE_MM of another member."""
    groups = []
    for member in members:
        places = places_of(member)
        near = [group for group in groups if any(math.dist(a, b) < measure.SAME_PLACE_MM for a in places for b in group["places"])]
        merged = {"members": [member], "places": list(places)}
        for group in near:
            groups.remove(group)
            merged = {"members": group["members"] + merged["members"], "places": group["places"] + merged["places"]}
        groups.append(merged)
    return [group["members"] for group in groups]


def unbroken(places):
    """A net's samples split where they jump, so each part draws as one line."""
    stretches = []
    for place in places:
        if stretches and math.dist(stretches[-1][-1], place) < measure.STRETCH_JOIN_MM:
            stretches[-1].append(place)
        else:
            stretches.append([place])
    return stretches


def edge_to_edge(sample):
    """The line across a sample's gap, from copper edge to copper edge."""
    place, nearest, (own_half, other_half) = sample["place"], sample["nearest"], sample["half_widths_mm"]
    distance = math.dist(place, nearest) or 1
    unit = [(nearest[k] - place[k]) / distance for k in (0, 1)]
    return [[place[k] + unit[k] * own_half for k in (0, 1)], [nearest[k] - unit[k] * other_half for k in (0, 1)]]


def longest_layer(board, nets, box):
    """The layer with the most length of these nets (within box when given), or None."""
    length_by_layer = {}
    for track in board.tracks:
        if track["net"] in nets:
            for start, end in zip(track["points"], track["points"][1:]):
                middle = measure.middle_of([start, end])
                if box is None or (box[0] <= middle[0] <= box[2] and box[1] <= middle[1] <= box[3]):
                    length_by_layer[track["layer"]] = length_by_layer.get(track["layer"], 0) + math.dist(start, end)
    return max(length_by_layer, key=length_by_layer.get) if length_by_layer else None


def rounded(places):
    """Places as lists with micrometre precision."""
    return [[round(x, 3), round(y, 3)] for x, y in places]


def unique(items):
    """The items without repeats, in order."""
    return [item for i, item in enumerate(items) if item not in items[:i]]
