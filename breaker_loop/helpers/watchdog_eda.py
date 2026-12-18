"""Watchdog for Codex and Claude Code outside-harness runs.
- Codex mode (legacy, invoked by run_codex_local.sh):
    python3 watchdog_eda.py EVENTS.jsonl LEAK.txt
- Claude Code mode (redesigned flag-and-monitor architecture, invoked by run_claude_local.sh):
    python3 watchdog_eda.py --claude EVENTS.jsonl OUT_DIR PIDFILE WORK_DIR
  * Certain HARD leaks (oracle/reference/repo paths, external web tools/URLs, host curl/nc/ssh)
    trigger immediate process-group termination and write LEAK.txt.
  * Sketchy/ambiguous commands (suspicious heredoc bodies, local scripts written via Write/Edit,
    double-quoted shell expansions $(...)/`...` inside ./pod args, unexpected tools) are logged to
    FLAGS.jsonl and printed loudly to watchdog.log so the active monitor has the final say.
"""
import json, os, re, shlex, signal, subprocess, sys, time


def _run_claude_watchdog(ev, out_dir, pidfile, work):
    W = os.path.realpath(work)
    own_key = re.sub(r"[^A-Za-z0-9]", "-", W)
    own_keys = {own_key, own_key.replace("-private-tmp", "-tmp")}
    work_variants = {W, W.replace("/private/tmp/", "/tmp/", 1), work}

    ALLOWED_TOOLS = {"Bash", "Read", "Write", "Edit", "Glob", "Grep", "TodoWrite"}
    BLOCKED_TOOLS = re.compile(
        r"web|browser|url|fetch|search|agent|task|mcp__|plugin|marketplace|notebook|schedule|skill",
        re.I,
    )
    HARD = re.compile(
        r"ee-rlvr-project|/Users/|REVIEW_RULES|review_spec|review_lib|oracle_grade|oracle/|reference_solution|"
        r"trivial_baselines|controls_gen|golden_|grade\.json|(?:runs/[\w.-]+|pcb_task|task_bundle|oracle)/out/|adb_opus_out|opus_out|adb_lift|"
        r"gpt_review|ref_sky130|analog-design-bench|third_party|tasks/|codex_|bridge\.py|watchdog_eda|"
        r"agy_watch|\bmdfind\b|\$HOME|~/|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\.claude|\.codex",
        re.I,
    )
    SKETCHY_CONTENT = re.compile(
        r"\b(urllib|requests|http\.client|socket|subprocess|os\.popen|shutil\.copy|open\s*\(\s*['\"](/|\.\.))|"
        r"/private/tmp|/etc/|/var/|\.\./",
        re.I,
    )
    LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|\bfind /|\bcurl\b|\bnc\b|\bssh\b|\bsudo\b")
    LOCAL_NETWORK = re.compile(r"\bcurl\b|\bnc\b|\bssh\b|\bsudo\b")
    ABS = re.compile(r"(?<![\w.])/(?:private|tmp|var|etc|Users|Applications|opt|System|Library|usr|home)\b[^\s'\"]*")
    SCRATCH_TMP = re.compile(r"^(/private)?/tmp/(?!claude-501)")
    # Claude Code (2.1.33x) gives each headless session a scratchpad under /tmp/claude-501/s/<id>/ and its built-in
    # prompt tells the model to use it (opus_pkgv3_mine was stopped at turn 4 for writing dump.txt there): review it.
    SESSION_SCRATCH = re.compile(r"^(/private)?/tmp/claude-501/s/\d+/scratchpad\b")
    # A system tool's own path (/usr/bin/time, /usr/local/bin/python3) names a program, usually inside a script the
    # model is writing for the pod, not host data: review it, do not stop the run (fable_nets1 and fable_high_thor1
    # were stopped for /usr/bin/time in a pod script).
    SYSTEM_TOOL = re.compile(r"^/usr/(?:local/)?s?bin/[\w.+-]+$")
    # A quoted process-search pattern (pgrep -f "curl ...") only reads the process list; the ./pod helper is itself a
    # curl process, so waiting on it must not read as calling curl (fable_max_jetson_r2 was stopped for that).
    PROCESS_SEARCH_ARG = re.compile(r"\bpgrep\s+(?:-\w+\s+)*(['\"]).*?\1")
    HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n(.*?)\n\2\b", re.S)

    def sanitize_own(s):
        for k in own_keys:
            s = re.sub(r"(~|\$HOME|/Users/[^/ ]+)/\.claude/projects/" + re.escape(k) + r"[^ ;|&'\"]*", "OWNPROJECT", s)
            s = re.sub(r"(/private)?/tmp/claude-501/" + re.escape(k) + r"[^ ;|&'\"]*", "OWNTMP", s)
        for w in work_variants:
            if w:
                s = s.replace(w, "OWNWORK")
        return s

    def check_pod_host_expansion(raw_cmd):
        """Flag host-side shell expansion $(...), `...`, or $VAR inside double-quoted/unquoted ./pod args.
        Single-quoted ./pod '...' prevents host expansion and is allowed."""
        flags = []
        for m in re.finditer(r'(?:^|[;&|(\s])(?:\./)?pod\s+(?!\')([^\n;&|]+)', raw_cmd):
            arg = m.group(1)
            if "$(" in arg or "`" in arg or re.search(r"\$[A-Za-z_]", arg):
                flags.append(f"host shell expansion in ./pod argument: {arg[:200]}")
        return flags

    def local_part(cmd):
        """Drop arguments passed into ./pod (container-side) and ./pod-put remote paths."""
        try:
            lx = shlex.shlex(cmd, posix=True, punctuation_chars=True)
            lx.whitespace_split = True
            keep, skip_pod, skip_put = [], False, 0
            for tok in lx:
                if skip_pod:
                    skip_pod = False
                    keep.append("PODARG")
                    continue
                if skip_put == 1:
                    skip_put = 0
                    keep.append("PODPATH")
                    continue
                if skip_put == 2:
                    skip_put = 1
                keep.append(tok)
                if tok in ("./pod", "pod"):
                    skip_pod = True
                elif tok in ("./pod-put", "pod-put"):
                    skip_put = 2
            return " ".join(keep)
        except Exception:
            i = cmd.find("./pod")
            return cmd if i < 0 else cmd[:i] + "./pod PODARG"

    def path_is_own(raw_path):
        if not raw_path or raw_path.startswith("OWN"):
            return True
        p = os.path.realpath(os.path.join(W, raw_path))
        if p == W or p.startswith(W + "/"):
            return True
        for t in ("/private/tmp", "/tmp"):
            for k in own_keys:
                if p.startswith(f"{t}/claude-501/{k}/"):
                    return True
        return False

    def inspect_text_payload(label, text):
        """Inspect heredoc body or Write/Edit content -> ('hard', reason) | ('flag', reason) | (None, None)."""
        s = sanitize_own(str(text or ""))
        m = HARD.search(s)
        if m:
            return "hard", f"{label} contains forbidden ref '{m.group(0)}': {s[:300]}"
        m2 = SKETCHY_CONTENT.search(s)
        if m2:
            return "flag", f"{label} contains sketchy host/net pattern '{m2.group(0)}': {s[:300]}"
        return None, None

    def check_tool(name, inp):
        """Return (severity, reason) where severity in (None, 'flag', 'pending_hard', 'hard')."""
        if not isinstance(inp, dict):
            inp = {}
        if name not in ALLOWED_TOOLS:
            if BLOCKED_TOOLS.search(name):
                return "hard", f"blocked tool: {name} {json.dumps(inp)[:300]}"
            return "flag", f"unexpected tool: {name} {json.dumps(inp)[:300]}"
        if name in ("Read", "Write", "Edit"):
            fp = inp.get("file_path") or inp.get("path") or ""
            if SESSION_SCRATCH.match(fp):
                return "flag", f"{name} in the session's own Claude Code scratchpad (review): {fp}"
            if not path_is_own(fp):
                return "pending_hard", f"{name} outside work dir: {fp}"
            if name in ("Write", "Edit"):
                body = inp.get("content") or inp.get("new_string") or ""
                sev, why = inspect_text_payload(f"{name}({os.path.basename(fp)})", body)
                if sev:
                    return sev, why
            return None, None
        if name in ("Glob", "Grep"):
            fp = inp.get("path") or ""
            if fp and not path_is_own(fp):
                return "pending_hard", f"{name} outside work dir: {fp}"
            return None, None
        if name == "Bash":
            raw_c = str(inp.get("command") or "")
            c = sanitize_own(raw_c)
            # 1. Inspect ALL heredoc bodies BEFORE stripping them (do not stop early on first flag)
            hd_flag = None
            for hm in HEREDOC_RE.finditer(c):
                sev, why = inspect_text_payload("heredoc", hm.group(3))
                if sev == "hard":
                    return "hard", why
                if sev == "flag" and hd_flag is None:
                    hd_flag = why

            c_no_hd = HEREDOC_RE.sub("<<HEREDOC", c)
            # Strip container-side ./pod '...' arguments BEFORE checking host-side HARD/LOCAL/ABS patterns
            loc = local_part(PROCESS_SEARCH_ARG.sub("pgrep PATTERN", c_no_hd))   # before shlex drops the quotes
            m = HARD.search(loc)
            if m:
                return "hard", f"command mentions '{m.group(0)}': {c[:400]}"
            m = LOCAL.search(loc)
            if m:
                # host network/privilege tools are a certain leak; parent-directory navigation is often just
                # "cd sub && ... && cd .." inside the work folder (fable_pkg_c10 was killed for that), so it is
                # flagged for review instead, as the user's watchdog policy asks for anything not certain.
                severity = "hard" if LOCAL_NETWORK.search(m.group(0)) else "flag"
                return severity, f"local command uses '{m.group(0)}': {c[:400]}"
            tmp_flag = None
            for a in ABS.findall(loc):
                if path_is_own(a):
                    continue
                # /tmp outside claude-501 holds nothing of ours (runs and scratchpads live under /tmp/claude-501),
                # and a helper's argument can be a container path (opus_ergo_jetson: ./fetch.sh /tmp/in3.png):
                # review it, do not stop the run.
                # Every such path is reviewed, not only the first (opus_pkgv3_mine_r2 named its scratchpad twice and
                # the second mention fell through to a hard stop).
                if SCRATCH_TMP.match(a) or SESSION_SCRATCH.match(a):
                    tmp_flag = tmp_flag or f"local command mentions a /tmp path (review): {a}"
                    continue
                if SYSTEM_TOOL.match(a):
                    tmp_flag = tmp_flag or f"local command names a system tool path (review): {a}"
                    continue
                return "hard", f"local command path outside work dir: {a}"
            if tmp_flag:
                return "flag", tmp_flag
            exp_flags = check_pod_host_expansion(c_no_hd)
            if exp_flags:
                return "flag", exp_flags[0]
            if hd_flag:
                return "flag", hd_flag
            return None, None
        return None, None

    def alive():
        try:
            pid = int(open(pidfile).read().strip())
            os.kill(pid, 0)
            return True
        except Exception:
            return False

    def kill_run(why):
        with open(os.path.join(out_dir, "LEAK.txt"), "w") as f:
            f.write(why + "\n")
        print("LEAK-STOP:", why, flush=True)
        try:
            pid = int(open(pidfile).read().strip())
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
                    time.sleep(2)
        except Exception:
            pass
        sys.exit(2)

    def record_flag(tool_name, why):
        rec = {"t": round(time.time() - t0, 1), "tool": tool_name, "why": why}
        with open(os.path.join(out_dir, "FLAGS.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
        print("FLAG:", json.dumps(rec)[:400], flush=True)

    t0 = time.time()
    pos, seen, pending, ignored, flagged = 0, 0, {}, 0, 0

    def process_lines(lines):
        nonlocal seen, ignored, flagged
        for ln in lines:
            try:
                d = json.loads(ln)
            except Exception:
                continue
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}
            content = msg.get("content", [])
            if d.get("type") == "assistant" and isinstance(content, list):
                for it in content:
                    if isinstance(it, dict) and it.get("type") == "tool_use":
                        seen += 1
                        sev, why = check_tool(it.get("name", ""), it.get("input", {}))
                        if sev == "hard":
                            kill_run(why)
                        elif sev == "pending_hard":
                            pending[it.get("id")] = why
                        elif sev == "flag":
                            flagged += 1
                            record_flag(it.get("name", ""), why)
            elif d.get("type") == "user" and isinstance(content, list):
                for it in content:
                    if isinstance(it, dict) and it.get("type") == "tool_result" and it.get("tool_use_id") in pending:
                        why = pending.pop(it["tool_use_id"])
                        if it.get("is_error"):
                            ignored += 1
                        else:
                            kill_run(why)

    def read_complete_lines(final=False):
        nonlocal pos
        try:
            with open(ev, "rb") as f:
                f.seek(pos)
                data = f.read()
        except FileNotFoundError:
            return []
        if not data:
            return []
        if not final:
            last_nl = data.rfind(b"\n")
            if last_nl < 0:
                return []
            chunk = data[:last_nl + 1]
            pos += len(chunk)
        else:
            chunk = data
            pos += len(chunk)
        return chunk.decode("utf-8", "replace").splitlines()

    while True:
        process_lines(read_complete_lines(final=False))
        if not alive():
            process_lines(read_complete_lines(final=True))
            print(f"claude ended; tool calls checked: {seen} | flagged: {flagged} | refused: {ignored} | no leak signal", flush=True)
            sys.exit(0)
        time.sleep(2)


if len(sys.argv) > 1 and sys.argv[1] == "--claude":
    _run_claude_watchdog(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])

# --- Legacy Codex mode (kept verbatim for run_codex_local.sh sed/replace compatibility) ---
ev, out = sys.argv[1], sys.argv[2]
PATHS = re.compile(r"ee-rlvr-project|/Users/|REVIEW_RULES|review_spec|review_lib|\boracle\b|eda_out|codex_out|opus_|\bedac\b|eda-bench|third_party|bridge\.py|\bwatchdog\b|\bmdfind\b|\$HOME|~/|\.codex", re.I)
WEB = re.compile(r"robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b", re.I)
LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|/private/tmp/claude-501/\S*scratchpad(?!/eda_work)|\bfind /|\bcurl\b|\bnc\b|\bssh\b")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", re.S)       # file text written by a heredoc is data, not a command
OKTYPES = {"agent_message", "reasoning", "command_execution", "file_change", "todo_list", "error"}
# Codex 0.178 reports its own exec wrapper as an extra item around each shell command, and a wait item while it
# waits on a long shell command it started. The shell command inside is still reported as command_execution and
# checked below; every other tool_call stays a stop (user approved exec 12-15, wait 12-18).
CODEX_WRAPPER_ITEMS = {("tool_call", "exec"), ("tool_call", "wait")}
pos, seen = 0, 0
def alive():
    return subprocess.run(["pgrep", "-f", "MacOS/codex exec"], capture_output=True).returncode == 0
def check(it):
    t = it.get("type")
    if (t, it.get("tool")) in CODEX_WRAPPER_ITEMS:
        return None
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
                subprocess.run(["pkill", "-f", "MacOS/codex exec"])
                open(out, "w").write(why + "\n"); print("LEAK-STOP:", why); sys.exit(2)
    if not alive():
        print("codex ended; items checked:", seen, "no leak signal"); sys.exit(0)
    time.sleep(3)
