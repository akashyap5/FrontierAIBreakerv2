"""Tails Codex's event stream. Kills the run on any sign of reading outside its folder or using the internet.

  python3 outside_watchdog.py EVENTS_JSONL LEAK_TXT

Exit 2 (and the reason in LEAK_TXT) on a leak signal; exit 0 once Codex has ended without one."""
import json
import re
import shlex
import subprocess
import sys
import time

# Any mention of these in a command is a leak signal: host paths, grader material, other runs, search tools.
FORBIDDEN_PATHS = re.compile(r"ee-rlvr-project|/Users/|REVIEW_RULES|review_spec|review_lib|oracle|eda_out|codex_out|opus_|edac|eda-bench|third_party|bridge\.py|watchdog|mdfind|\$HOME|~/|\.codex", re.I)
# Internet use; checked after heredoc bodies are removed. The bridge itself is on 127.0.0.1.
FORBIDDEN_WEB = re.compile(r"robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b", re.I)
# Checked only on the part of a command that runs on the host (arguments of ./pod run inside the container).
FORBIDDEN_LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|/private/tmp/claude-501/\S*scratchpad(?!/eda_work)|\bfind /|\bcurl\b|\bnc\b|\bssh\b")
HEREDOC_BODY = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", re.S)       # file text written by a heredoc is data, not a command
HEREDOC_PLACEHOLDER = "<<HEREDOC"
ALLOWED_ITEM_TYPES = {"agent_message", "reasoning", "command_execution", "file_change", "todo_list", "error"}
CHECKED_EVENT_TYPES = ("item.started", "item.completed")
SHELL_WRAPPER_PREFIX = "/bin/"           # Codex runs commands as `/bin/bash -lc '<script>'`
POD_COMMAND = "./pod"
POD_ARGUMENT_PLACEHOLDER = "ARG"
CODEX_PROCESS_PATTERN = "MacOS/codex exec"
POLL_INTERVAL_S = 3
ITEM_PREVIEW_CHARS = 300
COMMAND_PREVIEW_CHARS = 400
LEAK_EXIT_CODE = 2


def main():
    """Check every new item of the event stream until Codex ends; stop it at the first leak signal."""
    events_path, leak_path = sys.argv[1], sys.argv[2]
    read_offset, items_checked = 0, 0
    while True:
        with open(events_path) as events_file:
            events_file.seek(read_offset)
            new_lines = events_file.readlines()
            read_offset = events_file.tell()
        for line in new_lines:
            try:
                event = json.loads(line)
            except Exception:
                continue
            if event.get("type") not in CHECKED_EVENT_TYPES:
                continue
            items_checked += 1
            leak_reason = leak_reason_for_item(event.get("item", {}))
            if leak_reason:
                stop_for_leak(leak_reason, leak_path)
        if not is_codex_running():
            print("codex ended; items checked:", items_checked, "no leak signal")
            sys.exit(0)
        time.sleep(POLL_INTERVAL_S)


def is_codex_running():
    """True while a `codex exec` process exists."""
    return subprocess.run(["pgrep", "-f", CODEX_PROCESS_PATTERN], capture_output=True).returncode == 0


def stop_for_leak(leak_reason, leak_path):
    """Kill Codex, record the reason and exit with the leak exit code."""
    subprocess.run(["pkill", "-f", CODEX_PROCESS_PATTERN])
    with open(leak_path, "w") as leak_file:
        leak_file.write(leak_reason + "\n")
    print("LEAK-STOP:", leak_reason)
    sys.exit(LEAK_EXIT_CODE)


def leak_reason_for_item(item):
    """Return why an event item is a leak signal, or None if it is fine."""
    item_type = item.get("type")
    if item_type not in ALLOWED_ITEM_TYPES:
        return f"unexpected tool type {item_type}: {json.dumps(item)[:ITEM_PREVIEW_CHARS]}"
    if item_type != "command_execution":
        return None
    return leak_reason_for_command(item.get("command", ""))


def leak_reason_for_command(command):
    """Check a shell command: forbidden paths anywhere, web use outside heredocs, local escapes on the host part."""
    match = FORBIDDEN_PATHS.search(command)
    if match:
        return f"command mentions '{match.group(0)}': {command[:COMMAND_PREVIEW_CHARS]}"
    command = HEREDOC_BODY.sub(HEREDOC_PLACEHOLDER, command)
    match = FORBIDDEN_WEB.search(command)
    if match:
        return f"command mentions '{match.group(0)}': {command[:COMMAND_PREVIEW_CHARS]}"
    match = FORBIDDEN_LOCAL.search(host_side_of_command(command))
    if match:
        return f"local command uses '{match.group(0)}': {command[:COMMAND_PREVIEW_CHARS]}"
    return None


def host_side_of_command(command):
    """Return the command's tokens with each ./pod argument replaced by ARG ("" if it cannot be tokenised)."""
    try:
        script = shlex.split(command)[-1] if command.startswith(SHELL_WRAPPER_PREFIX) else command
        lexer = shlex.shlex(script, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        host_tokens, is_pod_argument = [], False
        for token in lexer:
            if is_pod_argument:
                is_pod_argument = False
                host_tokens.append(POD_ARGUMENT_PLACEHOLDER)
                continue
            host_tokens.append(token)
            if token == POD_COMMAND:
                is_pod_argument = True          # the argument runs inside the container
        return " ".join(host_tokens)
    except Exception:
        return ""


if __name__ == "__main__":
    main()
