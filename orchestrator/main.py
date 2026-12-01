"""EE RLVR engine — CLI entrypoint.

  python -m orchestrator.main --mode training   --env configs/local.env   # closed-loop discovery
  python -m orchestrator.main --mode generation --env configs/local.env   # frozen production synthesis
  python -m orchestrator.main --env configs/local.env --smoke             # sandbox / isolation self-test
"""
import argparse, collections, json, os, random, sys, time

from . import prompt_evolver
from .bundle import Bundle
from .config import Cfg
from .gates import stage1, stage2
from .generator import PROMPTS, LeverSelector, TaskGenerator, sample_theta
from .llm import LLM, BudgetExceeded
from .sandbox_client import SandboxPool
from .solver_runner import SOLVER_PROMPT_VERSION, classify, probe
from .telemetry import ArtifactStore, Rollout, Task, Telemetry

# lever credit by outcome (the bandit's reward signal)
REWARD = {"golden": 1.0, "frontier_hard": 0.6, "easy": 0.4, "too_easy": 0.15,
          "unfair_hard": 0.0, "rejected": 0.0}


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def track(ctx, stage, msg="", **kw):
    """Live task status for the dashboard: runs/<run>/tasks/<task>/status.json (rewritten on every step)."""
    st = ctx.get("status")
    if st is None:
        return
    st.update(stage=stage, updated=time.time(), **kw)
    st["events"].append({"t": time.time(), "stage": stage, "msg": msg})
    ctx["store"].write(f"tasks/{st['task_id']}/status.json", st)


def write_run(ctx, **kw):
    ctx["run"].update(kw)
    ctx["store"].write("run.json", ctx["run"])


def read_prompt(name):
    with open(os.path.join(PROMPTS, name)) as f:
        return f.read()


def smoke(pool):
    """Verifies the sandbox contract end to end: claim, tools, tar in/out, exec, egress block, release."""
    t0 = time.time()
    with pool.claim() as sb:
        log(f"claimed {sb.pod} in {time.time() - t0:.2f}s; tools={sb.health()['tools']}")
        sb.push({"rc.cir": "rc smoke\nV1 in 0 DC 0 AC 1\nR1 in out 1k\nC1 out 0 159.155n\n.ac dec 100 10 100k\n"
                 ".print ac vdb(out)\n.meas ac f3db WHEN vdb(out)=-3.0103\n.end\n"}, "w")
        r = sb.exec("ngspice -b rc.cir | grep '^f3db'; id -u", cwd="w")
        log(f"ngspice: {r['stdout'].split()}")
        net = sb.exec("timeout 4 bash -c 'echo > /dev/tcp/1.1.1.1/80' 2>/dev/null && echo OPEN || echo blocked;"
                      "timeout 4 bash -c 'echo > /dev/tcp/10.96.0.1/443' 2>/dev/null && echo OPEN || echo blocked")
        log(f"egress internet/apiserver: {net['stdout'].split()}")
        ok = "f3db" in r["stdout"] and "OPEN" not in net["stdout"] and list(sb.pull("w")) == ["rc.cir"]
    log("SMOKE OK" if ok else "SMOKE FAILED")
    return 0 if ok else 1


def verify(ctx, bundle, task_dir):
    """Stage 1 + Stage 2 with the self-repair loop. Returns (bundle, record)."""
    cfg, gen, store = ctx["cfg"], ctx["gen"], ctx["store"]
    rec = {"repairs": 0, "stage1_first_try": None, "stage1_pass": False, "stage2_fair": None, "history": []}
    while True:
        try:
            ctx["status"]["title"] = bundle.meta.get("title")
        except Exception:
            pass
        track(ctx, "stage1", f"compile / NOP / oracle checks (attempt {rec['repairs']})")
        if not bundle.files:
            s1 = {"ok": False, "checks": [], "feedback": "[STAGE 1 FAILED: structure]\nYour reply contained no "
                  "<<<FILE path>>> ... <<<END>>> blocks. Output the complete bundle in the required format."}
        else:
            s1 = stage1(ctx["pool"], bundle, cfg)
        if rec["stage1_first_try"] is None:
            rec["stage1_first_try"] = s1["ok"]
        rec["stage1_pass"] = s1["ok"]
        feedback, s2 = s1["feedback"], None
        log("    stage1: " + ("PASS" if s1["ok"] else "FAIL " + str([c["name"] for c in s1["checks"] if not c["ok"]])))
        track(ctx, "stage1", "passed" if s1["ok"] else "failed: " + ", ".join(c["name"] for c in s1["checks"] if not c["ok"]),
              stage1=[{"name": c["name"], "ok": c["ok"]} for c in s1["checks"]])
        if s1["ok"]:
            track(ctx, "stage2", "fairness audit (static + LLM judge)")
            s2 = stage2(ctx["llm"], bundle, cfg, ctx["judge_system"], s1["reference_grade"])
            track(ctx, "stage2", "fair" if s2["fair"] else "unfair: " + "; ".join(s2["issues"])[:600],
                  stage2={"fair": s2["fair"], "issues": s2["issues"]})
            rec["stage2_fair"] = s2["fair"]
            feedback = s2["feedback"]
            log("    stage2: " + ("FAIR" if s2["fair"] else f"UNFAIR ({len(s2['issues'])} issues) {s2['issues'][:2]}"))
        rec["history"].append({"attempt": rec["repairs"], "stage1": s1, "stage2": s2})
        store.write(f"{task_dir}/gates/attempt_{rec['repairs']}.json", rec["history"][-1])
        if s1["ok"] and (s2["fair"] or not cfg.STAGE2_BLOCKING):
            rec["reference_grade"] = s1["reference_grade"]
            return bundle, rec
        if rec["repairs"] >= cfg.MAX_REPAIR_RETRIES:
            return bundle, rec
        rec["repairs"] += 1
        log(f"    repair {rec['repairs']}/{cfg.MAX_REPAIR_RETRIES} ...")
        track(ctx, "repair", f"generator repair {rec['repairs']}/{cfg.MAX_REPAIR_RETRIES}", repairs=rec["repairs"])
        if bundle.files:
            bundle, changed, raw = gen.repair(bundle, feedback)
        else:
            bundle, raw = gen.generate(ctx["levers"], ctx["theta"], ctx["tools"])
        store.write(f"{task_dir}/generator_raw/repair_{rec['repairs']}.txt", raw)


def failure_summary(r):
    last = next((m.get("content") for m in reversed(r["transcript"]) if m["role"] == "assistant" and m.get("content")), "")
    return f"rollout {r['idx']} ({r['turns']} turns): {r['failure']}\nsolver's last message: {(last or '')[:700]}"


def process_task(ctx, idx, preset=None, feedback=None):
    """One task through the whole pipeline. `preset` re-checks an existing bundle instead of generating
    one; `feedback` (reviewer notes) is routed through the generator's repair path first."""
    cfg, llm, store, tel, mode = ctx["cfg"], ctx["llm"], ctx["store"], ctx["tel"], ctx["mode"]
    task_id = f"{ctx['run_id']}-t{idx:03d}"
    task_dir = f"tasks/{task_id}"
    cost0 = llm.cost
    ctx["status"] = None
    if preset is None:
        want = cfg.tool_list[idx % len(cfg.tool_list)] if cfg.tool_list else None
        levers = ctx["selector"].pick(ctx["tools"], want)
        theta = sample_theta(ctx["rng"])
        ctx.update(levers=levers, theta=theta)
        lever_ids = [l["id"] for l in levers]
        log(f"task {task_id}: levers={lever_ids} prompt=v{ctx['gen'].version}")
        ctx["status"] = dict(task_id=task_id, run_id=ctx["run_id"], mode=mode, lever_ids=lever_ids,
                             domain=levers[0]["domain"], tools=sorted({t for l in levers for t in l.get("requires", [])}),
                             difficulty=cfg.DIFFICULTY, state="running", repairs=0, started=time.time(), events=[])
        track(ctx, "generate", f"generator {cfg.GENERATOR_MODEL} synthesising bundle")
        bundle, raw = ctx["gen"].generate(levers, theta, ctx["tools"])
        store.write(f"{task_dir}/generator_raw/initial.txt", raw)
    else:
        bundle, lever_ids, theta = preset, preset.meta.get("lever_ids", []), preset.meta.get("parameters", {})
        levers = [l for l in ctx["selector"].catalog if l["id"] in lever_ids]
        ctx.update(levers=levers, theta=theta)
        log(f"task {task_id}: recheck of existing bundle {bundle.sha} levers={lever_ids}")
        ctx["status"] = dict(task_id=task_id, run_id=ctx["run_id"], mode=mode, lever_ids=lever_ids,
                             domain=preset.meta.get("domain"), tools=sorted({t for l in levers for t in l.get("requires", [])}),
                             difficulty=cfg.DIFFICULTY, state="running", repairs=0, started=time.time(), events=[])
        track(ctx, "generate", "recheck of an existing bundle")
        if feedback:
            log("    applying reviewer feedback through the repair path ...")
            bundle, _, raw = ctx["gen"].repair(bundle, "[REVIEWER FEEDBACK]\n" + feedback)
            store.write(f"{task_dir}/generator_raw/reviewer_repair.txt", raw)
    bundle, rec = verify(ctx, bundle, task_dir)
    if bundle.files:
        store.write_bundle(f"{task_dir}/bundle", bundle)

    row = Task(id=task_id, run_id=ctx["run_id"], mode=mode, lever_ids=lever_ids, prompt_version=ctx["gen"].version,
               generator_model=cfg.GENERATOR_MODEL, solver_model=cfg.SOLVER_MODEL, repairs=rec["repairs"],
               stage1_first_try=rec["stage1_first_try"], stage1_pass=rec["stage1_pass"], stage2_fair=rec["stage2_fair"],
               artifact_uri=f"{store.uri}/{task_dir}")
    try:
        row.title, row.domain = bundle.meta.get("title"), bundle.meta.get("domain")
    except Exception:
        row.domain = levers[0]["domain"] if levers else None

    summary = {"task_id": task_id, "lever_ids": lever_ids, "theta": theta, "bundle_sha": bundle.sha if bundle.files else None,
               "repairs": rec["repairs"], "stage1_pass": rec["stage1_pass"], "stage2_fair": rec["stage2_fair"]}
    if not (rec["stage1_pass"] and (rec["stage2_fair"] or not cfg.STAGE2_BLOCKING)):
        row.status = "rejected_stage1" if not rec["stage1_pass"] else "rejected_stage2"
        row.band, row.lever_reward = "rejected", REWARD["rejected"]
    elif mode == "generation":
        # Gate 4 (export integrity): reload the exported artifact from the store and re-verify it
        # deterministically in a fresh sandbox, so what ships is exactly what was validated.
        track(ctx, "gate4", "export re-verification")
        store.write_bundle(f"export/{task_id}", bundle)
        reloaded = Bundle({k: store.fs.open(f"{store.root}/export/{task_id}/{k}", "r").read() for k in bundle.files})
        g4 = stage1(ctx["pool"], reloaded, cfg)
        ok = g4["ok"] and reloaded.sha == bundle.sha
        log(f"    gate4 (export re-verify): {'PASS' if ok else 'FAIL'}")
        row.status = "valid" if ok else "rejected_stage1"
        summary["gate4"] = {"ok": ok, "sha": reloaded.sha}
    else:
        # Stage 3: solver ladder. Cheapest model first; a step only hands the task to the next (more
        # expensive) model if it solved it at most BAND_HI of the time. The last step that ran decides.
        ladder = [dict(s, state="pending") for s in cfg.ladder]
        good, results, last = [], [], None
        for si, step in enumerate(ladder):
            step["state"], c0 = "running", llm.cost
            track(ctx, "probe", f"{step['name']}: {step['k']} rollouts with {step['model']}", ladder=ladder)
            live = lambda r, n=step["name"]: store.write(f"{task_dir}/rollouts/{n}_{r['idx']}.json", dict(r, step=n))
            prior = {}                      # RESUME_FROM=<old run>/tasks/<task>/rollouts: keep finished attempts, continue cut-off ones
            for i in range(step["k"] if cfg.RESUME_FROM else 0):
                f = os.path.join(cfg.RESUME_FROM, f"{step['name']}_{i}.json")
                if os.path.isfile(f):
                    prior[i] = json.load(open(f))
                    if prior[i].get("model") != step["model"]:
                        prior.pop(i)
            results = probe(ctx["pool"], llm, bundle, cfg, ctx["solver_system"], step["model"], step["k"], live, prior)
            for r in results:
                r["step"] = step["name"]
                store.write(f"{task_dir}/rollouts/{step['name']}_{r['idx']}.json", r)
                tel.save(Rollout(task_id=task_id, idx=r["idx"], model=r["model"], passed=r["passed"], reward=r["reward"],
                                 turns=r["turns"], failure=r["failure"]))
            good = [r for r in results if not r.get("error")]
            step["cost_usd"] = round(llm.cost - c0, 4)
            if len(good) < max(1, step["k"] // 2):
                step["state"] = "error"
                break
            rate = sum(r["passed"] for r in good) / len(good)
            more = si + 1 < len(ladder) and (rate <= cfg.BAND_HI or bool(cfg.LADDER_RUN_ALL))
            step.update(state="done", passes=sum(r["passed"] for r in good), k_ok=len(good), pass_rate=rate,
                        band=classify(rate, cfg), advanced=more)
            last = step
            log(f"    {step['name']} ({step['model']}): pass@{len(good)} = {rate:.3f}"
                + (" -> next step" if more else " -> stop"))
            if not more:
                break
        for s_ in ladder:
            if s_["state"] == "pending":
                s_["state"] = "skipped"
        track(ctx, "probe", "ladder finished", ladder=ladder)
        summary["ladder"] = ladder
        row.solver_model = (last or ladder[0])["model"]
        if last is None:
            row.status, row.band, row.lever_reward = "error", None, None
            log(f"    probe: too many rollout errors ({len(results) - len(good)}/{len(results)}): {results[0]['failure']}")
        else:
            rate, band = last["pass_rate"], last["band"]
            modes = collections.Counter(c.get("name", "?") for r in good if r["grade"] and not r["passed"]
                                        for c in r["grade"].get("checks", []) if not c.get("passed"))
            modes.update("no_valid_grade" for r in good if not r["grade"])
            log(f"    decided by {last['name']}: pass@{len(good)} = {rate:.3f} ({band}); failure modes: {dict(modes)}")
            if band == "zero":
                # 0 % pass: is it impossible/underspecified, or genuinely frontier-hard?
                if cfg.CEILING_MODEL:
                    ceil = probe(ctx["pool"], llm, bundle, cfg, ctx["solver_system"], cfg.CEILING_MODEL, 2)
                    summary["ceiling_pass"] = sum(r["passed"] for r in ceil) / len(ceil)
                    for r in ceil:
                        store.write(f"{task_dir}/rollouts/ceiling_{r['idx']}.json", r)
                audit = stage2(llm, bundle, cfg, ctx["judge_system"], rec.get("reference_grade"),
                               trajectories=[failure_summary(r) for r in good])
                store.write(f"{task_dir}/gates/zero_pass_audit.json", audit)
                band = "frontier_hard" if audit["fair"] or summary.get("ceiling_pass", 0) > 0 or not cfg.STAGE2_BLOCKING else "unfair_hard"
                summary["fairness_advisory"] = {"fair": audit["fair"], "issues": audit["issues"][:6]}
                log(f"    zero-pass fairness re-audit: {band} {audit['issues'][:2]}")
            row.pass_rate, row.k, row.band, row.failure_modes = rate, len(good), band, dict(modes)
            row.lever_reward = REWARD[band]
            row.status = "rejected_unfair" if band == "unfair_hard" else "valid"
            summary.update(pass_rate=rate, k=len(good), band=band, failure_modes=dict(modes), decided_by=last["name"])
            if row.status == "valid":
                store.write_bundle(f"export/{task_id}", bundle)
    row.cost_usd = round(llm.cost - cost0, 4)
    summary.update(status=row.status, cost_usd=row.cost_usd)
    store.write(f"{task_dir}/summary.json", summary)
    if row.status == "valid":
        store.write(f"export/{task_id}/task.json", summary)
    status = row.status
    track(ctx, "done", status, state=status, title=row.title, band=row.band, pass_rate=row.pass_rate, k=row.k,
          cost_usd=row.cost_usd, repairs=rec["repairs"], finished=time.time())
    tel.save(row)
    log(f"    => {status} (repairs={rec['repairs']}, cost=${llm.cost - cost0:.3f})")
    return status


def _unique_run_id(mode):
    """Clock-based run id that no other invocation on this machine can share. Two runs started in the same second
    used to get the same id: they wrote into one run folder and each deleted the other's worker pods on exit."""
    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs", ".ids")
    os.makedirs(d, exist_ok=True)
    while True:
        rid = time.strftime("%Y%m%d-%H%M%S") + "-" + mode[:5]
        try:
            os.close(os.open(os.path.join(d, rid), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return rid
        except FileExistsError:
            time.sleep(1.05)


def main(argv=None):
    # TODO: these args could be refactored into a function
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["training", "generation"], default="training")
    ap.add_argument("--env", default="configs/local.env")
    ap.add_argument("--seed", type=int, default=None, help="seed for lever selection / theta sampling")
    ap.add_argument("--smoke", action="store_true", help="sandbox self-test, no LLM calls")
    ap.add_argument("--cleanup", action="store_true", help="delete claimed sandboxes left by crashed runs")
    ap.add_argument("--evolve-now", action="store_true", help="force one meta-prompt evolution step and exit")
    ap.add_argument("--recheck", metavar="BUNDLE_DIR", help="run an existing bundle directory through the gates "
                    "(and the probe in training mode) instead of generating new tasks")
    ap.add_argument("--feedback", help="with --recheck: reviewer notes (text or @file) applied via the repair path first")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override any config key")
    args = ap.parse_args(argv)

    cfg = Cfg.load(args.env, **dict(kv.split("=", 1) for kv in args.set))
    run_id = _unique_run_id(args.mode)
    pool = SandboxPool(cfg, run_id)
    if args.smoke:
        return smoke(pool)
    if args.cleanup:
        log(f"deleted {pool.cleanup(all_runs=True)} claimed sandbox pod(s)")
        return 0

    training = args.mode == "training"
    llm = LLM(cfg)
    tel = Telemetry(cfg, enabled=training)          # generation mode: no history writes
    if args.evolve_now:
        prompt_evolver.evolve(cfg, llm, tel, log)
        return 0
    store = ArtifactStore(cfg, run_id)
    pruned = store.prune_resume_data(cfg.KEEP_RESUME_RUNS - 1)      # -1: this run is about to be added
    if pruned:
        log(f"resume data dropped from {pruned} attempt files of runs older than the last {cfg.KEEP_RESUME_RUNS}")
    rng = random.Random(args.seed)
    with pool.claim() as sb:
        tools = sb.health()["tools"]
    ctx = dict(cfg=cfg, llm=llm, tel=tel, store=store, pool=pool, mode=args.mode, run_id=run_id, rng=rng, tools=tools,
               gen=TaskGenerator(cfg, llm), judge_system=read_prompt("quality_judge_system.md"),
               solver_system=read_prompt("solver_system.md"))
    ctx["run"] = dict(run_id=run_id, mode=args.mode, pid=os.getpid(), started=time.time(), finished=None,
                      generator=cfg.GENERATOR_MODEL, judge=cfg.JUDGE_MODEL, solver=cfg.SOLVER_MODEL,
                      tools=cfg.TOOLS, domains=cfg.DOMAINS, difficulty=cfg.DIFFICULTY, max_tasks=cfg.MAX_TASKS,
                      pass_k=cfg.PASS_K, worker_tools=tools, ladder=cfg.ladder,
                      solver_prompt_version=SOLVER_PROMPT_VERSION,
                      solver_budget=dict(turns=cfg.MAX_SOLVER_TURNS, tokens=cfg.SOLVER_TOKEN_BUDGET,
                                         reply_tokens=cfg.SOLVER_REPLY_MAX_TOKENS))
    write_run(ctx)
    log(f"run {run_id}: mode={args.mode} generator={cfg.GENERATOR_MODEL} judge={cfg.JUDGE_MODEL} "
        f"solvers={[(s['name'], s['model'], s['k']) for s in cfg.ladder]} prompt=v{ctx['gen'].version} artifacts={store.uri}")
    counts = collections.Counter()
    try:
        if args.recheck:
            ctx["selector"] = LeverSelector(cfg, tel.lever_stats(), args.mode, rng)
            files = {os.path.relpath(os.path.join(d, f), args.recheck): open(os.path.join(d, f)).read()
                     for d, _, fs in os.walk(args.recheck) for f in fs if f != "task.json"}
            fb = args.feedback
            if fb and fb.startswith("@"):
                fb = open(fb[1:]).read()
            counts[process_task(ctx, 0, preset=Bundle(files), feedback=fb)] += 1
            return 0
        for i in range(cfg.MAX_TASKS):
            # training: bandit re-reads history each task; generation: weights frozen at start of run
            if training or "selector" not in ctx:
                ctx["selector"] = LeverSelector(cfg, tel.lever_stats(), args.mode, rng)
            try:
                counts[process_task(ctx, i)] += 1
            except BudgetExceeded as e:
                log(f"stopping: {e}")
                break
            if training and prompt_evolver.due(cfg, tel):
                if prompt_evolver.evolve(cfg, llm, tel, log):
                    ctx["gen"] = TaskGenerator(cfg, llm)
            if cfg.STOP_AFTER_VALID and counts["valid"] >= cfg.STOP_AFTER_VALID:
                log(f"stopping: {counts['valid']} validated task(s) (STOP_AFTER_VALID)")
                break
    except Exception as e:
        log(f"run aborted: {type(e).__name__}: {e}")
        st = ctx.get("status")
        if st and st.get("state") == "running":
            track(ctx, "done", f"error: {type(e).__name__}: {e}"[:400], state="error", finished=time.time())
        raise
    finally:
        write_run(ctx, finished=time.time(), counts=dict(counts), cost_usd=round(llm.cost, 4))
        pool.cleanup()
        log(f"done: {dict(counts)}; LLM spend ${llm.cost:.3f} over {llm.calls} calls {({k: round(v, 3) for k, v in llm.by_tag.items()})}")
        if training:
            log(f"lever weights: {LeverSelector(cfg, tel.lever_stats(), args.mode, rng).weights()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
