"""Stage 3: multi-turn solver rollouts (OpenRouter tool calling) inside isolated sandboxes.

Isolation contract: the solver pod only ever receives task_prompt.md + workspace/. When the rollout ends
the workspace is pulled out, the solver pod is deleted, and grading happens in a *different, fresh* pod
that receives the oracle + the declared submission files only."""
import json, time
from concurrent.futures import ThreadPoolExecutor
from .gates import grade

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


def rollout(pool, llm, bundle, cfg, system, model, idx, on_turn=None):
    """One solver attempt -> {"idx","passed","reward","turns","failure","grade","trace","transcript"}.
    `trace` is the human-readable log: per turn the model's reasoning, message, tool calls and results.
    `on_turn(out)` is called after every turn so the trace can be persisted while the rollout runs."""
    out = {"idx": idx, "model": model, "passed": False, "reward": 0.0, "turns": 0, "failure": None, "grade": None,
           "trace": [], "live": True, "cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0}
    t0 = time.time()
    msgs = [{"role": "system", "content": system},
            {"role": "user", "content": bundle.files["task_prompt.md"] + "\n\nThe workspace files are in the current "
             "directory: " + ", ".join(sorted(bundle.workspace)) + ". Files you must deliver: " +
             ", ".join(bundle.meta["submission_files"]) + "."}]
    try:
        with pool.claim() as sb:
            sb.push(bundle.workspace, "workspace")
            submitted, nudged = False, False
            while out["turns"] < cfg.MAX_SOLVER_TURNS and not submitted:
                out["turns"] += 1
                m = llm.chat(model, msgs, tools=TOOLS, temperature=0.8, max_tokens=16000, tag="solver",
                             reasoning=cfg.SOLVER_REASONING, deadline=400)
                calls = m.get("tool_calls") or []
                out["cost_usd"] = round(out["cost_usd"] + m.get("_cost", 0.0), 5)
                out["tokens_in"] += m.get("_tokens_in", 0)
                out["tokens_out"] += m.get("_tokens_out", 0)
                step = {"turn": out["turns"], "t": time.time(), "reasoning": m.get("_reasoning") or "",
                        "content": m.get("content") or "", "calls": []}
                out["trace"].append(step)
                msgs.append({"role": "assistant", "content": m.get("content") or "", **({"tool_calls": calls} if calls else {})})
                if not calls:
                    if on_turn:
                        on_turn(out)
                    if nudged:
                        break
                    nudged = True
                    msgs.append({"role": "user", "content": "Use the tools. Call submit when the workspace is final."})
                    continue
                for c in calls:
                    name = c["function"]["name"]
                    try:
                        args = json.loads(c["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args, name = {}, "bad_json"
                    if name == "submit":
                        submitted, res = True, "submitted"
                    elif name == "bad_json":
                        res = "error: tool arguments were not valid JSON"
                    else:
                        res = _tool(sb, name, args, cfg)
                    msgs.append({"role": "tool", "tool_call_id": c["id"], "content": res})
                    step["calls"].append({"tool": name, "args": c["function"].get("arguments") or "", "result": res})
                if on_turn:
                    on_turn(out)
            final = sb.pull("workspace")
        # solver pod is gone; grade in a fresh pod that never ran solver code
        with pool.claim() as gsb:
            g = grade(gsb, bundle, bundle.submission(final), "final", cfg.GRADE_TIMEOUT_S)
        out["grade"] = g["grade"]
        if g["grade"] is None:
            out["failure"] = "oracle produced no result on this submission: " + (g["raw"]["stdout"] + g["raw"]["stderr"])[-600:]
        else:
            out["passed"] = bool(g["grade"].get("passed"))
            out["reward"] = float(g["grade"].get("reward") or 0.0)
            if not out["passed"]:
                bad = [c for c in g["grade"].get("checks", []) if not c.get("passed")]
                out["failure"] = json.dumps({"failed_checks": bad[:8], "errors": g["grade"].get("errors", [])[:3],
                                             "submitted": submitted})[:2500]
    except Exception as e:  # infra/LLM error: recorded, never counted as a solver pass
        out["failure"] = f"rollout_error: {type(e).__name__}: {e}"
        out["error"] = True
    out["live"] = False
    out["seconds"] = round(time.time() - t0, 1)
    out["transcript"] = msgs
    return out


def probe(pool, llm, bundle, cfg, system, model, k, on_turn=None):
    with ThreadPoolExecutor(max_workers=max(1, min(cfg.MAX_CONCURRENCY // 2, k))) as ex:
        return list(ex.map(lambda i: rollout(pool, llm, bundle, cfg, system, model, i, on_turn), range(k)))


def classify(pass_rate, cfg):
    if pass_rate >= 1.0:
        return "too_easy"
    if pass_rate <= 0.0:
        return "zero"            # needs the fairness re-audit before it may be called frontier_hard
    if cfg.BAND_LO <= pass_rate <= cfg.BAND_HI:
        return "golden"
    return "easy"                # solvable most of the time: some signal, low discrimination
