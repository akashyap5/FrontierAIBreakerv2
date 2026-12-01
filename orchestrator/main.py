"""EE RLVR engine: CLI entry point.

  python -m orchestrator.main --mode training   --env configs/local.env   # closed-loop discovery
  python -m orchestrator.main --mode generation --env configs/local.env   # frozen production synthesis
  python -m orchestrator.main --env configs/local.env --smoke             # sandbox / isolation self-test
"""
import argparse
import collections
import json
import os
import random
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from . import prompt_evolver
from .bundle import Bundle
from .config import Cfg
from .errors import BudgetExceeded
from .gates import stage1, stage2
from .generator import PROMPTS, LeverSelector, TaskGenerator, sample_theta
from .llm import LLM
from .sandbox_client import SandboxPool
from .solver_runner import SOLVER_PROMPT_VERSION, classify, probe
from .telemetry import ArtifactStore, Rollout, Task, Telemetry

TRAINING_MODE = "training"
GENERATION_MODE = "generation"
RUN_ID_MODE_CHARS = 5                     # run ids end in "-train" / "-gener"
RUN_ID_TIME_FORMAT = "%Y%m%d-%H%M%S"
RUN_ID_RETRY_S = 1.05                     # just over a second, so the clock part of the id changes
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_ID_LOCK_DIR = os.path.join(REPO_ROOT, "runs", ".ids")
JUDGE_SYSTEM_PROMPT_FILE = "quality_judge_system.md"
SOLVER_SYSTEM_PROMPT_FILE = "solver_system.md"
RECHECK_SKIPPED_FILE = "task.json"        # export summary next to a bundle; not part of the bundle
FEEDBACK_FROM_FILE_PREFIX = "@"

# Lever credit by outcome band: the lever-selection bandit's reward signal.
LEVER_REWARD_BY_BAND = {"golden": 1.0, "frontier_hard": 0.6, "easy": 0.4, "too_easy": 0.15,
                        "unfair_hard": 0.0, "rejected": 0.0}
ZERO_PASS_BAND = "zero"
CEILING_ROLLOUTS = 2                      # attempts by CEILING_MODEL on a task nobody solved
MIN_LADDER_STEP_ROLLOUTS = 1              # a ladder step needs at least this many (and half its k) error-free attempts
FAILURE_SUMMARY_CHARS = 700               # solver's last message shown to the zero-pass fairness judge
ERROR_STATUS_CHARS = 400
UNFAIR_ISSUES_CHARS = 600
ADVISORY_ISSUES_KEPT = 6
MISSING_BUNDLE_FEEDBACK = ("[STAGE 1 FAILED: structure]\nYour reply contained no <<<FILE path>>> ... <<<END>>> blocks. "
                           "Output the complete bundle in the required format.")

SMOKE_CIRCUIT = ("rc smoke\nV1 in 0 DC 0 AC 1\nR1 in out 1k\nC1 out 0 159.155n\n.ac dec 100 10 100k\n"
                 ".print ac vdb(out)\n.meas ac f3db WHEN vdb(out)=-3.0103\n.end\n")
SMOKE_DIR = "w"
SMOKE_SIMULATE = "ngspice -b rc.cir | grep '^f3db'; id -u"
SMOKE_EGRESS_PROBE = ("timeout 4 bash -c 'echo > /dev/tcp/1.1.1.1/80' 2>/dev/null && echo OPEN || echo blocked;"
                      "timeout 4 bash -c 'echo > /dev/tcp/10.96.0.1/443' 2>/dev/null && echo OPEN || echo blocked")


@dataclass
class RunContext:
    """Everything one invocation shares across its tasks, plus the state of the task in progress."""
    cfg: Any
    llm: LLM
    telemetry: Telemetry
    store: ArtifactStore
    pool: SandboxPool
    mode: str
    run_id: str
    rng: random.Random
    worker_tools: dict
    generator: TaskGenerator
    judge_system_prompt: str
    solver_system_prompt: str
    run_record: dict = field(default_factory=dict)     # runs/<run>/run.json
    selector: Optional[LeverSelector] = None
    task_status: Optional[dict] = None                   # runs/<run>/tasks/<task>/status.json of the current task
    levers: list = field(default_factory=list)           # current task's levers
    theta: dict = field(default_factory=dict)            # current task's sampled parameters

    @property
    def is_training(self):
        return self.mode == TRAINING_MODE


def log(message):
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def update_task_status(run, stage, message="", **fields_to_set):
    """Live task status for the dashboard: runs/<run>/tasks/<task>/status.json, rewritten on every step."""
    status = run.task_status
    if status is None:
        return
    status.update(stage=stage, updated=time.time(), **fields_to_set)
    status["events"].append({"t": time.time(), "stage": stage, "msg": message})
    run.store.write(f"tasks/{status['task_id']}/status.json", status)


def save_run_record(run, **fields_to_set):
    run.run_record.update(fields_to_set)
    run.store.write("run.json", run.run_record)


def read_prompt(file_name):
    with open(os.path.join(PROMPTS, file_name)) as prompt_file:
        return prompt_file.read()


# --- sandbox self-test ---------------------------------------------------------------------------------------------

def smoke(pool):
    """Verify the sandbox contract end to end: claim, tools, tar in/out, exec, egress block, release."""
    claim_started_at = time.time()
    with pool.claim() as sandbox:
        log(f"claimed {sandbox.pod} in {time.time() - claim_started_at:.2f}s; tools={sandbox.health()['tools']}")
        sandbox.push({"rc.cir": SMOKE_CIRCUIT}, SMOKE_DIR)
        simulation = sandbox.exec(SMOKE_SIMULATE, cwd=SMOKE_DIR)
        log(f"ngspice: {simulation['stdout'].split()}")
        egress = sandbox.exec(SMOKE_EGRESS_PROBE)
        log(f"egress internet/apiserver: {egress['stdout'].split()}")
        passed = ("f3db" in simulation["stdout"] and "OPEN" not in egress["stdout"]
                  and list(sandbox.pull(SMOKE_DIR)) == ["rc.cir"])
    log("SMOKE OK" if passed else "SMOKE FAILED")
    return 0 if passed else 1


# --- stage 1 + 2 quality gates with the generator's repair loop ----------------------------------------------------

def run_quality_gates(run, bundle, task_dir):
    """Stage 1 (deterministic checks) and stage 2 (fairness judge), repairing the bundle with the generator until it
    passes or MAX_REPAIR_RETRIES is used up. Returns (bundle, gate_record)."""
    cfg = run.cfg
    gate_record = {"repairs": 0, "stage1_first_try": None, "stage1_pass": False, "stage2_fair": None, "history": []}
    while True:
        _show_bundle_title(run, bundle)
        stage1_result = _run_stage1(run, bundle, gate_record)
        stage2_result = _run_stage2(run, bundle, stage1_result, gate_record) if stage1_result["ok"] else None
        gate_record["history"].append({"attempt": gate_record["repairs"], "stage1": stage1_result,
                                       "stage2": stage2_result})
        run.store.write(f"{task_dir}/gates/attempt_{gate_record['repairs']}.json", gate_record["history"][-1])
        if stage1_result["ok"] and (stage2_result["fair"] or not cfg.STAGE2_BLOCKING):
            gate_record["reference_grade"] = stage1_result["reference_grade"]
            return bundle, gate_record
        if gate_record["repairs"] >= cfg.MAX_REPAIR_RETRIES:
            return bundle, gate_record
        feedback = stage2_result["feedback"] if stage2_result else stage1_result["feedback"]
        bundle = _repair_bundle(run, bundle, feedback, gate_record, task_dir)


def _show_bundle_title(run, bundle):
    try:
        run.task_status["title"] = bundle.meta.get("title")
    except Exception:      # no task_status yet, or a bundle without valid meta.json
        pass


def _run_stage1(run, bundle, gate_record):
    update_task_status(run, "stage1", f"compile / NOP / oracle checks (attempt {gate_record['repairs']})")
    if bundle.files:
        result = stage1(run.pool, bundle, run.cfg)
    else:
        result = {"ok": False, "checks": [], "feedback": MISSING_BUNDLE_FEEDBACK}
    if gate_record["stage1_first_try"] is None:
        gate_record["stage1_first_try"] = result["ok"]
    gate_record["stage1_pass"] = result["ok"]
    failed_checks = [check["name"] for check in result["checks"] if not check["ok"]]
    log("    stage1: " + ("PASS" if result["ok"] else "FAIL " + str(failed_checks)))
    update_task_status(run, "stage1", "passed" if result["ok"] else "failed: " + ", ".join(failed_checks),
                       stage1=[{"name": check["name"], "ok": check["ok"]} for check in result["checks"]])
    return result


def _run_stage2(run, bundle, stage1_result, gate_record):
    update_task_status(run, "stage2", "fairness audit (static + LLM judge)")
    result = stage2(run.llm, bundle, run.cfg, run.judge_system_prompt, stage1_result["reference_grade"])
    verdict = "fair" if result["fair"] else "unfair: " + "; ".join(result["issues"])[:UNFAIR_ISSUES_CHARS]
    update_task_status(run, "stage2", verdict, stage2={"fair": result["fair"], "issues": result["issues"]})
    gate_record["stage2_fair"] = result["fair"]
    log("    stage2: " + ("FAIR" if result["fair"] else f"UNFAIR ({len(result['issues'])} issues) {result['issues'][:2]}"))
    return result


def _repair_bundle(run, bundle, feedback, gate_record, task_dir):
    """Ask the generator to fix the bundle (or to generate it again if its reply had no files)."""
    gate_record["repairs"] += 1
    attempt_label = f"{gate_record['repairs']}/{run.cfg.MAX_REPAIR_RETRIES}"
    log(f"    repair {attempt_label} ...")
    update_task_status(run, "repair", f"generator repair {attempt_label}", repairs=gate_record["repairs"])
    if bundle.files:
        bundle, _, generator_reply = run.generator.repair(bundle, feedback)
    else:
        bundle, generator_reply = run.generator.generate(run.levers, run.theta, run.worker_tools)
    run.store.write(f"{task_dir}/generator_raw/repair_{gate_record['repairs']}.txt", generator_reply)
    return bundle


# --- one task through the whole pipeline ---------------------------------------------------------------------------

def process_task(run, task_index, preset=None, feedback=None):
    """One task through the whole pipeline. `preset` re-checks an existing bundle instead of generating one;
    `feedback` (reviewer notes) is routed through the generator's repair path first. Returns the task's status."""
    task_id = f"{run.run_id}-t{task_index:03d}"
    task_dir = f"tasks/{task_id}"
    spend_at_start_usd = run.llm.run_spend_usd
    run.task_status = None
    if preset is None:
        bundle, lever_ids = _generate_new_bundle(run, task_index, task_id, task_dir)
    else:
        bundle, lever_ids = _load_preset_bundle(run, preset, feedback, task_id, task_dir)
    bundle, gate_record = run_quality_gates(run, bundle, task_dir)
    if bundle.files:
        run.store.write_bundle(f"{task_dir}/bundle", bundle)

    task_row = _new_task_row(run, task_id, task_dir, lever_ids, bundle, gate_record)
    summary = {"task_id": task_id, "lever_ids": lever_ids, "theta": run.theta,
               "bundle_sha": bundle.sha if bundle.files else None, "repairs": gate_record["repairs"],
               "stage1_pass": gate_record["stage1_pass"], "stage2_fair": gate_record["stage2_fair"]}
    if not _passed_quality_gates(run.cfg, gate_record):
        _mark_rejected(task_row, gate_record)
    elif run.mode == GENERATION_MODE:
        _reverify_export(run, task_id, bundle, task_row, summary)
    else:
        _probe_with_solver_ladder(run, task_id, task_dir, bundle, gate_record, task_row, summary)
    return _finish_task(run, task_id, task_dir, task_row, summary, gate_record, spend_at_start_usd)


def _generate_new_bundle(run, task_index, task_id, task_dir):
    cfg = run.cfg
    required_tool = cfg.tool_list[task_index % len(cfg.tool_list)] if cfg.tool_list else None
    run.levers = run.selector.pick(run.worker_tools, required_tool)
    run.theta = sample_theta(run.rng)
    lever_ids = [lever["id"] for lever in run.levers]
    log(f"task {task_id}: levers={lever_ids} prompt=v{run.generator.version}")
    run.task_status = _initial_task_status(run, task_id, lever_ids, run.levers[0]["domain"])
    update_task_status(run, "generate", f"generator {cfg.GENERATOR_MODEL} synthesising bundle")
    bundle, generator_reply = run.generator.generate(run.levers, run.theta, run.worker_tools)
    run.store.write(f"{task_dir}/generator_raw/initial.txt", generator_reply)
    return bundle, lever_ids


def _load_preset_bundle(run, preset, feedback, task_id, task_dir):
    lever_ids = preset.meta.get("lever_ids", [])
    run.levers = [lever for lever in run.selector.catalog if lever["id"] in lever_ids]
    run.theta = preset.meta.get("parameters", {})
    log(f"task {task_id}: recheck of existing bundle {preset.sha} levers={lever_ids}")
    run.task_status = _initial_task_status(run, task_id, lever_ids, preset.meta.get("domain"))
    update_task_status(run, "generate", "recheck of an existing bundle")
    if not feedback:
        return preset, lever_ids
    log("    applying reviewer feedback through the repair path ...")
    bundle, _, generator_reply = run.generator.repair(preset, "[REVIEWER FEEDBACK]\n" + feedback)
    run.store.write(f"{task_dir}/generator_raw/reviewer_repair.txt", generator_reply)
    return bundle, lever_ids


def _initial_task_status(run, task_id, lever_ids, domain):
    required_tools = sorted({tool for lever in run.levers for tool in lever.get("requires", [])})
    return dict(task_id=task_id, run_id=run.run_id, mode=run.mode, lever_ids=lever_ids, domain=domain,
                tools=required_tools, difficulty=run.cfg.DIFFICULTY, state="running", repairs=0, started=time.time(),
                events=[])


def _new_task_row(run, task_id, task_dir, lever_ids, bundle, gate_record):
    """Telemetry row for the task, filled in further as it progresses."""
    cfg = run.cfg
    task_row = Task(id=task_id, run_id=run.run_id, mode=run.mode, lever_ids=lever_ids,
                    prompt_version=run.generator.version, generator_model=cfg.GENERATOR_MODEL,
                    solver_model=cfg.SOLVER_MODEL, repairs=gate_record["repairs"],
                    stage1_first_try=gate_record["stage1_first_try"], stage1_pass=gate_record["stage1_pass"],
                    stage2_fair=gate_record["stage2_fair"], artifact_uri=f"{run.store.uri}/{task_dir}")
    try:
        task_row.title, task_row.domain = bundle.meta.get("title"), bundle.meta.get("domain")
    except Exception:      # bundle without valid meta.json
        task_row.domain = run.levers[0]["domain"] if run.levers else None
    return task_row


def _passed_quality_gates(cfg, gate_record):
    return gate_record["stage1_pass"] and (gate_record["stage2_fair"] or not cfg.STAGE2_BLOCKING)


def _mark_rejected(task_row, gate_record):
    task_row.status = "rejected_stage1" if not gate_record["stage1_pass"] else "rejected_stage2"
    task_row.band, task_row.lever_reward = "rejected", LEVER_REWARD_BY_BAND["rejected"]


def _reverify_export(run, task_id, bundle, task_row, summary):
    """Gate 4 (export integrity): reload the exported artifact from the store and re-verify it deterministically in a
    fresh sandbox, so what ships is exactly what was validated."""
    update_task_status(run, "gate4", "export re-verification")
    run.store.write_bundle(f"export/{task_id}", bundle)
    reloaded = Bundle({path: run.store.fs.open(f"{run.store.root}/export/{task_id}/{path}", "r").read()
                       for path in bundle.files})
    reverified = stage1(run.pool, reloaded, run.cfg)
    passed = reverified["ok"] and reloaded.sha == bundle.sha
    log(f"    gate4 (export re-verify): {'PASS' if passed else 'FAIL'}")
    task_row.status = "valid" if passed else "rejected_stage1"
    summary["gate4"] = {"ok": passed, "sha": reloaded.sha}


def _finish_task(run, task_id, task_dir, task_row, summary, gate_record, spend_at_start_usd):
    """Write the task's summary (and export record if valid), final status and telemetry row."""
    task_row.cost_usd = round(run.llm.run_spend_usd - spend_at_start_usd, 4)
    summary.update(status=task_row.status, cost_usd=task_row.cost_usd)
    run.store.write(f"{task_dir}/summary.json", summary)
    if task_row.status == "valid":
        run.store.write(f"export/{task_id}/task.json", summary)
    update_task_status(run, "done", task_row.status, state=task_row.status, title=task_row.title, band=task_row.band,
                       pass_rate=task_row.pass_rate, k=task_row.k, cost_usd=task_row.cost_usd,
                       repairs=gate_record["repairs"], finished=time.time())
    run.telemetry.save(task_row)
    log(f"    => {task_row.status} (repairs={gate_record['repairs']}, "
        f"cost=${run.llm.run_spend_usd - spend_at_start_usd:.3f})")
    return task_row.status


# --- stage 3: solver ladder ----------------------------------------------------------------------------------------

def _probe_with_solver_ladder(run, task_id, task_dir, bundle, gate_record, task_row, summary):
    """Stage 3. Cheapest model first; a step hands the task to the next (more expensive) model only if it solved it
    at most BAND_HI of the time. The last step that ran decides the task's band."""
    ladder = [dict(step, state="pending") for step in run.cfg.ladder]
    usable_rollouts, rollouts, deciding_step = [], [], None
    for step_index, step in enumerate(ladder):
        rollouts = _run_ladder_step(run, task_id, task_dir, bundle, step, ladder)
        usable_rollouts = [rollout for rollout in rollouts if not rollout.get("error")]
        if not _record_ladder_step(run.cfg, step, step_index, ladder, usable_rollouts):
            break
        deciding_step = step
        if not step["advanced"]:
            break
    for step in ladder:
        if step["state"] == "pending":
            step["state"] = "skipped"
    update_task_status(run, "probe", "ladder finished", ladder=ladder)
    summary["ladder"] = ladder
    task_row.solver_model = (deciding_step or ladder[0])["model"]
    if deciding_step is None:
        task_row.status, task_row.band, task_row.lever_reward = "error", None, None
        log(f"    probe: too many rollout errors ({len(rollouts) - len(usable_rollouts)}/{len(rollouts)}): "
            f"{rollouts[0]['failure']}")
        return
    _decide_band(run, task_id, task_dir, bundle, gate_record, deciding_step, usable_rollouts, task_row, summary)


def _run_ladder_step(run, task_id, task_dir, bundle, step, ladder):
    """All attempts of one ladder step; each finished attempt is saved to rollouts/ and telemetry."""
    step["state"], step_spend_start_usd = "running", run.llm.run_spend_usd
    update_task_status(run, "probe", f"{step['name']}: {step['k']} rollouts with {step['model']}", ladder=ladder)

    def save_live_progress(rollout, step_name=step["name"]):
        run.store.write(f"{task_dir}/rollouts/{step_name}_{rollout['idx']}.json", dict(rollout, step=step_name))

    resumable_attempts = _load_resumable_attempts(run.cfg, step)
    rollouts = probe(run.pool, run.llm, bundle, run.cfg, run.solver_system_prompt, step["model"], step["k"],
                     save_live_progress, resumable_attempts)
    for rollout in rollouts:
        rollout["step"] = step["name"]
        run.store.write(f"{task_dir}/rollouts/{step['name']}_{rollout['idx']}.json", rollout)
        run.telemetry.save(Rollout(task_id=task_id, idx=rollout["idx"], model=rollout["model"],
                                   passed=rollout["passed"], reward=rollout["reward"], turns=rollout["turns"],
                                   failure=rollout["failure"]))
    step["cost_usd"] = round(run.llm.run_spend_usd - step_spend_start_usd, 4)
    return rollouts


def _load_resumable_attempts(cfg, step):
    """RESUME_FROM=<old run>/tasks/<task>/rollouts: attempts of this step saved by an interrupted run (same model
    only), so finished ones are kept and cut-off ones continued. {attempt_index: saved rollout}."""
    if not cfg.RESUME_FROM:
        return {}
    resumable = {}
    for attempt_index in range(step["k"]):
        saved_path = os.path.join(cfg.RESUME_FROM, f"{step['name']}_{attempt_index}.json")
        if not os.path.isfile(saved_path):
            continue
        with open(saved_path) as saved_file:
            saved = json.load(saved_file)
        if saved.get("model") == step["model"]:
            resumable[attempt_index] = saved
    return resumable


def _record_ladder_step(cfg, step, step_index, ladder, usable_rollouts):
    """Fill in the step's pass rate and band. Returns False when too many attempts errored for the step to count."""
    if len(usable_rollouts) < max(MIN_LADDER_STEP_ROLLOUTS, step["k"] // 2):
        step["state"] = "error"
        return False
    passes = sum(rollout["passed"] for rollout in usable_rollouts)
    pass_rate = passes / len(usable_rollouts)
    has_next_step = step_index + 1 < len(ladder)
    advances = has_next_step and (pass_rate <= cfg.BAND_HI or bool(cfg.LADDER_RUN_ALL))
    step.update(state="done", passes=passes, k_ok=len(usable_rollouts), pass_rate=pass_rate,
                band=classify(pass_rate, cfg), advanced=advances)
    log(f"    {step['name']} ({step['model']}): pass@{len(usable_rollouts)} = {pass_rate:.3f}"
        + (" -> next step" if advances else " -> stop"))
    return True


def _decide_band(run, task_id, task_dir, bundle, gate_record, deciding_step, usable_rollouts, task_row, summary):
    """Final band from the deciding step; a zero-pass task is re-audited for fairness first."""
    pass_rate, band = deciding_step["pass_rate"], deciding_step["band"]
    failure_modes = _count_failure_modes(usable_rollouts)
    log(f"    decided by {deciding_step['name']}: pass@{len(usable_rollouts)} = {pass_rate:.3f} ({band}); "
        f"failure modes: {dict(failure_modes)}")
    if band == ZERO_PASS_BAND:
        band = _audit_zero_pass_task(run, task_dir, bundle, gate_record, usable_rollouts, summary)
    task_row.pass_rate, task_row.k, task_row.band = pass_rate, len(usable_rollouts), band
    task_row.failure_modes, task_row.lever_reward = dict(failure_modes), LEVER_REWARD_BY_BAND[band]
    task_row.status = "rejected_unfair" if band == "unfair_hard" else "valid"
    summary.update(pass_rate=pass_rate, k=len(usable_rollouts), band=band, failure_modes=dict(failure_modes),
                   decided_by=deciding_step["name"])
    if task_row.status == "valid":
        run.store.write_bundle(f"export/{task_id}", bundle)


def _count_failure_modes(usable_rollouts):
    """{failed check name: number of failed attempts it failed in}, plus no_valid_grade for ungraded attempts."""
    failure_modes = collections.Counter(
        check.get("name", "?") for rollout in usable_rollouts if rollout["grade"] and not rollout["passed"]
        for check in rollout["grade"].get("checks", []) if not check.get("passed"))
    failure_modes.update("no_valid_grade" for rollout in usable_rollouts if not rollout["grade"])
    return failure_modes


def _audit_zero_pass_task(run, task_dir, bundle, gate_record, usable_rollouts, summary):
    """0 % pass: is the task impossible / underspecified, or genuinely frontier-hard? Optional ceiling-model attempts
    plus a fairness re-audit that sees the failed trajectories. Returns frontier_hard or unfair_hard."""
    cfg = run.cfg
    if cfg.CEILING_MODEL:
        ceiling_rollouts = probe(run.pool, run.llm, bundle, cfg, run.solver_system_prompt, cfg.CEILING_MODEL,
                                 CEILING_ROLLOUTS)
        summary["ceiling_pass"] = sum(rollout["passed"] for rollout in ceiling_rollouts) / len(ceiling_rollouts)
        for rollout in ceiling_rollouts:
            run.store.write(f"{task_dir}/rollouts/ceiling_{rollout['idx']}.json", rollout)
    audit = stage2(run.llm, bundle, cfg, run.judge_system_prompt, gate_record.get("reference_grade"),
                   trajectories=[failure_summary(rollout) for rollout in usable_rollouts])
    run.store.write(f"{task_dir}/gates/zero_pass_audit.json", audit)
    judged_fair = audit["fair"] or summary.get("ceiling_pass", 0) > 0 or not cfg.STAGE2_BLOCKING
    band = "frontier_hard" if judged_fair else "unfair_hard"
    summary["fairness_advisory"] = {"fair": audit["fair"], "issues": audit["issues"][:ADVISORY_ISSUES_KEPT]}
    log(f"    zero-pass fairness re-audit: {band} {audit['issues'][:2]}")
    return band


def failure_summary(rollout):
    """One failed attempt in a few lines, for the zero-pass fairness judge."""
    last_message = next((message.get("content") for message in reversed(rollout["transcript"])
                         if message["role"] == "assistant" and message.get("content")), "")
    return (f"rollout {rollout['idx']} ({rollout['turns']} turns): {rollout['failure']}\n"
            f"solver's last message: {(last_message or '')[:FAILURE_SUMMARY_CHARS]}")


# --- invocation ----------------------------------------------------------------------------------------------------

def unique_run_id(mode):
    """Clock-based run id that no other invocation on this machine can share. Two runs started in the same second
    used to get the same id: they wrote into one run folder and each deleted the other's worker pods on exit."""
    os.makedirs(RUN_ID_LOCK_DIR, exist_ok=True)
    while True:
        run_id = time.strftime(RUN_ID_TIME_FORMAT) + "-" + mode[:RUN_ID_MODE_CHARS]
        try:
            os.close(os.open(os.path.join(RUN_ID_LOCK_DIR, run_id), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return run_id
        except FileExistsError:
            time.sleep(RUN_ID_RETRY_S)


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=[TRAINING_MODE, GENERATION_MODE], default=TRAINING_MODE)
    parser.add_argument("--env", default="configs/local.env")
    parser.add_argument("--seed", type=int, default=None, help="seed for lever selection / theta sampling")
    parser.add_argument("--smoke", action="store_true", help="sandbox self-test, no LLM calls")
    parser.add_argument("--cleanup", action="store_true", help="delete claimed sandboxes left by crashed runs")
    parser.add_argument("--evolve-now", action="store_true", help="force one meta-prompt evolution step and exit")
    parser.add_argument("--recheck", metavar="BUNDLE_DIR", help="run an existing bundle directory through the gates "
                        "(and the probe in training mode) instead of generating new tasks")
    parser.add_argument("--feedback", help="with --recheck: reviewer notes (text or @file) applied via the repair "
                        "path first")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override any config key")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    cfg = Cfg.load(args.env, **dict(assignment.split("=", 1) for assignment in args.set))
    run_id = unique_run_id(args.mode)
    pool = SandboxPool(cfg, run_id)
    if args.smoke:
        return smoke(pool)
    if args.cleanup:
        log(f"deleted {pool.cleanup(all_runs=True)} claimed sandbox pod(s)")
        return 0
    llm = LLM(cfg)
    telemetry = Telemetry(cfg, enabled=args.mode == TRAINING_MODE)     # generation mode: no history writes
    if args.evolve_now:
        prompt_evolver.evolve(cfg, llm, telemetry, log)
        return 0
    run = start_run(cfg, args, run_id, pool, llm, telemetry)
    task_counts = collections.Counter()
    try:
        if args.recheck:
            task_counts[recheck_bundle(run, args.recheck, args.feedback)] += 1
        else:
            run_task_loop(run, task_counts)
    except Exception as e:
        mark_current_task_errored(run, e)
        raise
    finally:
        finish_run(run, task_counts)
    return 0


def start_run(cfg, args, run_id, pool, llm, telemetry):
    """Prepare the artifact store, probe the worker tools, and write the run's run.json."""
    store = ArtifactStore(cfg, run_id)
    pruned_count = store.prune_resume_data(cfg.KEEP_RESUME_RUNS - 1)      # -1: this run is about to be added
    if pruned_count:
        log(f"resume data dropped from {pruned_count} attempt files of runs older than the last {cfg.KEEP_RESUME_RUNS}")
    rng = random.Random(args.seed)
    with pool.claim() as sandbox:
        worker_tools = sandbox.health()["tools"]
    run = RunContext(cfg=cfg, llm=llm, telemetry=telemetry, store=store, pool=pool, mode=args.mode, run_id=run_id,
                     rng=rng, worker_tools=worker_tools, generator=TaskGenerator(cfg, llm),
                     judge_system_prompt=read_prompt(JUDGE_SYSTEM_PROMPT_FILE),
                     solver_system_prompt=read_prompt(SOLVER_SYSTEM_PROMPT_FILE))
    run.run_record = _initial_run_record(run)
    save_run_record(run)
    log(f"run {run_id}: mode={args.mode} generator={cfg.GENERATOR_MODEL} judge={cfg.JUDGE_MODEL} "
        f"solvers={[(step['name'], step['model'], step['k']) for step in cfg.ladder]} "
        f"prompt=v{run.generator.version} artifacts={store.uri}")
    return run


def _initial_run_record(run):
    cfg = run.cfg
    return dict(run_id=run.run_id, mode=run.mode, pid=os.getpid(), started=time.time(), finished=None,
                generator=cfg.GENERATOR_MODEL, judge=cfg.JUDGE_MODEL, solver=cfg.SOLVER_MODEL, tools=cfg.TOOLS,
                domains=cfg.DOMAINS, difficulty=cfg.DIFFICULTY, max_tasks=cfg.MAX_TASKS, pass_k=cfg.PASS_K,
                worker_tools=run.worker_tools, ladder=cfg.ladder, solver_prompt_version=SOLVER_PROMPT_VERSION,
                solver_budget=dict(turns=cfg.MAX_SOLVER_TURNS, tokens=cfg.SOLVER_TOKEN_BUDGET,
                                   reply_tokens=cfg.SOLVER_REPLY_MAX_TOKENS))


def _new_lever_selector(run):
    return LeverSelector(run.cfg, run.telemetry.lever_stats(), run.mode, run.rng)


def recheck_bundle(run, bundle_dir, feedback):
    """--recheck: run an existing bundle directory through the pipeline as task 0. Returns its status."""
    run.selector = _new_lever_selector(run)
    files = {}
    for directory, _, file_names in os.walk(bundle_dir):
        for file_name in file_names:
            if file_name != RECHECK_SKIPPED_FILE:
                with open(os.path.join(directory, file_name)) as bundle_file:
                    files[os.path.relpath(os.path.join(directory, file_name), bundle_dir)] = bundle_file.read()
    if feedback and feedback.startswith(FEEDBACK_FROM_FILE_PREFIX):
        with open(feedback[len(FEEDBACK_FROM_FILE_PREFIX):]) as feedback_file:
            feedback = feedback_file.read()
    return process_task(run, 0, preset=Bundle(files), feedback=feedback)


def run_task_loop(run, task_counts):
    """Generate and process up to MAX_TASKS tasks, stopping early on the spend cap or STOP_AFTER_VALID."""
    cfg = run.cfg
    for task_index in range(cfg.MAX_TASKS):
        # training: the bandit re-reads history before each task; generation: weights frozen at the start of the run
        if run.is_training or run.selector is None:
            run.selector = _new_lever_selector(run)
        try:
            task_counts[process_task(run, task_index)] += 1
        except BudgetExceeded as e:
            log(f"stopping: {e}")
            break
        if run.is_training and prompt_evolver.due(cfg, run.telemetry):
            if prompt_evolver.evolve(cfg, run.llm, run.telemetry, log):
                run.generator = TaskGenerator(cfg, run.llm)
        if cfg.STOP_AFTER_VALID and task_counts["valid"] >= cfg.STOP_AFTER_VALID:
            log(f"stopping: {task_counts['valid']} validated task(s) (STOP_AFTER_VALID)")
            break


def mark_current_task_errored(run, error):
    log(f"run aborted: {type(error).__name__}: {error}")
    if run.task_status and run.task_status.get("state") == "running":
        update_task_status(run, "done", f"error: {type(error).__name__}: {error}"[:ERROR_STATUS_CHARS],
                           state="error", finished=time.time())


def finish_run(run, task_counts):
    """Record the run's end, release leftover pods, and log spend (and lever weights in training)."""
    llm = run.llm
    save_run_record(run, finished=time.time(), counts=dict(task_counts), cost_usd=round(llm.run_spend_usd, 4))
    run.pool.cleanup()
    spend_by_purpose = {purpose: round(spend_usd, 3) for purpose, spend_usd in llm.spend_usd_by_purpose.items()}
    log(f"done: {dict(task_counts)}; LLM spend ${llm.run_spend_usd:.3f} over {llm.successful_call_count} calls "
        f"{spend_by_purpose}")
    if run.is_training:
        log(f"lever weights: {_new_lever_selector(run).weights()}")


if __name__ == "__main__":
    sys.exit(main())
