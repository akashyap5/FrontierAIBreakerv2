"""Rebuild Ergo's round-1 workspace on a pod up to turn 109, then run the gold grade it launched at turn 110
in the foreground while sampling the container's memory, to see whether that grade alone exceeds the 3 GB limit."""
import glob, json, sys, threading, time
sys.path.insert(0, ".")
from orchestrator.config import Cfg
from orchestrator.sandbox_client import SandboxPool
from orchestrator.solver_runner import run_tool
sys.path.insert(0, "scripts"); from regrade import load_bundle

RUN = "20261209-231630-train"
LAST_REPLAYED_TURN = 109
SKIP_PREFIX = "sleep "     # status checks only; background jobs are waited for instead

cfg = Cfg.load("configs/local.env")
record = json.load(open(glob.glob(f"runs/{RUN}/tasks/*/rollouts/ergo*.json")[0]))
bundle = load_bundle("tasks/_ergo_night/jetson_brk_r1/bundle")
pool = SandboxPool(cfg, "brk-mem-replay")
with pool.claim() as sandbox:
    sandbox.push(bundle.workspace, "workspace")
    for turn in record["trace"]:
        if turn["turn"] > LAST_REPLAYED_TURN:
            break
        for call in turn.get("calls", []):
            args = json.loads(call.get("args") or "{}")
            command = args.get("command", "")
            if call["tool"] not in ("bash", "write_file") or command.lstrip().startswith(SKIP_PREFIX):
                continue
            if "nohup" in command:
                args["command"] = command.rstrip() + "\nwait"     # finish the background job before the next step
            run_tool(sandbox, call["tool"], args, cfg)
        print("replayed turn", turn["turn"], flush=True)
    print("baseline cgroup bytes:", sandbox.exec("cat /sys/fs/cgroup/memory.current")["stdout"].strip(), flush=True)
    grade = ("cd /sandbox/workspace && ls /sandbox/scratch/out1/gold /sandbox/scratch/out1/starter; "
             "(while true; do cat /sys/fs/cgroup/memory.current >> /sandbox/scratch/mem.log; sleep 1; done) & "
             "python3 pcb_task/oracle_src/oracle_grade.py --board /sandbox/scratch/out1/gold/jetson-orin-baseboard.kicad_pcb "
             "--starter /sandbox/scratch/out1/starter/jetson-orin-baseboard.kicad_pcb --work /sandbox/scratch/probe "
             "--json /sandbox/scratch/probe.json > /sandbox/scratch/probe.log 2>&1; echo grade_exit=$?; kill %1; "
             "sort -n /sandbox/scratch/mem.log | tail -1; tail -c 600 /sandbox/scratch/probe.json; grep -v Debug /sandbox/scratch/probe.log | tail -25")
    try:
        result = sandbox.exec(grade, timeout=880)
        print(result["stdout"][-1500:], result["stderr"][-300:], flush=True)
    except Exception as e:
        print("POD LOST DURING GRADE:", str(e)[:300], flush=True)
