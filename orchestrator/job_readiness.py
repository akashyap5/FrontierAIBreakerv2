"""Whether this machine has everything the review jobs need: Ergo in Docker, grading pods, R2 and the Claude login.

  .venv/bin/python -m orchestrator.job_readiness

The dashboard also prints this when it starts the website, so a missing piece shows up on a new machine before a
re-author job has spent money. It only looks: nothing is started, and keys are checked for being set, never shown.
"""
import json
import os
import subprocess

from kubernetes import client, config

from orchestrator.config import Cfg
from orchestrator.diagnose import find_claude_binary, subscription_env
from orchestrator.errors import DiagnoseError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PROJECT_ROOT = os.path.expanduser("~/ee-rlvr-project")    # the solver script and its leak watchdog assume it
CLUSTER_ENV_PATH = os.path.join(PROJECT_ROOT, "configs", "local.env")   # the file the grading scripts read
REQUIRED_KEYS = ("AWS_BEARER_TOKEN_BEDROCK", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
ERGO_IMAGE = "ee-pi:trial"                                         # the image run_pi.sh starts
DOCKER_DESKTOP_BIN_DIR = os.path.expanduser("~/.docker/bin")       # Docker Desktop on macOS, not on PATH
WORKER_POD_SELECTOR = "app=ee-worker"
COMMAND_TIMEOUT_S = 30
CLUSTER_TIMEOUT_S = 10


def missing_pieces():
    """One plain sentence per thing the review jobs need and this machine lacks; empty when they can all run."""
    checks = (project_folder_problem, keys_problem, ergo_image_problem, cluster_problem, claude_login_problem)
    return [problem for problem in (check() for check in checks) if problem]


def project_folder_problem():
    """The solver script finds the repo at one fixed place."""
    if os.path.realpath(PROJECT_ROOT) != os.path.realpath(EXPECTED_PROJECT_ROOT):
        return "the project folder has to be ~/ee-rlvr-project (the Opus rerun looks for it there)"


def keys_problem():
    """Ergo runs on the Bedrock key; bundles and hand-ins come from R2."""
    missing = [name for name in REQUIRED_KEYS if not os.environ.get(name)]
    if missing:
        return "not set in the shell that started the dashboard: " + ", ".join(missing)


def ergo_image_problem():
    """Ergo runs in a local Docker image that is built by hand once per machine."""
    path = os.pathsep.join([os.environ.get("PATH", ""), DOCKER_DESKTOP_BIN_DIR])
    try:
        found = subprocess.run(["docker", "image", "inspect", ERGO_IMAGE], env={**os.environ, "PATH": path},
                               capture_output=True, text=True, timeout=COMMAND_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return "Docker is not installed or not answering (Ergo runs in it)"
    if found.returncode:
        return f"Docker is not running, or its image {ERGO_IMAGE} is not built (breaker_loop/rounds/pi_trial/image)"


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
        return f"no worker pods in the cluster {cfg.KUBE_CONTEXT}: deploy them (make image, make deploy)"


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


if __name__ == "__main__":
    print_report()
