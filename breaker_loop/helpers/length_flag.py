"""Length review flag: is a routed group of nets much longer than the original's?

Reads the per-net pad-to-pad lengths a grader already reports (checks named length_<group>_<net>) for a submission
and for the original routing (control_grades.json), compares each group's longest net, and flags any group more than
LENGTH_FLAG_RATIO over the original. Shorter is always fine. A flag goes to the expert; it is not a fail by itself.

usage: length_flag.py CONTROL_GRADES_JSON GRADE_JSON [GRADE_JSON ...]
"""
import json
import re
import sys

LENGTH_FLAG_RATIO = 1.05             # user 12-18: more than 5% over the original goes to the expert
LENGTH_CHECK = re.compile(r"^length_([^_]+)_(.+)$")   # length_<group>_<net>, as the Ergo graders name them


def main(arguments):
    """Print one line per group per submission, with the flag decision."""
    original = group_lengths(load_checks(arguments[0], "original"))
    for grade_path in arguments[1:]:
        submitted = group_lengths(load_checks(grade_path, "attempt"))
        print(f"== {grade_path}")
        for group in sorted(original):
            print(describe_group(group, original[group], submitted.get(group)))


def load_checks(path, record_key):
    """Checks of one grade record as a list of dicts with a name."""
    record = json.load(open(path))[record_key]
    checks = record["checks"]
    return checks if isinstance(checks, list) else [dict(check, name=name) for name, check in checks.items()]


def group_lengths(checks):
    """Longest pad-to-pad length per group, in mm."""
    longest_mm = {}
    for check in checks:
        match = LENGTH_CHECK.match(check["name"])
        if match and check.get("value") is not None:
            group = match.group(1)
            longest_mm[group] = max(longest_mm.get(group, 0.0), float(check["value"]))
    return longest_mm


def describe_group(group, original_mm, submitted_mm):
    """One report line: lengths, ratio, and FLAG when over the limit."""
    if submitted_mm is None:
        return f"{group}: original {original_mm:.1f} mm, submission has no length (unrouted?)"
    ratio = submitted_mm / original_mm
    verdict = "FLAG for expert" if ratio > LENGTH_FLAG_RATIO else "ok"
    return f"{group}: original {original_mm:.1f} mm, submitted {submitted_mm:.1f} mm, {ratio - 1:+.1%}  {verdict}"


if __name__ == "__main__":
    main(sys.argv[1:])
