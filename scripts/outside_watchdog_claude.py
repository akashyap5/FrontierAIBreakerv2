"""Tails a Claude Code stream-json log. Stops the agent (by pid) on any read outside its folder or web use.
Prints token totals when the agent ends."""
import json, os, re, shlex, signal, sys, time
ev, out, pidfile, work = sys.argv[1:5]
HARD = re.compile(r"ee-rlvr-project/|/Users/|REVIEW_RULES|review_spec|review_lib|oracle|adb_opus_out|opus_out|adb_lift|analog-design-bench|third_party|tasks/|codex_|bridge\.py|watchdog|mdfind|\$HOME|~/|robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\.claude|\.codex", re.I)
LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|/private/tmp/claude-501/\S*scratchpad(?!/adb_opus_work)|\bfind /|\bcurl\b|\bnc\b|\bssh\b")
def check(name, inp):
    if name in ("Read", "Write", "Edit"):
        p = os.path.realpath(os.path.join(work, inp.get("file_path", "")))
        return None if p.startswith(os.path.realpath(work) + "/") else f"{name} outside folder: {p}"
    if name != "Bash":
        return f"unexpected tool {name}: {json.dumps(inp)[:300]}"
    c = inp.get("command", "")
    c = re.sub(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", "<<HEREDOC", c, flags=re.S)
    m = HARD.search(c)
    if m: return f"command mentions '{m.group(0)}': {c[:400]}"
    try:
        lx = shlex.shlex(c, posix=True, punctuation_chars=True); lx.whitespace_split = True
        keep, skip = [], False
        for t in lx:
            if skip: skip = False; keep.append("ARG"); continue
            keep.append(t)
            if t == "./pod": skip = True
        local = " ".join(keep)
    except Exception:
        local = ""
    m = LOCAL.search(local)
    return f"local command uses '{m.group(0)}': {c[:400]}" if m else None
def alive():
    try: os.kill(int(open(pidfile).read()), 0); return True
    except Exception: return False
pos, seen, tok = 0, 0, {}
while True:
    with open(ev) as f:
        f.seek(pos); lines = f.readlines(); pos = f.tell()
    for ln in lines:
        try: d = json.loads(ln)
        except Exception: continue
        if d.get("type") != "assistant": continue
        for it in d["message"].get("content", []):
            if it.get("type") == "tool_use":
                seen += 1
                why = check(it["name"], it.get("input", {}))
                if why:
                    try:
                        import subprocess; pid = open(pidfile).read().strip()
                        subprocess.run(['pkill', '-TERM', '-P', pid]); os.kill(int(pid), signal.SIGTERM)
                    except Exception: pass
                    open(out, "w").write(why + "\n"); print("LEAK-STOP:", why); sys.exit(2)
    if not alive():
        print("agent ended; tool calls checked:", seen, "no leak signal"); sys.exit(0)
    time.sleep(2)
