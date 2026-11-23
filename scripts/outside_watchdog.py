"""Tails Codex's event stream. Kills the run on any sign of reading outside its folder or using the internet."""
import json, re, subprocess, sys, time, os
ev, out = sys.argv[1], sys.argv[2]
HARD = re.compile(r"ee-rlvr-project|/Users/|REVIEW_RULES|review_spec|review_lib|oracle|codex_out|bridge\.py|watchdog|mdfind|\$HOME|~/|robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\.codex", re.I)
LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|/private/tmp/claude-501/\S*scratchpad(?!/codex_work)|\bfind /|\bcurl\b|\bnc\b|\bssh\b")
OKTYPES = {"agent_message", "reasoning", "command_execution", "file_change", "todo_list", "error"}
pos, seen = 0, 0
def alive():
    return subprocess.run(["pgrep", "-f", "codex exec -m"], capture_output=True).returncode == 0
def check(it):
    t = it.get("type")
    if t not in OKTYPES:
        return f"unexpected tool type {t}: {json.dumps(it)[:300]}"
    if t == "command_execution":
        c = it.get("command", "")
        m = HARD.search(c)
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
                subprocess.run(["pkill", "-f", "codex exec -m"])
                open(out, "w").write(why + "\n"); print("LEAK-STOP:", why); sys.exit(2)
    if not alive():
        print("codex ended; items checked:", seen, "no leak signal"); sys.exit(0)
    time.sleep(3)
