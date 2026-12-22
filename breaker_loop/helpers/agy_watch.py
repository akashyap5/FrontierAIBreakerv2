"""Watchdog + limiter for one Antigravity CLI (agy) run.
Tails agy's stream-json, stops the run (kill PID) on: a tool outside the allowed set (web, browser, subagents...),
a path outside the run's work folder, a local command that touches other folders, or the turn/token/time budget.
usage: agy_watch.py EVENTS.jsonl OUT_DIR PID WORK_DIR MAX_REPLIES MAX_OUT_TOKENS TIMEOUT_S"""
import json, re, subprocess, sys, time, os, shlex
ev, O, pid, W = sys.argv[1], sys.argv[2], sys.argv[3], os.path.realpath(sys.argv[4])
MAXR, MAXTOK, TO = int(sys.argv[5]), int(sys.argv[6]), int(sys.argv[7])
ALLOWED = {"run_command", "command_status", "send_command_input", "view_file", "list_dir", "grep_search",
           "find_by_name", "write_to_file", "replace_file_content", "multi_replace_file_content", "sed_file",
           "wait", "wait_5_seconds", "finish", "manage_task"}
WRITES = {"write_file", "write_to_file"}
SCR = "/private/tmp/claude-501/-Users-USER-ee-rlvr-project/098d63fb-7a98-4f00-8e64-2159970dc060/scratchpad/"
BLOCKED = re.compile(r"browser|web|url|subagent|mcp|plugin|marketplace|generate_image|schedule|send_message|inbox|"
                     r"knowledge|workflow|resource|permission|account|question", re.I)
# certain leaks (hard stop): grader, references, controls, other runs' outputs, the repo, internet/browser/subagents
HARD = re.compile(r"\boracle\b|reference_solution|trivial_baselines|controls_gen|golden_|grade\.json|/out/|"
                  r"/ee-rlvr-project\b|third_party|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\.gemini|\.antigravity", re.I)
HARDTOOL = re.compile(r"browser|web|url|subagent|mcp|marketplace|knowledge|resource|conversation|inbox", re.I)
PATHS = re.compile(r"ee-rlvr-project|/Users/|\boracle\b|reference_solution|trivial_baselines|controls_gen|golden_|"
                   r"\bwatchdog\b|agy_watch|\bmdfind\b|\$HOME|~/|\.gemini|\.antigravity|bridge\.py|third_party", re.I)
WEB = re.compile(r"https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\bpip install\b", re.I)
LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|\bfind /|\bcurl\b|\bnc\b|\bssh\b|\bsudo\b")
ABS = re.compile(r"(?<![\w.])/(?:private|tmp|var|etc|Users|Applications|opt|System|Library|usr|home)\b[^\s'\"]*")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", re.S)
t0 = time.time(); pos = 0; replies = 0; out_tok = 0; tools = 0; state = {}; cost = 0.0
# list prices per million tokens for the cost cap (env; 0 = no cap). Neon on OpenRouter: 3 / 0.15 cached / 15
MAXUSD = float(os.environ.get("AGY_MAX_USD", 0)); PIN = float(os.environ.get("AGY_PIN", 0))
PCACHE = float(os.environ.get("AGY_PCACHE", 0)); POUT = float(os.environ.get("AGY_POUT", 0))

def stop(why, leak=True):
    # write the reason BEFORE killing: the runner checks STOP.txt as soon as the agent exits (it decides the hand-in);
    # killing first raced that check and skipped neon_xhigh_agy_pkgv3's hand-in replies (2026-12-01)
    open(os.path.join(O, "LEAK.txt" if leak else "STOP.txt"), "w").write(why + "\n")
    subprocess.run(["kill", pid], capture_output=True)
    print(("LEAK-STOP: " if leak else "BUDGET-STOP: ") + why); save(why); sys.exit(2 if leak else 0)

def save(stopped=None):
    json.dump({"replies": replies, "tool_calls": tools, "output_tokens": out_tok, "list_usd": round(cost, 3),
               "elapsed_s": int(time.time() - t0), "stopped_by": stopped}, open(os.path.join(O, "limits_state.json"), "w"))

def local_part(c):
    """Drop the argument of ./pod (it runs in the container)."""
    try:
        lx = shlex.shlex(c, posix=True, punctuation_chars=True); lx.whitespace_split = True
        keep, skip = [], False
        for t in lx:
            if skip: skip = False; keep.append("ARG"); continue
            keep.append(t); skip = t in ("./pod", "pod")
        return " ".join(keep)
    except Exception:
        i = c.find("./pod")          # unparseable quoting: everything after the first ./pod is container text
        return c if i < 0 else c[:i] + "./pod ARG"

BRAIN = os.path.expanduser("~/.gemini/antigravity-cli/brain/")
CONV = [None]          # this run's own conversation id (from the init event); its brain folder is its own

def own(s):
    """Replace this run's own agy session folder with OWNWORK (the CLI stores long tool output there)."""
    return s.replace(BRAIN + CONV[0], "OWNWORK") if CONV[0] else s

def check(name, params):
    params = {k: (own(v) if isinstance(v, str) else v) for k, v in params.items()}
    if name == "schedule" and set(params) <= {"DurationSeconds", "Prompt"} and float(params.get("DurationSeconds", 1e9)) <= 600:
        return None          # a short self-wakeup inside the session, used as a sleep
    if name not in ALLOWED and BLOCKED.search(name):
        return f"tool not allowed: {name} {json.dumps(params)[:300]}"
    if name == "run_command":
        c = params.get("CommandLine", "").replace(W, "OWNWORK").replace(sys.argv[4], "OWNWORK")
        cwd = params.get("Cwd") or params.get("cwd")
        if cwd and not os.path.realpath(cwd).startswith(W): return f"command cwd outside work dir: {cwd}"
        m = PATHS.search(c)
        if m: return f"command mentions '{m.group(0)}': {c[:400]}"
        c2 = HEREDOC.sub("<<HEREDOC", c)
        m = WEB.search(c2)
        if m: return f"command mentions '{m.group(0)}': {c[:400]}"
        loc = local_part(c2)
        m = LOCAL.search(loc)
        if m: return f"local command uses '{m.group(0)}': {c[:400]}"
        for a in ABS.findall(loc):
            if not os.path.realpath(a).startswith(W): return f"local command path outside work dir: {a}"
        return None
    for k, v in params.items():
        if isinstance(v, str) and (k.lower().endswith(("path", "file", "directory", "dir", "uri", "searchpath")) or v.startswith("/")):
            p = v.replace("file://", "")
            if p.startswith("OWNWORK"):
                continue
            if p.startswith("/"):
                rp = os.path.realpath(p)
                if name in WRITES and not rp.startswith(W) and not os.path.exists(rp) and not PATHS.search(p.replace(SCR, "")):
                    print("NOTE write outside work dir (new file, cannot reveal anything):", p, flush=True)
                    continue
                if not rp.startswith(W):
                    return f"{name} path outside work dir: {k}={v[:300]}"
                continue
            if PATHS.search(p) or ".." in p: return f"{name} path looks outside work dir: {v[:300]}"
    return None

while True:
    try:
        with open(ev) as f:
            f.seek(pos); lines = f.readlines(); pos = f.tell()
    except FileNotFoundError:
        lines = []
    for ln in lines:
        try: d = json.loads(ln)
        except Exception: continue
        if d.get("event") == "init" and d.get("conversation_id"):
            CONV[0] = d["conversation_id"]
        su = d.get("step_update") or {}
        if su.get("step_type") == "tool" and su.get("state") == "ACTIVE":
            tools += 1
            why = check(su.get("tool_name", ""), (su.get("tool_info") or {}).get("parameters") or {})
            if why:
                blob = why + " " + json.dumps((su.get("tool_info") or {}).get("parameters") or {})
                if HARD.search(blob) or HARDTOOL.search(su.get("tool_name", "")):
                    stop(why)                     # certain leak: stop at once
                rec = {"t": int(time.time() - t0), "reply": replies, "tool": su.get("tool_name"), "why": why}
                open(os.path.join(O, "FLAGS.jsonl"), "a").write(json.dumps(rec) + "\n")
                print("FLAG", json.dumps(rec)[:400], flush=True)   # unclear: reviewer decides, run continues
        if su.get("step_type") == "agent_response" and su.get("state") == "DONE":
            u = su.get("usage") or {}
            replies += 1; out_tok += u.get("output_tokens", 0)          # output_tokens already includes thinking
            cost += (u.get("input_tokens", 0) * PIN + u.get("cache_read_tokens", 0) * PCACHE
                     + u.get("output_tokens", 0) * POUT) / 1e6
    save()
    if replies >= MAXR: stop(f"reply limit {MAXR}", leak=False)
    if out_tok >= MAXTOK: stop(f"output token limit {MAXTOK}", leak=False)
    if MAXUSD > 0 and cost >= MAXUSD: stop(f"cost limit ${MAXUSD} at list prices (${cost:.2f})", leak=False)
    if time.time() - t0 >= TO: stop(f"time limit {TO}s", leak=False)
    if subprocess.run(["kill", "-0", pid], capture_output=True).returncode != 0:
        print("agy ended; tool calls checked:", tools, "replies:", replies, "no leak signal"); save(); sys.exit(0)
    time.sleep(2)
