"""What this machine has and lacks: R2, the Claude login, grading pods, the solver CLIs and Ergo in Docker.

  make check        one line per feature, with what is missing for it and how to get it

The dashboard prints the part about review jobs when it starts the website, so a missing piece shows up on a new
machine before a re-author job has spent money. It only looks: nothing is started, and keys are checked for being set,
never shown.
"""
import functools
import json
import os
import shutil
import subprocess

from kubernetes import client, config

from orchestrator.config import Cfg
from orchestrator.diagnose import find_claude_binary, subscription_env
from orchestrator.errors import DiagnoseError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PROJECT_ROOT = os.path.expanduser("~/ee-rlvr-project")    # the solver script and its leak watchdog assume it
CLUSTER_ENV_PATH = os.path.join(PROJECT_ROOT, "configs", "local.env")   # the file the grading scripts read
R2_KEYS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
ERGO_KEYS = ("AWS_BEARER_TOKEN_BEDROCK",)
ERGO_IMAGE = "ee-pi:trial"                                         # the image run_pi.sh starts
WORKER_IMAGE = "ee-worker:build"                                   # what `make image` builds; board renders run in it
CODEX_IN_CHATGPT_APP = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
DOCKER_DESKTOP_BIN_DIR = os.path.expanduser("~/.docker/bin")       # Docker Desktop on macOS, not on PATH
WORKER_POD_SELECTOR = "app=ee-worker"
COMMAND_TIMEOUT_S = 30
CLUSTER_TIMEOUT_S = 10


def missing_pieces():
    """One plain sentence per thing the review jobs need and this machine lacks; empty when they can all run."""
    return problems_of((project_folder_problem, r2_keys_problem, ergo_keys_problem, ergo_image_problem, cluster_problem, claude_login_problem))


def features():
    """(what a person wants to do, the checks it needs), from what a new machine can do first to what needs the most."""
    return (("See runs, boards and reviews", (r2_keys_problem,)),
            ("Explain failure, Claude's analysis and chat", (claude_login_problem,)),
            ("Grade boards and draw them", (worker_image_problem, cluster_problem)),
            ("Run Claude as a solver", (project_folder_problem, cluster_problem, claude_login_problem)),
            ("Run Astra as a solver", (cluster_problem, codex_problem)),
            ("Run Neon as a solver", (project_folder_problem, cluster_problem, agy_problem)),
            ("Re-author a task with Ergo", (r2_keys_problem, ergo_keys_problem, ergo_image_problem, cluster_problem)))


def problems_of(checks):
    """What the checks that fail say."""
    return [problem for problem in (check() for check in checks) if problem]


def project_folder_problem():
    """The solver script finds the repo at one fixed place."""
    if os.path.realpath(PROJECT_ROOT) != os.path.realpath(EXPECTED_PROJECT_ROOT):
        return "the project folder has to be ~/ee-rlvr-project (the Opus rerun looks for it there)"


def unset_keys_problem(names):
    """Which of these keys this shell lacks."""
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        return "not set in this shell: " + ", ".join(missing)


def r2_keys_problem():
    """Runs, bundles and hand-ins come from R2."""
    return unset_keys_problem(R2_KEYS)


def ergo_keys_problem():
    """Ergo runs on the Bedrock key."""
    return unset_keys_problem(ERGO_KEYS)


def worker_image_problem():
    """Board pictures are drawn with the KiCad of the worker image."""
    return image_problem(WORKER_IMAGE, "make image")


def ergo_image_problem():
    """Ergo runs in a local Docker image that is built once per machine."""
    return image_problem(ERGO_IMAGE, "make ergo-image")


@functools.lru_cache(maxsize=None)
def image_problem(image, build_command):
    """Whether Docker has a local image."""
    path = os.pathsep.join([os.environ.get("PATH", ""), DOCKER_DESKTOP_BIN_DIR])
    try:
        found = subprocess.run(["docker", "image", "inspect", image], env={**os.environ, "PATH": path},
                               capture_output=True, text=True, timeout=COMMAND_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return "Docker is not installed or not answering"
    if found.returncode:
        return f"Docker is not running, or its image {image} is not built ({build_command})"


@functools.lru_cache(maxsize=None)
def cluster_problem():
    """Regrades and the solver's workspace run in the cluster's worker pods."""
    cfg = Cfg.load(CLUSTER_ENV_PATH)
    try:
        core_api = client.CoreV1Api(config.new_client_from_config(context=cfg.KUBE_CONTEXT))
        pods = core_api.list_namespaced_pod(cfg.K8S_NAMESPACE, label_selector=WORKER_POD_SELECTOR,
                                            _request_timeout=CLUSTER_TIMEOUT_S).items
    except Exception as e:   # no config, unknown context, refused, timed out: the jobs cannot grade in any of them
        return f"the Kubernetes cluster {cfg.KUBE_CONTEXT} does not answer ({type(e).__name__})"
    if not pods:
        return f"no worker pods in the cluster {cfg.KUBE_CONTEXT}: deploy them (make image deploy)"


def codex_problem():
    """Astra runs through the Codex CLI."""
    if not (os.path.exists(CODEX_IN_CHATGPT_APP) or shutil.which("codex")):
        return "the Codex CLI is not installed (in the ChatGPT app or on PATH)"


def agy_problem():
    """Neon runs through Google's agy CLI."""
    if not shutil.which("agy"):
        return "the agy CLI is not on PATH"


@functools.lru_cache(maxsize=None)
def claude_login_problem():
    """The analysis, the chats and the Opus rerun use this machine's Claude Code login."""
    try:
        reply = subprocess.run([find_claude_binary(), "auth", "status", "--json"], env=subscription_env(),
                               capture_output=True, text=True, timeout=COMMAND_TIMEOUT_S)
        is_logged_in = json.loads(reply.stdout).get("loggedIn")
    except DiagnoseError as e:
        return str(e)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "Claude Code did not report its login"
    if not is_logged_in:
        return "Claude Code is not signed in on this machine"


def print_report():
    """Say that the review jobs can run here, or list what is missing."""
    problems = missing_pieces()
    print("Review jobs: ready" if not problems else "Review jobs cannot fully run on this machine yet:", flush=True)
    for problem in problems:
        print("  - " + problem, flush=True)


def print_features():
    """One line per feature: ready, or what it still needs."""
    for name, checks in features():
        problems = problems_of(checks)
        print(f"{'ready  ' if not problems else 'MISSING'}  {name}")
        for problem in problems:
            print(f"           - {problem}")


if __name__ == "__main__":
    print_features()
