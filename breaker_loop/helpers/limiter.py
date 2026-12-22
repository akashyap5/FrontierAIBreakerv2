"""Budget limiter for Codex and Claude Code outside-harness runs.
- Codex mode (legacy, invoked by run_codex_local.sh):
    python3 limiter.py LIMITS_JSON OUT_JSON START_EPOCH
- Claude Code mode (invoked by run_claude_local.sh):
    python3 limiter.py --claude LIMITS_JSON OUT_JSON EVENTS_JSONL PIDFILE START_EPOCH WORK_DIR [--handin]
Enforces max_turns (with +1 safety-net guard so CLI --max-turns completes turn MT cleanly),
max_output_tokens_total, max_budget_usd (at official Claude Fable 5.2 API rates), and task_timeout_sec.
"""
import glob, json, os, re, signal, subprocess, sys, time

FABLE_52_PRICES = {
    "in": 8.0,
    "out": 40.0,
    "cache_write_5m": 10.0,
    "cache_write_1h": 16.0,
    "cache_read": 0.20,
}


def _extract_buckets(u):
    if not isinstance(u, dict):
        return (0, 0, 0, 0, 0)
    i = int(u.get("input_tokens") or 0)
    o = int(u.get("output_tokens") or 0)
    cr = int(u.get("cache_read_input_tokens") or 0)
    cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else None
    if cc is not None and ("ephemeral_5m_input_tokens" in cc or "ephemeral_1h_input_tokens" in cc):
        c5 = int(cc.get("ephemeral_5m_input_tokens") or 0)
        c1 = int(cc.get("ephemeral_1h_input_tokens") or 0)
    else:
        c5 = int(u.get("cache_creation_input_tokens") or 0)
        c1 = 0
    return (i, o, c5, c1, cr)


def _merge_usage(dst, msg_id, u):
    """Field-wise max merge per message ID so sparse stream updates never erase earlier input/cache counts."""
    if not msg_id or not isinstance(u, dict):
        return
    b = _extract_buckets(u)
    prev = dst.get(msg_id)
    if prev is None:
        dst[msg_id] = b
    else:
        dst[msg_id] = tuple(max(x, y) for x, y in zip(prev, b))


def compute_claude_cost(bucket_map, price):
    """Sum (in, out, cw5, cw1h, cr) tuples across distinct message IDs and compute API-equivalent USD."""
    in_tok = out_tok = cw5_tok = cw1h_tok = cr_tok = largest_out = 0
    for i, o, c5, c1, cr in bucket_map.values():
        in_tok += i
        out_tok += o
        cw5_tok += c5
        cw1h_tok += c1
        cr_tok += cr
        if o > largest_out:
            largest_out = o
    p_in = float(price.get("in", FABLE_52_PRICES["in"]))
    p_out = float(price.get("out", FABLE_52_PRICES["out"]))
    p_cw5 = float(price.get("cache_write_5m", price.get("cache_write", FABLE_52_PRICES["cache_write_5m"])))
    p_cw1h = float(price.get("cache_write_1h", FABLE_52_PRICES["cache_write_1h"]))
    p_cr = float(price.get("cache_read", FABLE_52_PRICES["cache_read"]))
    usd = (in_tok * p_in + out_tok * p_out + cw5_tok * p_cw5 + cw1h_tok * p_cw1h + cr_tok * p_cr) / 1e6
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cache_write_5m_tokens": cw5_tok,
        "cache_write_1h_tokens": cw1h_tok,
        "cache_read_tokens": cr_tok,
        "largest_reply_tokens": largest_out,
        "api_equivalent_usd": round(usd, 6),
    }


def _run_claude_limiter(lim_path, out_path, ev_path, pidfile, t0, work_dir, handin=False):
    lim = json.load(open(lim_path))
    price = lim.get("price") or FABLE_52_PRICES
    out_dir = os.path.dirname(os.path.abspath(out_path))
    key = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(work_dir))
    key_variants = {key, key.replace("-private-tmp", "-tmp")}

    def alive():
        try:
            pid = int(open(pidfile).read().strip())
            os.kill(pid, 0)
            return True
        except Exception:
            return False

    def kill_proc_group():
        try:
            pid = int(open(pidfile).read().strip())
        except Exception:
            return
        my_pgid = os.getpgid(os.getpid())
        try:
            pgid = os.getpgid(pid)
        except Exception:
            pgid = None
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if pgid is not None and pgid != my_pgid:
                try:
                    os.killpg(pgid, sig)
                except Exception:
                    pass
            subprocess.run(["pkill", "-TERM" if sig == signal.SIGTERM else "-KILL", "-P", str(pid)], capture_output=True)
            try:
                os.kill(pid, sig)
            except Exception:
                pass
            if sig == signal.SIGTERM:
                time.sleep(3)

    def find_transcript(session_id):
        if session_id:
            for k in key_variants:
                p = os.path.expanduser(f"~/.claude/projects/{k}/{session_id}.jsonl")
                if os.path.isfile(p):
                    return p
        fs = [
            f
            for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl"))
            if os.path.getmtime(f) >= t0 - 5 and os.path.basename(os.path.dirname(f)) in key_variants
        ]
        return max(fs, key=os.path.getmtime) if fs else None

    def scan():
        ev_ids = set()
        ev_buckets = {}
        session_id = None
        reported_cost = None
        result_usage = None
        result_turns = None
        result_subtype = None
        try:
            with open(ev_path) as f:
                for ln in f:
                    try:
                        d = json.loads(ln)
                    except Exception:
                        continue
                    if not session_id and d.get("session_id"):
                        session_id = d["session_id"]
                    if d.get("type") == "assistant":
                        m = d.get("message") or {}
                        mid = m.get("id")
                        if mid:
                            ev_ids.add(mid)
                            if m.get("usage"):
                                _merge_usage(ev_buckets, mid, m["usage"])
                    elif d.get("type") == "result":
                        result_subtype = d.get("subtype")
                        if d.get("total_cost_usd") is not None:
                            reported_cost = float(d["total_cost_usd"])
                        if isinstance(d.get("usage"), dict):
                            result_usage = d["usage"]
                        if d.get("num_turns") is not None:
                            result_turns = int(d["num_turns"])
        except FileNotFoundError:
            pass

        tr = find_transcript(session_id)
        tr_buckets = {}
        if tr:
            try:
                with open(tr) as f:
                    for ln in f:
                        try:
                            d = json.loads(ln)
                        except Exception:
                            continue
                        m = d.get("message") or {}
                        mid = m.get("id")
                        if d.get("type") == "assistant" and mid and m.get("usage"):
                            # In hand-in mode, count ONLY message IDs emitted during this hand-in phase
                            if (not handin) or (mid in ev_ids):
                                _merge_usage(tr_buckets, mid, m["usage"])
            except Exception:
                pass

        # Field-wise max merge across events.jsonl and session transcript
        merged = dict(ev_buckets)
        for mid, b in tr_buckets.items():
            prev = merged.get(mid)
            merged[mid] = b if prev is None else tuple(max(x, y) for x, y in zip(prev, b))

        stats = compute_claude_cost(merged, price)
        per_msg_largest = stats["largest_reply_tokens"]

        # Reconcile against aggregate result_usage (only in main mode; in handin mode keep phase-only sum,
        # and NEVER overwrite per-message largest_reply_tokens with the aggregate sum!)
        if result_usage and not handin:
            res_stats = compute_claude_cost({"_result": _extract_buckets(result_usage)}, price)
            if res_stats["api_equivalent_usd"] >= stats["api_equivalent_usd"]:
                res_stats["largest_reply_tokens"] = per_msg_largest
                stats = res_stats

        turns = len(ev_ids)
        if result_turns is not None and turns == 0:
            turns = result_turns
        return {
            "session_id": session_id,
            "turns": turns,
            "result_subtype": result_subtype,
            "transcript_found": bool(tr),
            "reported_total_cost_usd": round(reported_cost, 6) if reported_cost is not None else None,
            "cost_reconciliation_diff_usd": (
                round(stats["api_equivalent_usd"] - reported_cost, 6) if reported_cost is not None else None
            ),
            **stats,
        }

    max_turns = int(lim.get("max_turns") or 80)
    max_out = int(lim.get("max_output_tokens_total") or 300000)
    max_usd = float(lim.get("max_budget_usd") or 0.0)
    timeout_s = float(lim.get("task_timeout_sec") or 7200)

    while True:
        st = scan()
        el = time.time() - t0
        st["elapsed_s"] = round(el)
        st["stopped_by"] = None

        why = None
        # Safety-net turn kill at max_turns + 1 so CLI's --max-turns finishes turn max_turns' tool call cleanly
        if max_turns > 0 and st["turns"] > max_turns:
            why = "max_turns"
        elif max_out > 0 and st["output_tokens"] >= max_out:
            why = "max_output_tokens_total"
        elif max_usd > 0 and st["api_equivalent_usd"] >= max_usd:
            why = "max_budget_usd"
        elif timeout_s > 0 and el >= timeout_s:
            why = "task_timeout_sec"

        if why and alive():
            st["stopped_by"] = why
            with open(os.path.join(out_dir, "STOP.txt"), "w") as sf:
                sf.write(why + "\n")
            with open(out_path, "w") as f:
                json.dump(st, f, indent=2)
            kill_proc_group()

        with open(out_path, "w") as f:
            json.dump(st, f, indent=2)

        if why or not alive():
            time.sleep(1)
            st_final = scan()
            st_final["elapsed_s"] = round(time.time() - t0)
            st_final["stopped_by"] = st["stopped_by"] or (
                "max_turns" if ("max_turns" in str(st_final.get("result_subtype") or "") or (max_turns > 0 and st_final["turns"] >= max_turns)) else None
            )
            with open(out_path, "w") as f:
                json.dump(st_final, f, indent=2)
            print(json.dumps(st_final), flush=True)
            sys.exit(0)
        time.sleep(4)


if len(sys.argv) > 1 and sys.argv[1] == "--claude":
    handin_flag = "--handin" in sys.argv[2:]
    args = [a for a in sys.argv[2:] if a != "--handin"]
    _run_claude_limiter(args[0], args[1], args[2], args[3], float(args[4]), args[5], handin=handin_flag)

# --- Legacy Codex mode (kept verbatim for run_codex_local.sh compatibility) ---
lim, out, t0 = json.load(open(sys.argv[1])), sys.argv[2], float(sys.argv[3])
PRICE = {"in": 8.0, "cached": 0.4, "out": 40.0}                      # USD per million tokens, OpenRouter list price
O = os.path.dirname(os.path.abspath(sys.argv[1]))                   # <run>/out: limits.json and pid live here
WORK = os.path.realpath(os.path.join(os.path.dirname(O), "work"))    # this run's own working folder
PID = open(os.path.join(O, "pid")).read().strip() if os.path.exists(os.path.join(O, "pid")) else None
def session():
    """This run's own Codex session: the one whose session_meta cwd is this run's work folder (parallel-safe)."""
    for f in sorted(glob.glob(os.path.expanduser("~/.codex/sessions/*/*/*/*.jsonl")), key=os.path.getmtime, reverse=True):
        if os.path.getmtime(f) < t0 - 5: break
        try: meta = json.loads(open(f).readline())["payload"]
        except Exception: continue
        if os.path.realpath(meta.get("cwd", "")) == WORK: return f
    return None
def alive():
    return PID is not None and subprocess.run(["kill", "-0", PID], capture_output=True).returncode == 0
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
            plan = ((p.get("rate_limits") or {}).get("primary") or {}).get("used_percent")   # primary is null when the plan window is unknown
    el = time.time() - t0
    cost = 0.0 if not tot else ((tot["input_tokens"] - tot["cached_input_tokens"]) * PRICE["in"] + tot["cached_input_tokens"] * PRICE["cached"] + tot["output_tokens"] * PRICE["out"]) / 1e6
    state = {"turns": turns, "output_tokens": tot["output_tokens"] if tot else 0, "largest_reply_tokens": worst, "api_equivalent_usd": round(cost, 2),
             "elapsed_s": round(el), "plan_5h_percent": plan, "stopped_by": None}
    why = ("max_turns" if turns >= lim["max_turns"] else "max_output_tokens_total" if state["output_tokens"] >= lim["max_output_tokens_total"] else
           "max_budget_usd" if cost >= lim["max_budget_usd"] else "task_timeout_sec" if el >= lim["task_timeout_sec"] else None)
    if why and alive():
        subprocess.run(["kill", PID]); state["stopped_by"] = why                 # only this run's agent
    json.dump(state, open(out, "w"))
    if why or not alive():
        print(json.dumps(state)); sys.exit(0)
    time.sleep(5)
