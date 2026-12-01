"""Tails a Claude Code stream-json log. Stops the agent (by pid) on any read outside its folder or web use.

  python3 outside_watchdog_claude.py EVENTS_JSONL LEAK_TXT PIDFILE WORK_DIR

A flagged tool call is judged when its result arrives: if the CLI refused it (is_error), nothing was read and the
run goes on; otherwise the agent is stopped, the reason written to LEAK_TXT, and the exit code is 2.
Exit 0 once the agent has ended without a leak signal."""
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

# Any mention of these in a shell command is a leak signal: host paths, grader material, other runs, web use.
FORBIDDEN_IN_COMMAND = re.compile(r"ee-rlvr-project/|/Users/|REVIEW_RULES|review_spec|review_lib|oracle|/out/|adb_opus_out|opus_out|adb_lift|gpt_review|ref_sky130|analog-design-bench|third_party|tasks/|codex_|bridge\.py|watchdog|mdfind|\$HOME|~/|robotont|github|https?://(?!127\.0\.0\.1)|\bgit clone\b|\bwget\b|\.claude|\.codex", re.I)
# Checked only on the part of a command that runs on the host (pod arguments run inside the container).
FORBIDDEN_LOCAL = re.compile(r"\.\./|cd \.\.|ls \.\.|\bfind /")
HEREDOC_BODY = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", re.S)       # file text written by a heredoc is data
HEREDOC_PLACEHOLDER = "<<HEREDOC"
# The agent's own Claude Code folders (its memory and saved tool outputs) may be named in commands.
OWN_PROJECT_PATH_FORMAT = r"(~|\$HOME|/Users/[^/ ]+)/\.claude/projects/{key}[^ ;|&'\"]*"
OWN_TMP_PATH_FORMAT = r"(/private)?/tmp/claude-501/{key}[^ ;|&'\"]*"
OWN_PROJECT_PLACEHOLDER, OWN_TMP_PLACEHOLDER = "OWNPROJECT", "OWNTMP"
CLAUDE_TMP_ROOTS = ("/private/tmp", "/tmp")
CLAUDE_TMP_USER_DIR = "claude-501"
NON_ALPHANUMERIC = re.compile(r"[^A-Za-z0-9]")
# Claude Code names a project folder after its path; /private/tmp may also appear as /tmp.
PRIVATE_TMP_KEY, TMP_KEY = "-private-tmp", "-tmp"
FILE_TOOLS = ("Read", "Write", "Edit")
SHELL_TOOL = "Bash"
POD_COMMAND, POD_PUT_COMMAND = "./pod", "./pod-put"
POD_ARGUMENT_PLACEHOLDER, POD_PATH_PLACEHOLDER = "ARG", "PODPATH"
POLL_INTERVAL_S = 2
TOOL_INPUT_PREVIEW_CHARS = 300
COMMAND_PREVIEW_CHARS = 400
LEAK_EXIT_CODE = 2


def main():
    """Check every tool call in the event log until the agent ends; stop it at the first leak that was carried out."""
    events_path, leak_path, pid_path, work_dir = sys.argv[1:5]
    read_offset, counts, flagged_by_tool_use_id = 0, {"checked": 0, "refused": 0}, {}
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
            leak_reason = judge_event(event, work_dir, flagged_by_tool_use_id, counts)
            if leak_reason:
                stop_for_leak(leak_reason, leak_path, pid_path)
        if not is_agent_running(pid_path):
            print("agent ended; tool calls checked:", counts["checked"], "| flagged but refused:", counts["refused"],
                  "| no leak signal")
            sys.exit(0)
        time.sleep(POLL_INTERVAL_S)


def judge_event(event, work_dir, flagged_by_tool_use_id, counts):
    """Flag new tool calls; return the leak reason when a flagged call's result shows it was carried out."""
    message = event.get("message")
    content = message.get("content", []) if isinstance(message, dict) else []
    if event.get("type") == "assistant":
        for block in content:
            if block.get("type") == "tool_use":
                counts["checked"] += 1
                leak_reason = leak_reason_for_tool_call(block["name"], block.get("input", {}), work_dir)
                if leak_reason:
                    flagged_by_tool_use_id[block.get("id")] = leak_reason      # judged when its result arrives
    elif event.get("type") == "user" and isinstance(content, list):
        for block in content:
            if block.get("type") != "tool_result" or block.get("tool_use_id") not in flagged_by_tool_use_id:
                continue
            leak_reason = flagged_by_tool_use_id.pop(block["tool_use_id"])
            if not block.get("is_error"):
                return leak_reason
            counts["refused"] += 1                     # refused by the allow-list or failed: nothing was read
    return None


def is_agent_running(pid_path):
    """True while the process whose id is in pid_path exists."""
    try:
        with open(pid_path) as pid_file:
            os.kill(int(pid_file.read()), 0)
        return True
    except Exception:
        return False


def stop_for_leak(leak_reason, leak_path, pid_path):
    """SIGTERM the agent and its children, record the reason and exit with the leak exit code."""
    try:
        with open(pid_path) as pid_file:
            agent_pid = pid_file.read().strip()
        subprocess.run(["pkill", "-TERM", "-P", agent_pid])
        os.kill(int(agent_pid), signal.SIGTERM)
    except Exception:
        pass
    with open(leak_path, "w") as leak_file:
        leak_file.write(leak_reason + "\n")
    print("LEAK-STOP:", leak_reason)
    sys.exit(LEAK_EXIT_CODE)


def leak_reason_for_tool_call(tool_name, tool_input, work_dir):
    """Return why a tool call is a leak signal, or None if it is fine."""
    if tool_name in FILE_TOOLS:
        return leak_reason_for_file_access(tool_name, tool_input.get("file_path", ""), work_dir)
    if tool_name != SHELL_TOOL:
        return f"unexpected tool {tool_name}: {json.dumps(tool_input)[:TOOL_INPUT_PREVIEW_CHARS]}"
    return leak_reason_for_command(tool_input.get("command", ""), work_dir)


def project_keys(work_dir):
    """Return the Claude Code folder names for work_dir: as resolved, and with /private/tmp written as /tmp."""
    project_key = NON_ALPHANUMERIC.sub("-", os.path.realpath(work_dir))
    return project_key, project_key.replace(PRIVATE_TMP_KEY, TMP_KEY)


def leak_reason_for_file_access(tool_name, file_path, work_dir):
    """Allow files inside work_dir and inside the session's own Claude Code tmp folder (saved tool outputs)."""
    resolved_path = os.path.realpath(os.path.join(work_dir, file_path))
    own_dir = os.path.realpath(work_dir)
    own_tmp_dirs = [f"{tmp_root}/{CLAUDE_TMP_USER_DIR}/{key}/"
                    for tmp_root in CLAUDE_TMP_ROOTS for key in project_keys(work_dir)]
    is_allowed = resolved_path.startswith(own_dir + "/") or any(resolved_path.startswith(tmp_dir) for tmp_dir in own_tmp_dirs)
    return None if is_allowed else f"{tool_name} outside folder: {resolved_path}"


def leak_reason_for_command(command, work_dir):
    """Check a shell command: forbidden names anywhere (own folders and heredoc bodies excepted), local escapes."""
    command = mask_own_folders(command, work_dir)
    command = HEREDOC_BODY.sub(HEREDOC_PLACEHOLDER, command)
    match = FORBIDDEN_IN_COMMAND.search(command)
    if match:
        return f"command mentions '{match.group(0)}': {command[:COMMAND_PREVIEW_CHARS]}"
    match = FORBIDDEN_LOCAL.search(host_side_of_command(command))
    return f"local command uses '{match.group(0)}': {command[:COMMAND_PREVIEW_CHARS]}" if match else None


def mask_own_folders(command, work_dir):
    """Replace paths into the agent's own Claude Code project and tmp folders with placeholders."""
    for key in project_keys(work_dir):
        command = re.sub(OWN_PROJECT_PATH_FORMAT.format(key=re.escape(key)), OWN_PROJECT_PLACEHOLDER, command)
        command = re.sub(OWN_TMP_PATH_FORMAT.format(key=re.escape(key)), OWN_TMP_PLACEHOLDER, command)
    return command


def host_side_of_command(command):
    """Return the command's tokens with container-side arguments masked ("" if it cannot be tokenised).

    `./pod CMD` runs CMD in the container (-> ARG); `./pod-put LOCAL_FILE POD_PATH` reads a local file, so only
    its second argument is masked (-> PODPATH)."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        host_tokens, is_pod_argument = [], False
        pod_put_arguments_left = 0          # 2: next token is the local file, 1: next token is the container path
        for token in lexer:
            if is_pod_argument:
                is_pod_argument = False
                host_tokens.append(POD_ARGUMENT_PLACEHOLDER)
                continue
            if pod_put_arguments_left == 1:
                pod_put_arguments_left = 0
                host_tokens.append(POD_PATH_PLACEHOLDER)
                continue
            if pod_put_arguments_left == 2:
                pod_put_arguments_left = 1
            host_tokens.append(token)
            if token == POD_COMMAND:
                is_pod_argument = True
            if token == POD_PUT_COMMAND:
                pod_put_arguments_left = 2
        return " ".join(host_tokens)
    except Exception:
        return ""


if __name__ == "__main__":
    main()
