"""Stage 3: multi-turn solver rollouts (OpenRouter tool calling) inside isolated sandboxes.

Isolation contract: the solver pod only ever receives task_prompt.md + workspace/. When the rollout ends
the workspace is pulled out, the solver pod is deleted, and grading happens in a *different, fresh* pod
that receives the oracle + the declared submission files only."""
import json, time
from concurrent.futures import ThreadPoolExecutor
from .gates import grade
from .llm import ReplyTimeout

# Failure definition v1 (full text: docs/FAILURE_DEFINITION.md).
# An attempt ENDS for exactly one of these reasons, recorded as out["stop_reason"]:
#   submitted        the solver called submit
#   turn_limit       MAX_SOLVER_TURNS replies used
#   token_budget     SOLVER_TOKEN_BUDGET output tokens used (thinking included)
#   no_tool_calls    two replies in a row without a tool call
#   reply_timeout    a second reply exceeded SOLVER_REPLY_TIMEOUT_S (the first one only costs a turn)
#   attempt_timeout  SOLVER_ATTEMPT_TIMEOUT_S of wall clock used
#   cost_limit       SOLVER_ATTEMPT_MAX_USD of model spend used by this attempt (0 = no cap). No hand-in turns: the
#                    workspace is graded exactly as it stood when the cap was reached (a passing state counts as a pass)
# In EVERY one of these cases the workspace is pulled and graded as it stands: the attempt passes iff the
# grader passes it. Running out of budget is therefore a solver FAILURE (unless the files already pass),
# never an infrastructure error. Only faults outside the model's control — OpenRouter/HTTP errors after
# retries, pod or grader-pod faults — set out["error"]; those attempts are excluded from the pass rate.


# Version of the solver instructions (prompts/solver_system.md + budget_text). Stored with every attempt;
# pass rates from different versions must not be pooled.  v1: original.  v2 (2026-11-21): adds the generic
# "complete first attempt early" hint.
SOLVER_PROMPT_VERSION = 6


def budget_text(cfg):
    return (f"\n\nBudget for this attempt: at most {cfg.MAX_SOLVER_TURNS} replies (turns) and "
            f"{cfg.SOLVER_TOKEN_BUDGET:,} output tokens in total, thinking included; at most "
            f"{cfg.SOLVER_REPLY_MAX_TOKENS:,} output tokens per reply. A shell command is killed after "
            f"{cfg.SOLVER_CMD_TIMEOUT_S} s. When the budget runs out the workspace is graded exactly as it "
            "stands, so keep the deliverable in its best known state and call submit when it is final."
            + (f" After the budget you get {cfg.SOLVER_WRAPUP_TURNS} extra replies only to write down your current result."
               if cfg.SOLVER_WRAPUP_TURNS else "")
            + (f" To keep the conversation short, the output of commands older than about {cfg.SOLVER_HISTORY_FULL_TURNS} "
               "turns is cut to its first and last part; run a command again if you need its full output."
               if cfg.SOLVER_HISTORY_FULL_TURNS > 0 else ""))


def history_view(msgs, cfg):
    """What is sent to the model this turn; the transcript itself is never changed (failure definition v1.4).
    Command output of the newest SOLVER_HISTORY_FULL_TURNS turns goes out in full. Output of older turns is cut to
    its first and last part; the model's own commands and scripts are always kept. The cut moves in steps of
    SOLVER_HISTORY_TRIM_BATCH turns, so between steps the start of the conversation is byte-identical and a
    provider's prompt cache can be reused."""
    keep, batch, chars = cfg.SOLVER_HISTORY_FULL_TURNS, max(1, cfg.SOLVER_HISTORY_TRIM_BATCH), cfg.SOLVER_HISTORY_KEEP_CHARS
    turns = [i for i, m in enumerate(msgs) if m["role"] == "assistant"]
    old = (len(turns) - keep) // batch * batch if keep > 0 else 0      # oldest turns whose output is shortened
    if old <= 0:
        return msgs
    cut, view = turns[old], []                                         # first assistant message kept in full
    for i, m in enumerate(msgs):
        c = m.get("content") or ""
        if i < cut and m["role"] == "tool" and len(c) > chars + 200:
            m = dict(m, content=f"[earlier output shortened by the harness: {len(c):,} characters, first and last part kept]\n"
                                f"{c[:chars // 3]}\n[...]\n{c[-(chars - chars // 3):]}")
        view.append(m)
    return view

TOOLS = [
    {"type": "function", "function": {"name": "bash", "description": "Run a shell command in the workspace directory (no network). Returns exit code, stdout, stderr.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "Create or overwrite a file (path relative to the workspace).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "submit", "description": "Declare the workspace final. Call once you have verified your solution.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": []}}},
]


def _tool(sb, name, args, cfg):
    if name == "bash":
        r = sb.exec(str(args.get("command", "")), cwd="workspace", timeout=cfg.SOLVER_CMD_TIMEOUT_S)
        out = f"exit_code={r['exit_code']}" + (" (timed out)" if r["timed_out"] else "")
        if r["stdout"]:
            out += "\n--- stdout ---\n" + r["stdout"][-6000:]
        if r["stderr"]:
            out += "\n--- stderr ---\n" + r["stderr"][-2500:]
        return out
    if name == "write_file":
        path = str(args.get("path", "")).lstrip("/")
        if not path or ".." in path.split("/"):
            return "error: invalid path"
        sb.push({path: str(args.get("content", ""))}, "workspace")
        return f"wrote {path}"
    return f"error: unknown tool {name}"


_COLLECT = r"""
import os, shutil, sys
keep, out, n = set(sys.argv[2:]), sys.argv[1], 0
for d, _, fs in os.walk('.'):
    for f in sorted(fs):
        p = os.path.join(d, f)[2:]
        small = os.path.getsize(p) < 200000 and not f.endswith(('.h5', '.vtr', '.vtp', '.vtk', '.bin', '.pyc'))
        if p in keep or (out.endswith('_out') and small and n < 80):
            dst = os.path.join(out, p)
            os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
            shutil.copy(p, dst)
            n += p not in keep
"""


def _collect(sb, subs, dest):
    """Copy the deliverable files (and, for dest '_out', the solver's own small text files such as its
    scripts) out of the workspace into a side directory and pull only that. A simulation workspace can hold
    hundreds of MB of field dumps, so the workspace itself is never downloaded."""
    sb.push({"_collect.py": _COLLECT}, "")
    q = " ".join("'" + f.replace("'", "") + "'" for f in subs)
    sb.exec(f"rm -rf ../{dest}; mkdir -p ../{dest}; python3 ../_collect.py ../{dest} {q}", cwd="workspace", timeout=60)
    return sb.pull(dest)


PROGRESS_BUDGET_S = 600     # total grading time for the progress curve; slow graders get fewer snapshots


def _progress(gsb, bundle, cfg, snaps, final_grade, final_seconds=None):
    """Deterministic progress curve: grade up to 12 evenly spaced workspace snapshots with the task's own
    grader (in the grading pod, after the solver pod is gone; never shown to the solver, never part of
    pass/fail). Returns (curve, label). Label rule:
      no_candidate  no snapshot ever differed from the starter
      converging    best score in the last third of the snapshots > best score in the first third
      regressing    final score < best score seen earlier
      stuck         otherwise (a candidate exists, score did not improve)
    score = checks passed / most checks reported by any snapshot (graders stop early on broken files)."""
    if not snaps:
        return [], "no_candidate"
    # A grader that takes minutes (e.g. Analog Design Bench: 5-15 min each) would spend hours on 12 snapshots:
    # keep the curve inside PROGRESS_BUDGET_S by estimating each grade from the final one.
    most = 12 if not final_seconds else max(1, min(12, int(PROGRESS_BUDGET_S // max(final_seconds, 1))))
    step = max(1, -(-len(snaps) // most))
    picked = snaps[::step] if snaps[-1] in snaps[::step] else snaps[::step] + [snaps[-1]]
    picked = picked[-most:] if len(picked) > most else picked
    curve = []
    for turn, files in picked:
        g = grade(gsb, bundle, bundle.submission(files), f"snap{turn}", cfg.GRADE_TIMEOUT_S)["grade"] or {}
        cs = g.get("checks", [])
        curve.append({"turn": turn, "passed": bool(g.get("passed")), "ok": sum(bool(c.get("passed")) for c in cs),
                      "n": len(cs), "values": {c["name"]: c["value"] for c in cs
                                               if isinstance(c.get("value"), (int, float)) and not c.get("passed")}})
    top = max([c["n"] for c in curve] + [len((final_grade or {}).get("checks", [])), 1])
    for c in curve:
        c["score"] = round(c["ok"] / top, 4)
    sc = [c["score"] for c in curve]
    third = max(1, len(sc) // 3)
    label = ("converging" if len(sc) > 1 and max(sc[-third:]) > max(sc[:third]) else
             "regressing" if sc[-1] < max(sc) else "stuck")
    if curve[-1]["passed"] and len(sc) == 1:
        label = "converging"
    return curve, label


def rollout(pool, llm, bundle, cfg, system, model, idx, on_turn=None, prior=None):
    """One solver attempt -> {"idx","passed","reward","turns","failure","grade","trace","transcript"}.
    `trace` is the human-readable log: per turn the model's reasoning, message, tool calls and results.
    `on_turn(out)` is called after every turn so the trace can be persisted while the rollout runs.

    Resume: every turn end stores a checkpoint (message count + counters) and the transcript in `out`, which
    on_turn persists. Given `prior` (a saved attempt): one that ended properly is returned unchanged; one that
    was cut off (process killed, outage, infra error) is continued from its last checkpoint. The pod is gone, so
    the workspace is rebuilt by re-running the logged tool calls in a fresh pod, while the model is shown the
    ORIGINAL results. Limits: commands that are random or depend on timing (background jobs) may rebuild
    slightly different files; `resumed_at_turn` marks such attempts so they can be audited."""
    if prior and prior.get("stop_reason") and not prior.get("error") and not prior.get("live"):
        return prior
    ck = (prior or {}).get("checkpoint") if (prior or {}).get("transcript") else None
    out = {"idx": idx, "model": model, "passed": False, "reward": 0.0, "turns": 0, "failure": None, "grade": None,
           "trace": [], "live": True, "cost_usd": 0.0, "tokens_in": 0, "tokens_cached": 0, "tokens_out": 0, "stop_reason": None,
           "reply_timeouts": 0, "prompt_version": SOLVER_PROMPT_VERSION, "label": None, "final_files": None,
           "solver_files": None, "progress": [], "progress_label": None, "solved_within": {},
           "wrapup_from_turn": None}
    t0, untouched = time.time(), True
    if ck:
        out.update({k: prior[k] for k in ("reply_timeouts",) if k in prior})
        out.update(turns=ck["turns"], cost_usd=ck["cost_usd"], tokens_in=ck["tokens_in"], tokens_out=ck["tokens_out"],
                   trace=prior["trace"][:ck["turns"]], resumed_at_turn=ck["turns"], wrapup_from_turn=ck.get("wrapup_from_turn"))
    msgs = prior["transcript"][:ck["n_msgs"]] if ck else [{"role": "system", "content": system + budget_text(cfg)},
            {"role": "user", "content": bundle.files["task_prompt.md"] + "\n\nThe workspace files are in the current "
             "directory: " + ", ".join(sorted(bundle.workspace)) + ". Files you must deliver: " +
             ", ".join(bundle.meta["submission_files"]) + "."}]
    out["transcript"] = msgs                # same list object: persisted live by on_turn, needed to resume

    def tick():                             # end of a turn: messages are consistent here, so this is a resume point
        out["checkpoint"] = {"n_msgs": len(msgs), "turns": out["turns"], "cost_usd": out["cost_usd"],
                             "tokens_in": out["tokens_in"], "tokens_out": out["tokens_out"],
                             "wrapup_from_turn": out["wrapup_from_turn"], "wrapup_reason": out.get("wrapup_reason")}
        if on_turn:
            on_turn(out)
    try:
        with pool.claim() as sb:
            sb.push(bundle.workspace, "workspace")
            nudged, sigs, loop_nudged = 0, [], set()
            ladder = ["max", "high", "medium", "low"]
            effort = cfg.SOLVER_REASONING            # lowered by one step after an empty reply, restored after a tool call
            turn_cap, tok_cap, wrap = cfg.MAX_SOLVER_TURNS, cfg.SOLVER_TOKEN_BUDGET, None
            if ck:                          # rebuild the workspace: replay the logged tool calls, discard their output
                for st in out["trace"]:
                    for c in st.get("calls", []):
                        if c["tool"] in ("bash", "write_file"):
                            try:
                                _tool(sb, c["tool"], json.loads(c["args"] or "{}"), cfg)
                            except json.JSONDecodeError:
                                pass
                if ck.get("wrapup_from_turn") is not None:
                    wrap = (ck.get("wrapup_reason") or ("turn_limit" if ck["wrapup_from_turn"] >= cfg.MAX_SOLVER_TURNS else "token_budget"),
                            ck["wrapup_from_turn"])
                    turn_cap = ck["wrapup_from_turn"] + cfg.SOLVER_WRAPUP_TURNS
                    tok_cap = out["tokens_out"] + cfg.SOLVER_WRAPUP_TURNS * cfg.SOLVER_REPLY_MAX_TOKENS
            subs, snaps = bundle.meta["submission_files"], []
            md5 = "md5sum " + " ".join("'" + f.replace("'", "") + "'" for f in subs) + " 2>&1"
            last_sig = sb.exec(md5, cwd="workspace", timeout=20)["stdout"]
            while out["stop_reason"] is None:
                reason = "turn_limit" if out["turns"] >= turn_cap else \
                    "token_budget" if out["tokens_out"] >= tok_cap else \
                    "cost_limit" if (wrap is None and cfg.SOLVER_ATTEMPT_MAX_USD > 0
                                     and (out.get("cost_usd") or 0) >= cfg.SOLVER_ATTEMPT_MAX_USD) else None
                if reason and wrap is None and cfg.SOLVER_WRAPUP_TURNS > 0 and reason != "cost_limit":
                    # Hand-in turns (failure definition v1.1): the budget is spent, the stop reason is fixed, but the
                    # solver gets a few replies to write down whatever it has, so a failure shows how far it got.
                    wrap = (reason, out["turns"])
                    out["wrapup_from_turn"], out["wrapup_reason"] = out["turns"], reason
                    turn_cap = out["turns"] + cfg.SOLVER_WRAPUP_TURNS
                    tok_cap = out["tokens_out"] + cfg.SOLVER_WRAPUP_TURNS * cfg.SOLVER_REPLY_MAX_TOKENS
                    msgs.append({"role": "user", "content": f"Your budget is used up. You have {cfg.SOLVER_WRAPUP_TURNS} "
                                 "final replies for one purpose only: write your best current result into the deliverable "
                                 "now, even if it is incomplete or imperfect. Partial work is graded for progress; an "
                                 "untouched deliverable shows none."})
                elif reason:
                    out["stop_reason"] = wrap[0] if wrap else reason
                    break
                if time.time() - t0 > cfg.SOLVER_ATTEMPT_TIMEOUT_S:
                    out["stop_reason"] = "attempt_timeout"
                    break
                out["turns"] += 1
                step = {"turn": out["turns"], "t": time.time(), "reasoning": "", "content": "", "calls": []}
                out["trace"].append(step)
                try:
                    m = llm.chat(model, history_view(msgs, cfg), tools=TOOLS, temperature=0.8, max_tokens=cfg.SOLVER_REPLY_MAX_TOKENS,
                                 tag="solver", reasoning=effort, deadline=cfg.SOLVER_REPLY_TIMEOUT_S,
                                 retry_timeouts=False, allow_empty=True,
                                 provider=[p.strip() for p in cfg.SOLVER_PROVIDER.split(",") if p.strip()],
                                 max_price=[float(x) for x in cfg.SOLVER_MAX_PRICE.split(",")] if cfg.SOLVER_MAX_PRICE.strip() else None)
                except ReplyTimeout:
                    out["reply_timeouts"] += 1
                    step["content"] = f"(no complete reply within {cfg.SOLVER_REPLY_TIMEOUT_S} s — reply discarded)"
                    if out["reply_timeouts"] >= 2:
                        out["stop_reason"] = "reply_timeout"
                    else:
                        msgs.append({"role": "user", "content": f"Your last reply was not finished within "
                                     f"{cfg.SOLVER_REPLY_TIMEOUT_S} seconds and was discarded; it still used one turn. "
                                     "Reply promptly with a tool call."})
                    tick()
                    continue
                calls = m.get("tool_calls") or []
                out["cost_usd"] = round(out["cost_usd"] + m.get("_cost", 0.0), 5)
                out["tokens_in"] += m.get("_tokens_in", 0)
                out["tokens_cached"] += m.get("_tokens_cached", 0)
                hosts = out.setdefault("providers", {})        # which host served each reply
                hosts[m.get("_provider") or "?"] = hosts.get(m.get("_provider") or "?", 0) + 1
                out["tokens_out"] += m.get("_tokens_out", 0)
                step.update(reasoning=m.get("_reasoning") or "", content=m.get("content") or "")
                msgs.append({"role": "assistant", "content": m.get("content") or "", **({"tool_calls": calls} if calls else {})})
                if effort != cfg.SOLVER_REASONING:
                    step["reasoning_effort"] = effort
                if not calls and not (m.get("content") or "").strip():
                    # Empty reply: no text and no tool call. With finish_reason "length" the whole per-reply allowance
                    # went to thinking. Either way this is a pacing slip, not "the model stopped working": it costs
                    # the turn and the tokens, the solver is told, and the attempt goes on until the turn or token
                    # budget ends (hand-in replies included). To make the next reply more likely to act, it is asked
                    # for with the reasoning effort one step lower; the configured effort returns after a tool call.
                    cut = m.get("_finish") == "length"
                    out["thinking_cutoffs" if cut else "empty_replies"] = out.get("thinking_cutoffs" if cut else "empty_replies", 0) + 1
                    step["content"] = ("(reply cut off: the per-reply token limit was used up by thinking)" if cut
                                       else "(empty reply: no text and no tool call)")
                    msgs[-1]["content"] = "(no output)"       # some providers reject an empty assistant message
                    if effort in ladder and effort != "low":
                        effort = ladder[ladder.index(effort) + 1]
                    msgs.append({"role": "user", "content": (f"Your previous reply hit the {cfg.SOLVER_REPLY_MAX_TOKENS:,}-token "
                                 "thinking limit before emitting a tool call." if cut else "Your previous reply was empty.")
                                 + " Keep reasoning brief and emit a tool call immediately."})
                    tick()
                    continue
                if not calls:
                    # Text without a tool call. Three in a row end the work phase; the solver then still gets the
                    # hand-in replies, so that whatever it has is written down before grading.
                    tick()
                    nudged += 1
                    if wrap is not None:                 # already in the hand-in replies: the turn is used up
                        msgs.append({"role": "user", "content": "No tool call again. Use a tool call to write the deliverable."})
                        continue
                    if nudged >= 3:
                        if cfg.SOLVER_WRAPUP_TURNS > 0:
                            wrap = ("no_tool_calls", out["turns"])
                            out["wrapup_from_turn"], out["wrapup_reason"] = out["turns"], "no_tool_calls"
                            turn_cap = out["turns"] + cfg.SOLVER_WRAPUP_TURNS
                            tok_cap = out["tokens_out"] + cfg.SOLVER_WRAPUP_TURNS * cfg.SOLVER_REPLY_MAX_TOKENS
                            msgs.append({"role": "user", "content": "You have replied three times in a row without a tool "
                                         f"call, so the working phase is over. You have {cfg.SOLVER_WRAPUP_TURNS} final replies for one "
                                         "purpose only: use a tool call to write your best current result into the "
                                         "deliverable now, even if it is incomplete or imperfect."})
                            continue
                        out["stop_reason"] = "no_tool_calls"
                        break
                    msgs.append({"role": "user", "content": "Your reply contained no tool call. Nothing happens in the "
                                 "workspace unless you call a tool: use the tools now, and call submit when the workspace is final."})
                    continue
                effort = cfg.SOLVER_REASONING
                nudged = 0
                for c in calls:
                    name = c["function"]["name"]
                    try:
                        args = json.loads(c["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args, name = {}, "bad_json"
                    if name == "submit":
                        out["stop_reason"], res = "submitted", "submitted"
                    elif name == "bad_json":
                        res = "error: tool arguments were not valid JSON"
                    else:
                        res = _tool(sb, name, args, cfg)
                    msgs.append({"role": "tool", "tool_call_id": c["id"], "content": res})
                    step["calls"].append({"tool": name, "args": c["function"].get("arguments") or "", "result": res})
                    sigs.append((name, c["function"].get("arguments") or "", res))
                notes = []
                if len(sigs) >= 3 and sigs[-1] == sigs[-2] == sigs[-3] and sigs[-1] not in loop_nudged:
                    loop_nudged.add(sigs[-1])       # one nudge per repeated call; the turn limit bounds the rest
                    notes.append("You have made the same tool call three times and got the same result each time. "
                                 "Repeating it will not help; change your approach.")
                left = cfg.MAX_SOLVER_TURNS - out["turns"]
                if left == 5 or (out["tokens_out"] >= 0.8 * cfg.SOLVER_TOKEN_BUDGET and "tok" not in loop_nudged):
                    if left != 5:
                        loop_nudged.add("tok")
                    notes.append(f"Budget reminder: {left} turns and about "
                                 f"{max(0, cfg.SOLVER_TOKEN_BUDGET - out['tokens_out']):,} output tokens are left. Make "
                                 "sure the deliverable is in its best known state.")
                if notes and out["stop_reason"] is None:
                    msgs.append({"role": "user", "content": " ".join(notes)})
                sig = sb.exec(md5, cwd="workspace", timeout=20)["stdout"]
                if sig != last_sig:                 # deliverable changed this turn: keep a snapshot
                    last_sig = sig
                    snaps.append((out["turns"], _collect(sb, subs, "_snap")))
                tick()
            final = _collect(sb, subs, "_out")
        # keep what was handed in, plus the solver's own small files (scripts), for inspection afterwards
        out["final_files"] = {f: final[f] for f in bundle.meta["submission_files"] if f in final}
        out["solver_files"] = {k: v[:60000] for k, v in final.items()
                               if k not in bundle.workspace and k not in bundle.meta["submission_files"]}
        untouched = all(out["final_files"].get(f) == bundle.workspace.get(f) for f in bundle.meta["submission_files"])
        # solver pod is gone; grade in a fresh pod that never ran solver code
        with pool.claim() as gsb:
            g = grade(gsb, bundle, bundle.submission(out["final_files"]), "final", cfg.GRADE_TIMEOUT_S)
            out["progress"], out["progress_label"] = _progress(gsb, bundle, cfg, snaps, g["grade"], (g.get("raw") or {}).get("seconds"))
        out["grade"] = g["grade"]
        for n_turns in (15, 30, 60):
            before = [c for c in out["progress"] if c["turn"] <= n_turns]
            out["solved_within"][str(n_turns)] = bool((g["grade"] or {}).get("passed")) if out["turns"] <= n_turns \
                else bool(before and before[-1]["passed"])
        if g["grade"] is None:
            out["failure"] = "oracle produced no result on this submission: " + (g["raw"]["stdout"] + g["raw"]["stderr"])[-600:]
        else:
            out["passed"] = bool(g["grade"].get("passed"))
            out["reward"] = float(g["grade"].get("reward") or 0.0)
            if not out["passed"]:
                bad = [c for c in g["grade"].get("checks", []) if not c.get("passed")]
                out["failure"] = json.dumps({"failed_checks": bad[:8], "errors": g["grade"].get("errors", [])[:3],
                                             "stop_reason": out["stop_reason"]})[:2500]
    except Exception as e:  # infra/LLM error: recorded, never counted as a solver pass
        out["failure"] = f"rollout_error: {type(e).__name__}: {e}"
        out["error"] = True
    # coarse automatic label; "candidate_failed" attempts still need a human to name the engineering mistake
    out["label"] = ("infra_error" if out.get("error") else "pass" if out["passed"] else
                    "no_candidate" if not out["final_files"] or untouched else "candidate_failed")
    out["live"] = False
    out["seconds"] = round(time.time() - t0, 1)
    out["transcript"] = msgs
    return out


def probe(pool, llm, bundle, cfg, system, model, k, on_turn=None, prior=None):
    """k attempts in a small thread pool. `prior` = {idx: saved attempt} to keep or resume (see rollout)."""
    with ThreadPoolExecutor(max_workers=max(1, min(cfg.MAX_CONCURRENCY // 2, k))) as ex:
        return list(ex.map(lambda i: rollout(pool, llm, bundle, cfg, system, model, i, on_turn, (prior or {}).get(i)), range(k)))


def classify(pass_rate, cfg):
    if pass_rate >= 1.0:
        return "too_easy"
    if pass_rate <= 0.0:
        return "zero"            # needs the fairness re-audit before it may be called frontier_hard
    if cfg.BAND_LO <= pass_rate <= cfg.BAND_HI:
        return "golden"
    return "easy"                # solvable most of the time: some signal, low discrimination
