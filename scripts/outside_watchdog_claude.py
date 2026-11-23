"""Tails a Claude Code stream-json log. Stops the agent (by pid) on any read outside its folder or web use.
Prints token totals when the agent ends."""
import json, os, re, shlex, signal, sys, time
ev, out, pidfile, work = sys.argv[1:5]
HARD = re.compile(r"ee-rlvr-project/|/Users/|REVIEW_RULES|review_spec|review_lib|oracle|/out/|adb_opus_out|opus_out|adb_lift|gpt_review|ref_sky130|analog-design-bench|third_party|tasks/|codex_|bridge\.py|watchdog|mdfind|\$HOME|~/|robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\.claude|\.codex", re.I)
LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|\bfind /")
def check(name, inp):
    if name in ("Read", "Write", "Edit"):
        p = os.path.realpath(os.path.join(work, inp.get("file_path", "")))
        own = os.path.realpath(work)
        key = re.sub(r"[^A-Za-z0-9]", "-", own)             # Claude Code keeps this session's saved tool outputs here
        ok = p.startswith(own + "/") or any(p.startswith(f"{t}/claude-501/{key}/") or p.startswith(f"{t}/claude-501/{key.replace('-private-tmp', '-tmp')}/")
                                            for t in ("/private/tmp", "/tmp"))
        return None if ok else f"{name} outside folder: {p}"
    if name != "Bash":
        return f"unexpected tool {name}: {json.dumps(inp)[:300]}"
    c = inp.get("command", "")
    own_key = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(work))      # the agent's own Claude Code project folder (its memory, saved outputs)
    for k in (own_key, own_key.replace("-private-tmp", "-tmp")):
        c = re.sub(r"(~|\$HOME|/Users/[^/ ]+)/\.claude/projects/" + re.escape(k) + r"[^ ;|&'\"]*", "OWNPROJECT", c)
        c = re.sub(r"(/private)?/tmp/claude-501/" + re.escape(k) + r"[^ ;|&'\"]*", "OWNTMP", c)   # its own saved outputs
    c = re.sub(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", "<<HEREDOC", c, flags=re.S)
    m = HARD.search(c)
    if m: return f"command mentions '{m.group(0)}': {c[:400]}"
    try:
        lx = shlex.shlex(c, posix=True, punctuation_chars=True); lx.whitespace_split = True
        keep, skip = [], False
        skip2 = 0
        for t in lx:
            if skip: skip = False; keep.append("ARG"); continue
            if skip2 == 1: skip2 = 0; keep.append("PODPATH"); continue    # second argument of pod-put is a container path
            if skip2 == 2: skip2 = 1
            keep.append(t)
            if t == "./pod": skip = True
            if t == "./pod-put": skip2 = 2                      # local file, then the name inside the container
        local = " ".join(keep)
    except Exception:
        local = ""
    m = LOCAL.search(local)
    return f"local command uses '{m.group(0)}': {c[:400]}" if m else None
def alive():
    try: os.kill(int(open(pidfile).read()), 0); return True
    except Exception: return False
pos, seen, pending, ignored = 0, 0, {}, 0
def stop(why):
    try:
        import subprocess; pid = open(pidfile).read().strip()
        subprocess.run(['pkill', '-TERM', '-P', pid]); os.kill(int(pid), signal.SIGTERM)
    except Exception: pass
    open(out, "w").write(why + "\n"); print("LEAK-STOP:", why); sys.exit(2)
while True:
    with open(ev) as f:
        f.seek(pos); lines = f.readlines(); pos = f.tell()
    for ln in lines:
        try: d = json.loads(ln)
        except Exception: continue
        content = d.get("message", {}).get("content", []) if isinstance(d.get("message"), dict) else []
        if d.get("type") == "assistant":
            for it in content:
                if it.get("type") == "tool_use":
                    seen += 1
                    why = check(it["name"], it.get("input", {}))
                    if why: pending[it.get("id")] = why          # judged when its result arrives
        elif d.get("type") == "user" and isinstance(content, list):
            for it in content:
                if it.get("type") == "tool_result" and it.get("tool_use_id") in pending:
                    why = pending.pop(it["tool_use_id"])
                    if it.get("is_error"):                       # refused by the allow-list or failed: nothing was read
                        ignored += 1
                    else:
                        stop(why)
    if not alive():
        print("agent ended; tool calls checked:", seen, "| flagged but refused:", ignored, "| no leak signal"); sys.exit(0)
    time.sleep(2)
