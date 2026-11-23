"""Keeps an outside Codex run inside an agreed budget. Reads the Codex session record (one token_count event per
model reply) and stops the agent when a limit is reached.  python3 limiter.py LIMITS_JSON OUT_JSON START_EPOCH"""
import glob, json, os, subprocess, sys, time
lim, out, t0 = json.load(open(sys.argv[1])), sys.argv[2], float(sys.argv[3])
PRICE = {"in": 8.0, "cached": 0.4, "out": 40.0}                      # USD per million tokens, OpenRouter list price
def session():
    fs = [f for f in glob.glob(os.path.expanduser("~/.codex/sessions/*/*/*/*.jsonl")) if os.path.getmtime(f) >= t0 - 5]
    return max(fs, key=os.path.getmtime) if fs else None
def alive():
    return subprocess.run(["pgrep", "-f", "cli/bin/codex exec"], capture_output=True).returncode == 0
state = {}
while True:
    f, turns, tot, worst, plan = session(), 0, None, 0, None
    if f:
        for ln in open(f):
            if '"token_count"' not in ln: continue
            try: p = json.loads(ln)["payload"]
            except Exception: continue
            if not p.get("info"): continue
            turns += 1; tot = p["info"]["total_token_usage"]; worst = max(worst, p["info"]["last_token_usage"]["output_tokens"])
            plan = (p.get("rate_limits") or {}).get("primary", {}).get("used_percent")
    el = time.time() - t0
    cost = 0.0 if not tot else ((tot["input_tokens"] - tot["cached_input_tokens"]) * PRICE["in"] + tot["cached_input_tokens"] * PRICE["cached"] + tot["output_tokens"] * PRICE["out"]) / 1e6
    state = {"turns": turns, "output_tokens": tot["output_tokens"] if tot else 0, "largest_reply_tokens": worst, "api_equivalent_usd": round(cost, 2),
             "elapsed_s": round(el), "plan_5h_percent": plan, "stopped_by": None}
    why = ("max_turns" if turns >= lim["max_turns"] else "max_output_tokens_total" if state["output_tokens"] >= lim["max_output_tokens_total"] else
           "max_budget_usd" if cost >= lim["max_budget_usd"] else "task_timeout_sec" if el >= lim["task_timeout_sec"] else None)
    if why and alive():
        subprocess.run(["pkill", "-f", "cli/bin/codex exec"]); state["stopped_by"] = why
    json.dump(state, open(out, "w"))
    if why or not alive():
        print(json.dumps(state)); sys.exit(0)
    time.sleep(5)
