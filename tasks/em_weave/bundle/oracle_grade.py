import json, math, os, sys, eelib

HERE = os.path.dirname(os.path.abspath(__file__))
REF = json.load(open(os.path.join(HERE, "oracle", "reference.json")))
KEYS = ["skew_a_ps", "skew_b_ps"]


def main(g):
    f = os.path.join(os.path.abspath(sys.argv[1]), "answer.json")
    if not g.require("file_exists", os.path.isfile(f), "answer.json missing"):
        return
    try:
        a = json.load(open(f))
    except Exception as e:
        g.require("answer_is_json", False, str(e)[:200])
        return
    ok = isinstance(a, dict) and sorted(a) == sorted(KEYS) and all(
        isinstance(a[k], (int, float)) and not isinstance(a[k], bool) and math.isfinite(a[k]) for k in KEYS)
    if not g.require("answer_format", ok, "answer.json must be an object with exactly the keys skew_a_ps and skew_b_ps, both finite numbers"):
        return
    for k in KEYS:
        t = max(REF["rel_tol"] * abs(REF[k]), REF["abs_tol_ps"])
        g.check(k, float(a[k]), lo=round(REF[k] - t, 3), hi=round(REF[k] + t, 3), unit="ps")


eelib.guard(main)
