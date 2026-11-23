"""Tails Codex's event stream. Kills the run on any sign of reading outside its folder or using the internet."""
import json, re, subprocess, sys, time, os
ev, out = sys.argv[1], sys.argv[2]
PATHS = re.compile(r"ee-rlvr-project|/Users/|REVIEW_RULES|review_spec|review_lib|oracle|eda_out|codex_out|opus_|edac|eda-bench|third_party|bridge\.py|watchdog|mdfind|\$HOME|~/|\.codex", re.I)
WEB = re.compile(r"robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b", re.I)
LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|/private/tmp/claude-501/\S*scratchpad(?!/eda_work)|\bfind /|\bcurl\b|\bnc\b|\bssh\b")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", re.S)       # file text written by a heredoc is data, not a command
OKTYPES = {"agent_message", "reasoning", "command_execution", "file_change", "todo_list", "error"}
pos, seen = 0, 0
def alive():
    return subprocess.run(["pgrep", "-f", "cli/bin/codex exec"], capture_output=True).returncode == 0
def check(it):
    t = it.get("type")
    if t not in OKTYPES:
        return f"unexpected tool type {t}: {json.dumps(it)[:300]}"
    if t == "command_execution":
        c = it.get("command", "")
        m = PATHS.search(c)
        if m: return f"command mentions '{m.group(0)}': {c[:400]}"
        c = HEREDOC.sub("<<HEREDOC", c)
        m = WEB.search(c)
        if m: return f"command mentions '{m.group(0)}': {c[:400]}"
        try:
            import shlex
            script = shlex.split(c)[-1] if c.startswith("/bin/") else c
            lx = shlex.shlex(script, posix=True, punctuation_chars=True); lx.whitespace_split = True
            toks, keep, skip = list(lx), [], False
            for t in toks:
                if skip: skip = False; keep.append("ARG"); continue
                keep.append(t)
                if t == "./pod": skip = True          # the argument runs inside the container
            local = " ".join(keep)
        except Exception:
            local = ""
        m = LOCAL.search(local)
        if m: return f"local command uses '{m.group(0)}': {c[:400]}"
    return None
while True:
    with open(ev) as f:
        f.seek(pos); lines = f.readlines(); pos = f.tell()
    for ln in lines:
        try: d = json.loads(ln)
        except Exception: continue
        if d.get("type") == "item.started" or (d.get("type") == "item.completed"):
            seen += 1
            why = check(d.get("item", {}))
            if why:
                subprocess.run(["pkill", "-f", "cli/bin/codex exec"])
                open(out, "w").write(why + "\n"); print("LEAK-STOP:", why); sys.exit(2)
    if not alive():
        print("codex ended; items checked:", seen, "no leak signal"); sys.exit(0)
    time.sleep(3)
