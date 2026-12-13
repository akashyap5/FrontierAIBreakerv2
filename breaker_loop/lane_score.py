"""Partial credit for multi-lane routing tasks: the share of lanes that pass every check of their own.

A lane passes when all of its own checks pass (and it was graded for skew and impedance, so an unrouted lane
cannot pass by having fewer checks), no DRC finding names one of its nets, and the board-integrity check passes.
A failing DRC check whose findings name no lane fails every lane, so unattributed errors never earn credit.
"""

import json
import re

LANE_PATTERN = re.compile(r"(?:TX|module|m2_)(\d+)(?![0-9])")
INTEGRITY_CHECKS = ("board_integrity", "integrity")
DRC_PREFIX = "drc_"
DRC_REPORT_ONLY = ("drc_board_other_errors",)   # reported, never graded
REQUIRED_KINDS = ("skew", "impedance")          # a lane with no such check was never routed far enough to grade


def lane_score(grade):
    """(score 0-1, {lane: passed}) from a grade's "attempt" record; (None, {}) when it has no lanes."""
    checks = check_list(grade)
    lanes = sorted({int(match) for check in checks for match in LANE_PATTERN.findall(check["name"])})
    if not lanes:
        return None, {}
    if not all(check["passed"] for check in checks if check["name"] in INTEGRITY_CHECKS):
        return 0.0, {lane: False for lane in lanes}
    drc_failed_lanes = lanes_named_by_failing_drc(checks, lanes)
    results = {lane: lane not in drc_failed_lanes and has_passed_own_checks(checks, lane) for lane in lanes}
    return sum(results.values()) / len(lanes), results


def check_list(grade):
    """The checks as a list of {name, passed, ...}, whether the grader wrote a list or a name-keyed dict."""
    checks = grade.get("checks") or []
    if isinstance(checks, dict):
        return [dict(details, name=name) for name, details in checks.items()]
    return checks


def lanes_of(text):
    return {int(match) for match in LANE_PATTERN.findall(text)}


def has_passed_own_checks(checks, lane):
    """True when every check naming this lane passed and the lane was graded for skew and impedance."""
    own = [check for check in checks if lane in lanes_of(check["name"])]
    has_required_kinds = all(any(check["name"].startswith(kind) for check in own) for kind in REQUIRED_KINDS)
    return has_required_kinds and all(check["passed"] for check in own)


def lanes_named_by_failing_drc(checks, lanes):
    """Lanes whose nets appear in a failing DRC check; every lane when a failing check names none."""
    failing = [check for check in checks if check["name"].startswith(DRC_PREFIX)
               and check["name"] not in DRC_REPORT_ONLY and not check["passed"]]
    named_by_any_detail = set().union(*[lanes_of(json.dumps(check.get("detail", ""))) for check in failing])
    failed = set()
    for check in failing:
        named = lanes_of(json.dumps({key: value for key, value in check.items() if key != "name"}))
        detail_check = next((other for other in checks if other["name"] == check["name"] + "_detail"), None)
        if detail_check is not None:
            named |= lanes_of(json.dumps(detail_check.get("detail", "")))
        # A count-only check (no detail of its own) is charged to the lanes the failing DRC details name.
        failed |= named or named_by_any_detail or set(lanes)
    return failed
