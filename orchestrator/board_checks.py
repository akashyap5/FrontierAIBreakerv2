"""Reading a grade's checks for the board viewer: which nets a check is about and what places its detail records."""
import json
import re

RECORD = re.compile(r"\{[^{}]*\}")                               # innermost {...} of a detail that was cut short
TEXT_PLACE = re.compile(r"\bat \((-?\d+\.?\d*), (-?\d+\.?\d*)\)")   # "via at (121.87, 86.05)"
REQUIRED_GAPS = re.compile(r'"required_mm":\s*\{([^}]*)\}')                          # gap most of the track must keep
CLOSEST_GAPS = re.compile(r'"(?:min_gap_floor_mm|limit_by_layer)":\s*\{([^}]*)\}')     # gap no point may go under
SMALLEST_GAP = re.compile(r'"min_gap_mm":\s*([\d.]+)')
SHARE_KEPT = re.compile(r'"compliant_share":\s*([\d.]+),\s*"share_limit":\s*([\d.]+)')
LAYER_ENDING = re.compile(r"_((?:F|B|In\d+)\.Cu)$")
SPACING_LIST = "spacing_signal"
LAYER_GAP = "spacing_min_gap"
GAP_RATIO = "spacing_gap_ratio"
LAYER_VALUE = re.compile(r'"([^"]+)":\s*(-?[\d.]+)')


class GradeChecks:
    """One grade's checks, with the nets the solver routed (and every net of the board, for nets it left unrouted)."""

    def __init__(self, checks, nets, board_nets=()):
        self.all = checks
        self.by_name = {check["name"]: check for check in checks}
        self.failed = [check for check in checks if check.get("passed") is False]
        self.nets = sorted(nets)
        self.board_nets = sorted(board_nets)

    def nets_of(self, name):
        """The nets a check is about: the net its name ends with, else both legs of the pair it names."""
        named = self.net_ending(name)
        if named:
            return [named]
        pair_word = "_" + pair_label(name) + "_"
        by_net_name = [net for net in self.nets if pair_word in "_" + short_name(net).lower() + "_"]
        if by_net_name:
            return by_net_name
        siblings = {self.net_ending(other) for other in self.by_name if pair_word in other.lower()}
        return sorted(siblings - {None})

    def net_ending(self, name):
        """The longest net whose short name the check name ends with (a routed one if possible), or None."""
        name = LAYER_ENDING.sub("", name)
        for nets in (self.nets, self.board_nets):
            matches = [net for net in nets if name.endswith("_" + short_name(net))]
            if matches:
                return max(matches, key=len)
        return None

    def smallest_gap_mm(self, net, layer):
        """The smallest gap the grader found for a net on a layer, as closely as the grade says it (None if not at all)."""
        own = [check for check in self.all if check["name"].startswith("spacing") and self.net_ending(check["name"]) == net]
        for check in own:
            if check["name"].startswith(LAYER_GAP) and check["name"].endswith("_" + layer):
                return check.get("value")
        details = [str(check.get("detail")) for check in own if check["name"].startswith(SPACING_LIST)]
        bounds = [float(match.group(1)) for match in map(SMALLEST_GAP.search, details) if match]        # over all layers
        ratios = [check["value"] for check in own if check["name"].startswith(GAP_RATIO) and check.get("value") is not None]
        required = [layer_values(match.group(1)).get(layer) for match in map(REQUIRED_GAPS.search, details) if match]
        bounds += [ratio * required_mm for ratio in ratios for required_mm in required if required_mm]
        return max(bounds, default=None)

    def wanted_gaps_mm(self, net):
        """{layer: the widest gap in mm any failing spacing check of a net wants}."""
        wanted = {}
        for check in self.failed:
            if net in self.nets_of(check["name"]):
                for layer, required_mm in required_gaps_mm(check).items():
                    wanted[layer] = max(required_mm, wanted.get(layer, 0))
        return wanted

    def value(self, name):
        """The value of a check, or None."""
        return (self.by_name.get(name) or {}).get("value")


def short_name(net):
    """'/Expansion connector/CAN0.DIN' -> 'CAN0.DIN'."""
    return net.rsplit("/", 1)[-1]


def pair_name(net):
    """What a person calls the pair of a net: 'PCIE0_RX2_P' -> 'RX2', 'PCIe_{C5x4}.RX0+' -> 'RX0'."""
    return leg_name(net).rstrip("+-") if net[-1] in "+-" else re.sub(r"_[PN]$", "", leg_name(net))


def leg_name(net):
    """What a person calls a net: 'PCIE0_RX2_P' -> 'RX2_P', 'PCIe_{C5x4}.RX0+' -> 'RX0+'."""
    return re.sub(r"PCI[Ee]\d*(?:_\{[^}]*\})?[._]", "", short_name(net), count=1)


def pair_label(name):
    """The pair a check name ends with, in lower case: 'skew_fraction_rx2' -> 'rx2', 'skew_m2_3' -> 'm2_3'."""
    return re.sub(r"^(?:pair_geometry|coupled_fraction|min_edge_gap|electrical_skew_fraction|electrical_skew|skew_fraction|skew)_", "", name).lower()


def detail_records(check):
    """Every {...} record of a check's detail that holds a place ("p") or an interval ("start", "end")."""
    records = []
    for text in RECORD.findall(str(check.get("detail") or "")):
        try:
            record = json.loads(text)
        except ValueError:
            continue
        if "p" in record or "start" in record:
            records.append(record)
    return records


def text_places(check):
    """The places a detail names in words."""
    return [(float(x), float(y)) for x, y in TEXT_PLACE.findall(str(check.get("detail") or ""))]


def required_gaps_mm(check):
    """{layer: the gap in mm this failing spacing check wants}, or {} when it does not say. A rule for most of the
    track is left out when the detail shows it was met, so only the limit that failed is used."""
    layer, detail = LAYER_ENDING.search(check["name"]), str(check.get("detail") or "")
    if layer and check["name"].startswith(LAYER_GAP) and check.get("lo") is not None:
        return {layer.group(1): check["lo"]}
    share = SHARE_KEPT.search(detail)
    is_share_met = bool(share) and float(share.group(1)) >= float(share.group(2))
    closest = CLOSEST_GAPS.search(detail)
    chosen = closest or (None if is_share_met else REQUIRED_GAPS.search(detail))
    return layer_values(chosen.group(1)) if chosen else {}


def layer_values(text):
    """'"In3.Cu": 0.4, "B.Cu": 0.2' -> {layer: mm}."""
    return {layer: float(value) for layer, value in LAYER_VALUE.findall(text)}


def plain_detail(check):
    """The check's detail when it is words, else a short stand-in for the data it holds."""
    detail = str(check.get("detail") or "")
    return "see the failed check" if detail[:1] in ("", "{", "[") else detail


def detail_json(check):
    """The detail as an object, or {} when it is text or was cut short."""
    try:
        parsed = json.loads(check.get("detail") or "")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def limit_text(check):
    """The check's bound in words, or ''."""
    unit = " " + check["unit"] if check.get("unit") else ""
    low, high = check.get("lo"), check.get("hi")
    if high is not None:
        return f"at most {high:g}{unit}"
    return f"at least {low:g}{unit}" if low is not None else ""
