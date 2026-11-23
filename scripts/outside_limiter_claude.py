"""Keeps a headless Claude Code run inside an agreed budget and records what it used.
  python3 limiter_claude.py LIMITS_JSON STATE_JSON EVENTS_JSONL PIDFILE START_EPOCH
Turns = distinct model replies seen in the event stream. Tokens come from the session transcript that Claude Code
writes under ~/.claude/projects (final usage per reply); cost is computed at list price."""
import glob, json, os, signal, subprocess, sys, time
lim, out, ev, pidfile, t0 = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3], sys.argv[4], float(sys.argv[5])
import re
KEY = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(sys.argv[6]))
PRICE = lim.get("price") or {"in": 4.0, "cache_write": 5.0, "cache_read": 0.2, "out": 20.0}   # USD per million tokens (default: Opus 5.5 list)
def alive():
    try: os.kill(int(open(pidfile).read()), 0); return True
    except Exception: return False
def transcript():
    fs = [f for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")) if os.path.getmtime(f) >= t0 - 2 and os.path.basename(os.path.dirname(f)) in (KEY, KEY.replace("-private-tmp", "-tmp"))]
    return max(fs, key=os.path.getmtime) if fs else None
while True:
    ids, largest = set(), 0
    try:
        for ln in open(ev):
            try: d = json.loads(ln)
            except Exception: continue
            if d.get("type") == "assistant" and d.get("message", {}).get("id"): ids.add(d["message"]["id"])
    except FileNotFoundError: pass
    use, f = {}, transcript()
    if f:
        for ln in open(f):
            try: d = json.loads(ln)
            except Exception: continue
            m = d.get("message") or {}
            if d.get("type") == "assistant" and m.get("id") and m.get("usage"): use[m["id"]] = m["usage"]
    tot = lambda k: sum((u.get(k) or 0) for u in use.values())
    largest = max([(u.get("output_tokens") or 0) for u in use.values()] or [0])
    cost = (tot("input_tokens") * PRICE["in"] + tot("cache_creation_input_tokens") * PRICE["cache_write"] + tot("cache_read_input_tokens") * PRICE["cache_read"] + tot("output_tokens") * PRICE["out"]) / 1e6
    el = time.time() - t0
    st = {"turns": len(ids), "output_tokens": tot("output_tokens"), "largest_reply_tokens": largest, "api_equivalent_usd": round(cost, 2),
          "elapsed_s": round(el), "transcript_found": bool(f), "stopped_by": None}
    why = ("max_turns" if st["turns"] >= lim["max_turns"] else "max_output_tokens_total" if st["output_tokens"] >= lim["max_output_tokens_total"] else
           "max_budget_usd" if cost >= lim["max_budget_usd"] else "task_timeout_sec" if el >= lim["task_timeout_sec"] else None)
    if why and alive():
        pid = open(pidfile).read().strip()
        subprocess.run(["pkill", "-TERM", "-P", pid]); 
        try: os.kill(int(pid), signal.SIGTERM)
        except Exception: pass
        st["stopped_by"] = why
    json.dump(st, open(out, "w"))
    if why or not alive():
        print(json.dumps(st)); sys.exit(0)
    time.sleep(5)
