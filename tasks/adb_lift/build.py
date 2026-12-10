"""Lift one Analog Design Bench task into a bundle, unchanged apart from file paths.

  python3 tasks/adb_lift/build.py <task_id>        # -> tasks/adb_lift/bundle_<task_id>/   (not committed)

Source: https://github.com/Arcadia-1/analog-design-bench (paper arXiv:2609.33356), cloned to
third_party/analog-design-bench-dl/analog-design-bench. The SKY130 "continuous" model library and the netlist
checker come from the benchmark's own tool image (ghcr.io/arcadia-1/analog-arena-sky130-tools), copied to
third_party/analog-design-bench-dl/image. Licences: software Apache-2.0; benchmark content CC BY-NC 4.0, with the
request that benchmark data never appear in training corpora (canary GUID in the benchmark's README). For that
reason neither the clone nor the generated bundles are committed, and these bundles are for evaluation only.

What the solver gets: the benchmark's instruction, starter circuit and public development benches, the model
library and the netlist checker. Only absolute paths are rewritten (/app, /opt/sky130, /opt/analog-arena) to where
the files sit in our pods. The grade is the benchmark's own verifier (tests/verify.py with its held-out benches),
run in a grading pod on the submitted circuit file only; `passed` means all of its checks pass.
"""
import json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DL = os.path.join(HERE, "..", "..", "third_party", "analog-design-bench-dl")
TASK = sys.argv[1]
SRC = os.path.join(DL, "analog-design-bench", "tasks", TASK)
IMG = os.path.join(DL, "image")
OUT = os.path.join(HERE, f"bundle_{TASK}")
WS = "/sandbox/workspace"                                    # where the solver's files sit in a worker pod
rd = lambda *p: open(os.path.join(*p), errors="replace").read()


def to_pod(text):
    """Rewrite the benchmark's absolute paths to the solver's workspace."""
    text = text.replace("`/opt/analog-arena/check_circuit.py ", f"`python3 {WS}/analog-arena/check_circuit.py ")
    return (text.replace("/opt/sky130/continuous", WS + "/sky130/continuous").replace("/opt/analog-arena", WS + "/analog-arena")
            .replace("/app/", WS + "/").replace("`/app`", f"`{WS}`"))


GRADER = '''import json, os, shutil, subprocess, sys, tempfile
import eelib

HERE = os.path.dirname(os.path.abspath(__file__))
ORA = os.path.join(HERE, "oracle")
DELIVERABLE, ALLOW = @DELIVERABLE@, @ALLOW@


def main(g):
    src = os.path.join(os.path.abspath(sys.argv[1]), DELIVERABLE)
    if not g.require("file_exists", os.path.isfile(src) and os.path.getsize(src) > 0, DELIVERABLE + " missing or empty"):
        return
    work = tempfile.mkdtemp(prefix="adb_")
    try:
        circuit = os.path.join(work, "app", DELIVERABLE)
        os.makedirs(os.path.dirname(circuit))
        shutil.copy(src, circuit)                           # only the deliverable is taken from the submission
        env = dict(os.environ, SKY130_PDK_SUBCIRCUITS=os.path.join(ORA, "analog-arena", "sky130_pdk_subcircuits.txt"))
        r = subprocess.run([sys.executable, os.path.join(ORA, "analog-arena", "check_circuit.py"), circuit, "--allow-ideal"] + ALLOW,
                           capture_output=True, text=True, env=env, timeout=60)
        if not g.require("netlist_check", r.returncode == 0, "" if r.returncode == 0 else (r.stdout + r.stderr)[-450:].replace(work, "")):
            return
        tests = os.path.join(work, "tests")
        shutil.copytree(os.path.join(ORA, "tests"), tests)
        logs = os.path.join(work, "logs")
        for d, _, fs in os.walk(tests):                     # the verifier and its benches, unchanged apart from paths
            for f in fs:
                p = os.path.join(d, f)
                t = open(p).read()
                t = (t.replace("/opt/sky130/continuous", os.path.join(ORA, "sky130", "continuous"))
                      .replace("/app/" + DELIVERABLE, circuit).replace("/logs/verifier", logs)
                      .replace("/app/analog_arena_tests", tests))
                open(p, "w").write(t)
        r = subprocess.run([sys.executable, os.path.join(tests, "verify.py")], cwd=tests, capture_output=True, text=True, timeout=@TIMEOUT@)
        rep, ctrf = os.path.join(logs, "reward.json"), os.path.join(logs, "new-ctrf.json")
        ran = os.path.isfile(rep) and os.path.isfile(ctrf)
        if not g.require("verifier_ran", ran, "" if ran else (r.stdout + r.stderr)[-450:].replace(work, "")):
            return
        reward = json.load(open(rep))
        for t in json.load(open(ctrf))["results"]["tests"]:
            g.require(t["name"], t["status"] == "passed", t["message"])
        g.count("benchmark_tests_failed", int(reward["tests_total"]) - int(reward["tests_passed"]), max=0)
        passed = all(c["passed"] for c in g.checks) and reward["tests_passed"] == reward["tests_total"]
        print(json.dumps({"passed": passed, "reward": 1.0 if passed else min(float(reward["partial"]), 0.99), "checks": g.checks, "margins": {},
                          "errors": g.errors, "benchmark_reward": reward}))
        sys.stdout.flush()
        sys.exit(0)
    finally:
        shutil.rmtree(work, ignore_errors=True)


eelib.guard(main)
'''

NOTES = f"""

## Sandbox notes (added for this environment; the text above is the benchmark's, unchanged apart from paths)
- Your working directory is `{WS}`. The benchmark's `/app` is this directory, its model library is in
  `{WS}/sky130/continuous/` and its helper files are in `{WS}/analog-arena/`.
- Installed: ngspice and Python 3 (numpy, scipy). There is no network access.
- The model library has the sections `tt`, `ff`, `ss`, `fs`, `sf`; a development bench can be pointed at another
  corner, supply or temperature by editing a copy of it.
- The result is scored by the benchmark's own verifier on the full matrix described above.
"""


def main():
    toml = rd(SRC, "task.toml")
    deliverable = re.search(r'artifacts = \["/app/([^"]+)"\]', toml).group(1)
    allow = re.search(r"checker_allow_ideal = \[([^\]]*)\]", toml)
    allow = re.findall(r'"([^"]+)"', allow.group(1)) if allow else []
    files = {"task_prompt.md": to_pod(rd(SRC, "instruction.md")).rstrip() + NOTES,
             "oracle_grade.py": GRADER.replace("@DELIVERABLE@", repr(deliverable)).replace("@ALLOW@", repr(allow)).replace("@TIMEOUT@", "1500")}
    starter = os.path.join(SRC, "environment", "starter")
    for d, _, fs in os.walk(starter):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), starter)
            files["workspace/" + rel] = to_pod(rd(d, f))
    for d, _, fs in os.walk(os.path.join(SRC, "tests")):
        for f in fs:
            if f.endswith((".py", ".spi", ".spice", ".cir", ".json", ".txt", ".csv", ".inc")):
                files["oracle/tests/" + os.path.relpath(os.path.join(d, f), os.path.join(SRC, "tests"))] = rd(d, f)
    for f in sorted(os.listdir(os.path.join(IMG, "sky130", "continuous"))):
        files["workspace/sky130/continuous/" + f] = files["oracle/sky130/continuous/" + f] = rd(IMG, "sky130", "continuous", f)
    for f in sorted(os.listdir(os.path.join(IMG, "analog-arena"))):
        files["workspace/analog-arena/" + f] = files["oracle/analog-arena/" + f] = rd(IMG, "analog-arena", f)
    files["reference_solution/" + deliverable] = rd(SRC, "solution", deliverable)
    files["trivial_baselines/starter_unchanged/" + deliverable] = files["workspace/" + deliverable]
    desc = re.search(r'description = "([^"]*)"', toml).group(1)
    files["meta.json"] = json.dumps({
        "title": f"Analog Design Bench: {desc[:110]}", "domain": "analog_spice", "lever_ids": ["adb_lift"],
        "summary": "An Analog Design Bench task lifted unchanged apart from file paths: transistor-level SKY130 design from a "
                   "written specification, scored by the benchmark's own ngspice verifier on its full published matrix.",
        "sanity_cmd": f"test -s {deliverable}",
        "submission_files": [deliverable], "fairness": "external_benchmark",
        "parameters": {"benchmark": "Analog Design Bench (github.com/Arcadia-1/analog-design-bench, commit 972f7cd, arXiv:2609.33356)",
                       "task": TASK, "licence": "benchmark content CC BY-NC 4.0, evaluation only, not for training corpora",
                       "tool_image": "ghcr.io/arcadia-1/analog-arena-sky130-tools@sha256:668783dd8cbc..."},
    }, indent=2) + "\n"
    shutil.rmtree(OUT, ignore_errors=True)
    for rel, text in files.items():
        p = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    print(f"{OUT}: {len(files)} files, {sum(len(v) for v in files.values()) // 1000} kB, deliverable {deliverable}, ideal elements {allow}")


if __name__ == "__main__":
    main()
