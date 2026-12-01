"""Local dashboard for the EE RLVR engine.

  python -m orchestrator.dashboard [--port 8787] [--env configs/local.env]

Shows every run under ./runs, each task's live pipeline stage (from status.json written by main.py),
gate results, the task bundle and solver rollouts — and can launch a new run for a chosen tool,
difficulty and mode. Binds to 127.0.0.1 only; it starts local processes, so do not expose it.
"""
import argparse, glob, json, os, re, signal, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(ROOT, "runs")
SAFE = re.compile(r"^[\w.-]+$")
STAGES = ["generate", "stage1", "stage2", "probe", "gate4", "done"]
TOOL_LABELS = {"ngspice": "ngspice — analog / power SPICE", "openems": "openEMS — FDTD field solver (SI/PI)",
               "kicad": "kicad-cli — PCB DRC", "iverilog": "Icarus / Verilator — RTL",
               "skrf": "scikit-rf — S-parameter networks", "elmer": "Elmer FEM — electro-thermal / magnetics"}
LAUNCH = {"proc": None, "log": None, "cmd": None, "started": None}
ENV_FILE = "configs/local.env"


def _json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def LEVERS():
    return _json(os.path.join(ROOT, "configs", "levers.json"), {}).get("levers", [])


def tool_options():
    levers = _json(os.path.join(ROOT, "configs", "levers.json"), {}).get("levers", [])
    worker = {}
    for r in sorted(os.listdir(RUNS), reverse=True) if os.path.isdir(RUNS) else []:
        worker = (_json(os.path.join(RUNS, r, "run.json")) or {}).get("worker_tools") or {}
        if worker:
            break
    out = {}
    for l in levers:
        if not l.get("enabled", True):
            continue
        for t in l.get("requires", [])[:1]:
            o = out.setdefault(t, {"id": t, "label": TOOL_LABELS.get(t, t), "levers": [], "domain": l["domain"],
                                   "available": worker.get(t) if worker else None})
            o["levers"].append({"id": l["id"], "description": l["description"]})
    return list(out.values())


def default_ladder():
    """The solver ladder a dashboard-launched run would use (from the env file)."""
    try:
        from .config import Cfg
        return Cfg.load(os.path.join(ROOT, ENV_FILE)).ladder
    except Exception:
        return []


def task_status(run_dir, task_id, run_live, closed=False):
    d = os.path.join(run_dir, "tasks", task_id)
    st = _json(os.path.join(d, "status.json"))
    if st is None:                                   # runs made before status tracking existed
        sm = _json(os.path.join(d, "summary.json"), {})
        meta = _json(os.path.join(d, "bundle", "meta.json"), {})
        st = {"task_id": task_id, "stage": "done" if sm else "generate", "state": sm.get("status", "interrupted"),
              "lever_ids": sm.get("lever_ids", []), "title": meta.get("title"), "domain": meta.get("domain"),
              "repairs": sm.get("repairs", 0), "pass_rate": sm.get("pass_rate"), "k": sm.get("k"),
              "band": sm.get("band"), "cost_usd": sm.get("cost_usd"), "events": [], "tools": []}
    if not st.get("tools"):                          # older runs: derive the tool from the lever catalog
        st["tools"] = sorted({t for l in LEVERS() if l["id"] in (st.get("lever_ids") or []) for t in l.get("requires", [])[:1]})
    if st.get("state") == "running" and not run_live:
        st["state"] = "done" if closed else "interrupted"     # closed: stopped on purpose after its results were recorded
    st.pop("events", None)
    st["attempts"] = attempts(d)
    notes = (_json(os.path.join(RUNS, "curation.json"), {}) or {}).get("notes", {})   # hand-marked voids, e.g. a paused clock
    run_id = os.path.basename(run_dir)
    st["attempts"] = [dict(a, void=True) if str(notes.get(f"{run_id}/{a.get('name')}", "")).startswith(("VOID", "NOT RUN")) else a
                      for a in st["attempts"]]
    if not run_live:                                 # an attempt cut off with its run (killed, crashed) is void, not a fail
        st["attempts"] = [a if a["done"] else dict(a, void=True) for a in st["attempts"]]
    return st


def interrupted(info, tasks):
    """A run that ended without one graded attempt because it was killed, crashed or hit an infrastructure error
    (e.g. a pod 503 at the gates) is noise: hidden automatically. Runs rejected by the gates finish normally and stay."""
    graded = any(a["done"] and not a["void"] for t in tasks for a in t.get("attempts", []))
    broke = info.get("finished") is None or any(t.get("state") in ("interrupted", "error") for t in tasks)
    return broke and not graded


_ATT = {}
def attempts(task_dir):
    """Outcome of every finished solver attempt in a task: [{"model", "passed", "void"}] (cached by file mtime)."""
    out = []
    for f in sorted(glob.glob(os.path.join(task_dir, "rollouts", "*_[0-9]*.json"))):
        m = os.path.getmtime(f)
        if _ATT.get(f, (None,))[0] != m:
            d = _json(f, {}) or {}
            fin = d.get("stop_reason") is not None and not d.get("live")   # in progress, or submitted but still being graded
            _ATT[f] = (m, {"model": d.get("model"), "passed": bool(d.get("passed")),
                           "void": bool(d.get("error")) or d.get("label") == "infra_error", "done": bool(fin),
                           "turns": d.get("turns"), "cost_usd": d.get("cost_usd"), "stop": d.get("stop_reason"),
                           "name": os.path.basename(f)[:-5]})
        out.append(_ATT[f][1])
    return out


def state():
    runs = []
    cur = _json(os.path.join(RUNS, "curation.json"), {})      # hand curation: hidden (bad/void) runs, legit failures
    hidden, legit, closed = cur.get("hidden", {}), cur.get("legit", {}), cur.get("closed", {})
    for r in sorted(os.listdir(RUNS), reverse=True) if os.path.isdir(RUNS) else []:
        rd = os.path.join(RUNS, r)
        if not os.path.isdir(os.path.join(rd, "tasks")):
            continue
        info = _json(os.path.join(rd, "run.json")) or {"run_id": r, "mode": "training" if r.endswith("train") else "generation"}
        live = info.get("finished") is None and _alive(info.get("pid"))
        if r in hidden and not live:
            continue
        info["live"] = live
        info["legit"] = legit.get(r)
        info["tasks"] = [task_status(rd, t, live, r in closed) for t in sorted(os.listdir(os.path.join(rd, "tasks")))]
        info["closed"] = closed.get(r)
        if not live and r not in legit and interrupted(info, info["tasks"]):
            continue
        runs.append(info)
    p = LAUNCH["proc"]
    return {"runs": runs, "external": cur.get("external", {}), "tools": tool_options(), "stages": STAGES, "now": time.time(), "ladder": default_ladder(),
            "launcher": {"running": bool(p and p.poll() is None), "cmd": LAUNCH["cmd"], "started": LAUNCH["started"],
                         "exit": None if not p else p.poll(), "has_key": bool(os.environ.get("OPENROUTER_API_KEY"))}}


def task_detail(run, task):
    d = os.path.join(RUNS, run, "tasks", task)
    out = {"status": _json(os.path.join(d, "status.json")), "summary": _json(os.path.join(d, "summary.json")),
           "files": {}, "gates": [], "rollouts": []}
    bd = os.path.join(d, "bundle")
    for base, _, fs in os.walk(bd):
        for f in sorted(fs):
            p = os.path.join(base, f)
            try:
                with open(p, errors="replace") as fh:
                    out["files"][os.path.relpath(p, bd)] = fh.read(200_000)
            except OSError:
                pass
    gd = os.path.join(d, "gates")
    for f in sorted(os.listdir(gd)) if os.path.isdir(gd) else []:
        g = _json(os.path.join(gd, f), {})
        if "stage1" in g:
            s1, s2 = g.get("stage1") or {}, g.get("stage2") or None
            out["gates"].append({"name": f[:-5], "stage1_ok": s1.get("ok"),
                                 "checks": [{"name": c["name"], "ok": c["ok"], "detail": (c.get("detail") or "")[:1500]} for c in s1.get("checks", [])],
                                 "reference_checks": (s1.get("reference_grade") or {}).get("checks"),
                                 "stage2": s2 and {"fair": s2.get("fair"), "issues": s2.get("issues"), "patch": s2.get("patch_suggestion")}})
        else:
            out["gates"].append({"name": f[:-5], "stage2": {"fair": g.get("fair"), "issues": g.get("issues"), "patch": g.get("patch_suggestion")}})
    rd = os.path.join(d, "rollouts")
    for f in sorted(os.listdir(rd)) if os.path.isdir(rd) else []:
        r = _json(os.path.join(rd, f), {})
        turns = r.get("trace")
        if turns is None:                            # rollouts recorded before per-turn traces existed
            turns, by_id = [], {}
            for m in r.get("transcript", [])[2:]:
                if m.get("role") == "assistant":
                    step = {"turn": len(turns) + 1, "reasoning": "", "content": m.get("content") or "", "calls": []}
                    for c in m.get("tool_calls") or []:
                        call = {"tool": c["function"]["name"], "args": c["function"].get("arguments", ""), "result": ""}
                        by_id[c.get("id")] = call
                        step["calls"].append(call)
                    turns.append(step)
                elif m.get("role") == "tool" and m.get("tool_call_id") in by_id:
                    by_id[m["tool_call_id"]]["result"] = m.get("content") or ""
        steps = [{"turn": s.get("turn"), "t": s.get("t"), "reasoning": (s.get("reasoning") or "")[:8000],
                  "content": (s.get("content") or "")[:4000],
                  "calls": [{"tool": c["tool"], "args": pretty_args(c["tool"], c.get("args", "")), "result": (c.get("result") or "")[:4000]}
                            for c in s.get("calls", [])]} for s in turns]
        failed = [c for c in (r.get("grade") or {}).get("checks", []) if not c.get("passed")]
        out["rollouts"].append({"name": f[:-5], "step": r.get("step") or f[:-5].rsplit("_", 1)[0], "idx": r.get("idx"),
                                "stop_reason": r.get("stop_reason"), "label": r.get("label"), "cost_usd": r.get("cost_usd"), "tokens_in": r.get("tokens_in"), "tokens_out": r.get("tokens_out"),
                                "model": r.get("model"), "passed": r.get("passed"), "turns": r.get("turns"), "live": bool(r.get("live")),
                                "seconds": r.get("seconds"), "error": r.get("error"), "failure": (r.get("failure") or "")[:800] if r.get("error") else None,
                                "failed_checks": failed[:10], "steps": steps})
    return out


def pretty_args(tool, raw):
    """Tool-call arguments as readable text: the shell command, or the file path + content."""
    try:
        a = json.loads(raw or "{}")
    except ValueError:
        return (raw or "")[:4000]
    if tool == "bash":
        return str(a.get("command", ""))[:4000]
    if tool == "write_file":
        return f"# {a.get('path', '')}\n{a.get('content', '')}"[:4000]
    return (a.get("summary") or json.dumps(a))[:4000]


def launch(body):
    p = LAUNCH["proc"]
    if p and p.poll() is None:
        return 409, {"error": "a run started from the dashboard is still in progress"}
    tools = {t["id"] for t in tool_options()}
    tool, diff, mode = body.get("tool"), body.get("difficulty", "easy"), body.get("mode", "training")
    if tool not in tools or diff not in ("easy", "medium", "hard") or mode not in ("training", "generation"):
        return 400, {"error": "invalid tool / difficulty / mode"}
    try:
        count, k = max(1, min(int(body.get("count", 1)), 20)), max(1, min(int(body.get("pass_k", 2)), 8))
    except (TypeError, ValueError):
        return 400, {"error": "count and pass_k must be integers"}
    try:
        hist = max(0, min(int(body.get("history_turns", 10)), 200))
    except (TypeError, ValueError):
        return 400, {"error": "history_turns must be an integer"}
    solvers = body.get("solvers", "ladder")
    if solvers not in ("ladder", "screen"):
        return 400, {"error": "invalid solvers option"}
    if not os.environ.get("OPENROUTER_API_KEY"):
        return 400, {"error": "OPENROUTER_API_KEY is not set in the dashboard's environment"}
    cmd = [sys.executable, "-m", "orchestrator.main", "--mode", mode, "--env", ENV_FILE,
           "--set", f"TOOLS={tool}", "--set", f"DIFFICULTY={diff}", "--set", f"MAX_TASKS={count}",
           "--set", "STOP_AFTER_VALID=0", "--set", f"PASS_K={k}", "--set", f"SOLVER_HISTORY_FULL_TURNS={hist}"]
    if solvers == "screen":                          # cheap single-model probe instead of the configured ladder
        cmd += ["--set", "SOLVER_LADDER="]
    if sys.platform == "darwin":
        cmd = ["caffeinate", "-i"] + cmd            # keep the Mac awake for the duration of the run
    os.makedirs(RUNS, exist_ok=True)
    log = os.path.join(RUNS, f"ui_{time.strftime('%Y%m%d-%H%M%S')}.log")
    LAUNCH.update(proc=subprocess.Popen(cmd, cwd=ROOT, stdout=open(log, "w"), stderr=subprocess.STDOUT,
                                        start_new_session=True), log=log, cmd=" ".join(cmd[2:] if cmd[0] == "caffeinate" else cmd), started=time.time())
    return 200, {"ok": True, "log": os.path.relpath(log, ROOT)}


def stop():
    p = LAUNCH["proc"]
    if not p or p.poll() is not None:
        return 200, {"ok": True, "note": "nothing running"}
    os.killpg(p.pid, signal.SIGTERM)
    return 200, {"ok": True}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            with open(os.path.join(os.path.dirname(__file__), "dashboard.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/state":
            return self._send(200, state())
        if u.path == "/api/task":
            if not (SAFE.match(q.get("run", "")) and SAFE.match(q.get("task", ""))):
                return self._send(400, {"error": "bad id"})
            return self._send(200, task_detail(q["run"], q["task"]))
        if u.path == "/api/log":
            try:
                with open(LAUNCH["log"], errors="replace") as f:
                    return self._send(200, {"log": f.read()[-6000:]})
            except (OSError, TypeError):
                return self._send(200, {"log": ""})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.headers.get("Origin") and urlparse(self.headers["Origin"]).hostname not in ("127.0.0.1", "localhost"):
            return self._send(403, {"error": "cross-origin request refused"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if self.path == "/api/launch":
            return self._send(*launch(body))
        if self.path == "/api/stop":
            return self._send(*stop())
        self._send(404, {"error": "not found"})


def main():
    global ENV_FILE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--env", default=ENV_FILE)
    a = ap.parse_args()
    ENV_FILE = a.env
    print(f"EE RLVR dashboard: http://127.0.0.1:{a.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()


if __name__ == "__main__":
    main()
