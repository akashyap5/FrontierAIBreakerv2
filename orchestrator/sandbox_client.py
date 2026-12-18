"""Sandbox lifecycle over Kubernetes-native primitives only.

SandboxPool.claim() -> atomically take a Ready pod from the warm pool (relabel pool=warm -> pool=claimed)
Sandbox             -> push / pull files and exec commands against the in-pod HTTP daemon via the API-server proxy
Sandbox.release()   -> delete the pod (sandboxes are single-use)

Nothing here touches the host filesystem of the node or uses `docker exec`; the same code runs against
Docker Desktop and a cloud cluster: only KUBE_CONTEXT / K8S_NAMESPACE differ.
"""
import io
import tarfile
import threading
import time
import uuid

import requests
from kubernetes import client, config
from kubernetes.client.rest import ApiException

SANDBOX_DAEMON_PORT = 8080
MAX_TAR_FILE_BYTES = 200_000_000         # real boards run to tens of MB (Jetson Orin 36 MB, Jetson AGX Thor 86 MB); a pull skips larger files
TAR_FILE_MODE = 0o644

HTTP_OK = 200
HTTP_NOT_FOUND = 404
HTTP_CONFLICT = 409                      # another claimer changed the pod first (optimistic-lock miss)
PROXY_HICCUP_STATUSES = (502, 503, 504)
HTTP_SERVICE_UNAVAILABLE = 503
POD_RESTARTING_TEXT = "connection refused"

REQUEST_TIMEOUT_S = 60
MAX_REQUEST_ATTEMPTS = 40                # bounded in practice by POD_RESTART_WAIT_S
POD_RESTART_WAIT_S = 90                  # how long to wait for a restarting pod container
POD_RESTART_MAX_SLEEP_S = 10
SHORT_RETRY_ATTEMPTS = 3                 # proxy hiccups and connection errors get this many quick retries
SHORT_RETRY_STEP_S = 0.5                 # sleeps 0.5, 1.0, 1.5 s
EXEC_TIMEOUT_MARGIN_S = 30               # HTTP timeout = command timeout + this, so the daemon reports the timeout
ERROR_TEXT_CHARS = 300

CLAIM_POLL_S = 0.4
CLAIM_ID_CHARS = 8
WORKER_LABEL = "app=ee-worker"
WARM_POOL_LABEL = "pool=warm"
CLAIMED_POOL_LABEL = "pool=claimed"
POD_READY_CONDITION = "Ready"
POD_RUNNING_PHASE = "Running"
DELETE_NOW = 0                           # grace period in seconds


def make_tar(files):
    """{relative_path: str|bytes} -> tar.gz bytes."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, data in sorted(files.items()):
            content = data.encode() if isinstance(data, str) else data
            entry = tarfile.TarInfo(path)
            entry.size, entry.mode, entry.mtime = len(content), TAR_FILE_MODE, 0
            archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


def read_tar(blob, max_file=MAX_TAR_FILE_BYTES):
    """tar.gz bytes -> {relative_path: str} (regular files only; oversized or binary files skipped)."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        for member in archive.getmembers():
            if not (member.isfile() and member.size <= max_file):
                continue
            path = member.name[2:] if member.name.startswith("./") else member.name
            try:
                files[path] = archive.extractfile(member).read().decode("utf-8")
            except UnicodeDecodeError:
                pass
    return files


class SandboxError(RuntimeError):
    """A sandbox request failed for good (after retries), or no warm sandbox could be claimed."""


class Sandbox:
    """One claimed worker pod. Files and commands go to its HTTP daemon through the Kubernetes API proxy."""

    def __init__(self, pool, pod):
        self.pool, self.pod = pool, pod

    def health(self):
        """{"tools": {...}, ...} as reported by the pod's daemon."""
        return self._request("GET", "/health").json()

    def push(self, files, dest=""):
        """Upload {relative_path: content} into directory `dest` of the pod's workspace."""
        self._request("POST", "/upload", params={"dir": dest}, data=make_tar(files),
                      headers={"Content-Type": "application/gzip"})

    def pull(self, src=""):
        """{relative_path: text} of the files under directory `src` of the pod's workspace."""
        return read_tar(self._request("GET", "/download", params={"dir": src}).content)

    def exec(self, cmd, cwd="", timeout=REQUEST_TIMEOUT_S):
        """Run a shell command in the pod -> {"exit_code", "stdout", "stderr", "timed_out", "seconds"}."""
        return self._request("POST", "/exec", json={"cmd": cmd, "cwd": cwd, "timeout": timeout},
                             timeout=timeout + EXEC_TIMEOUT_MARGIN_S).json()

    def release(self):
        self.pool.release(self.pod)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.release()

    def _proxy_url(self, path):
        return (f"{self.pool.host}/api/v1/namespaces/{self.pool.namespace}/pods/"
                f"{self.pod}:{SANDBOX_DAEMON_PORT}/proxy{path}")

    def _request(self, method, path, timeout=REQUEST_TIMEOUT_S, **request_options):
        """HTTP request to the pod's daemon, retrying only failures where the request never reached the pod."""
        last_failure, first_try_at = None, time.time()
        for attempt in range(MAX_REQUEST_ATTEMPTS):
            try:
                response = self.pool.http(method, self._proxy_url(path), timeout=timeout, **request_options)
            except requests.ConnectionError as e:
                last_failure = str(e)
                if attempt >= SHORT_RETRY_ATTEMPTS:
                    break
                time.sleep(SHORT_RETRY_STEP_S * (attempt + 1))
                continue
            retry_wait_s = _retry_wait_s(response, attempt, time.time() - first_try_at)
            if retry_wait_s is None:
                return _ok_or_raise(response, method, path)
            last_failure = _describe_retried_status(response)
            time.sleep(retry_wait_s)
        raise SandboxError(f"{method} {path} failed: {last_failure}")


def _retry_wait_s(response, attempt, waited_s):
    """Seconds to wait before retrying this response, or None if it is final.
    503 'connection refused': the API proxy could not reach the pod (its container restarting, e.g. after a readiness
    probe timed out under host load), so the request never ran and retrying is safe for up to POD_RESTART_WAIT_S.
    Other 502/503/504: a proxy hiccup while the pod settles; retried a few times."""
    if _is_pod_restarting(response) and waited_s < POD_RESTART_WAIT_S:
        return min(POD_RESTART_MAX_SLEEP_S, 1 + attempt)
    if response.status_code in PROXY_HICCUP_STATUSES and attempt < SHORT_RETRY_ATTEMPTS:
        return SHORT_RETRY_STEP_S * (attempt + 1)
    return None


def _is_pod_restarting(response):
    return response.status_code == HTTP_SERVICE_UNAVAILABLE and POD_RESTARTING_TEXT in response.text


def _describe_retried_status(response):
    if _is_pod_restarting(response):
        return f"HTTP {HTTP_SERVICE_UNAVAILABLE} {POD_RESTARTING_TEXT}"
    return f"HTTP {response.status_code}"


def _ok_or_raise(response, method, path):
    if response.status_code != HTTP_OK:
        raise SandboxError(f"{method} {path} -> HTTP {response.status_code}: {response.text[:ERROR_TEXT_CHARS]}")
    return response


class SandboxPool:
    """The run's view of the warm worker-pod pool in one Kubernetes namespace: claims pods (at most MAX_CONCURRENCY
    at a time), deletes them after use, and cleans up pods a crashed run left claimed."""

    def __init__(self, cfg, run_id="adhoc"):
        self.cfg, self.namespace, self.run_id = cfg, cfg.K8S_NAMESPACE, run_id
        self.api_client = config.new_client_from_config(context=cfg.KUBE_CONTEXT)
        self.core_api = client.CoreV1Api(self.api_client)
        self.host = self.api_client.configuration.host.rstrip("/")
        self._session = _authenticated_session(self.api_client.configuration)
        self._claim_lock = threading.Lock()
        self._free_slots = threading.BoundedSemaphore(cfg.MAX_CONCURRENCY)

    def http(self, method, url, **request_options):
        """Request to the API server, adding the cluster's bearer-token headers (cloud clusters)."""
        headers = dict(request_options.pop("headers", {}) or {})
        for auth in self.api_client.configuration.auth_settings().values():
            if auth.get("in") == "header" and auth.get("value"):
                headers[auth["key"]] = auth["value"]
        return self._session.request(method, url, headers=headers, **request_options)

    def claim(self):
        """Block until a warm pod can be claimed (bounded by MAX_CONCURRENCY and SANDBOX_CLAIM_TIMEOUT_S)."""
        self._free_slots.acquire()
        try:
            return Sandbox(self, self._wait_for_warm_pod())
        except BaseException:
            self._free_slots.release()
            raise

    def release(self, pod):
        """Delete a claimed pod and free its concurrency slot."""
        try:
            self.delete_pod(pod)
        finally:
            self._free_slots.release()

    def delete_pod(self, pod_name):
        """Delete a pod now; a pod that is already gone is fine."""
        try:
            self.core_api.delete_namespaced_pod(pod_name, self.namespace, grace_period_seconds=DELETE_NOW)
        except ApiException as e:
            if e.status != HTTP_NOT_FOUND:
                raise

    def cleanup(self, all_runs=False):
        """Delete claimed pods left behind by crashed runs (this run's only, unless all_runs). Returns the count."""
        label_selector = f"{WORKER_LABEL},{CLAIMED_POOL_LABEL}" + ("" if all_runs else f",run={self.run_id}")
        pods = self.core_api.list_namespaced_pod(self.namespace, label_selector=label_selector).items
        for pod in pods:
            try:
                self.core_api.delete_namespaced_pod(pod.metadata.name, self.namespace, grace_period_seconds=DELETE_NOW)
            except ApiException:
                pass
        return len(pods)

    def _wait_for_warm_pod(self):
        deadline = time.time() + self.cfg.SANDBOX_CLAIM_TIMEOUT_S
        while time.time() < deadline:
            with self._claim_lock:
                pod_name = self._try_claim()
            if pod_name:
                return pod_name
            time.sleep(CLAIM_POLL_S)
        raise SandboxError("no warm sandbox became available: is the pool deployed? "
                           "(kubectl apply -k deploy/overlays/local)")

    def _try_claim(self):
        """Relabel one Ready warm pod as claimed by this run; None if none was free."""
        warm_pods = self.core_api.list_namespaced_pod(self.namespace,
                                                      label_selector=f"{WORKER_LABEL},{WARM_POOL_LABEL}").items
        for pod in filter(_is_ready, warm_pods):
            try:
                self.core_api.patch_namespaced_pod(pod.metadata.name, self.namespace, self._claim_patch(pod))
                return pod.metadata.name
            except ApiException as e:
                if e.status not in (HTTP_NOT_FOUND, HTTP_CONFLICT):   # gone, or claimed by someone else first
                    raise
        return None

    def _claim_patch(self, pod):
        """Label patch guarded by the pod's resourceVersion (optimistic lock: fails with 409 if it changed)."""
        return {"metadata": {"resourceVersion": pod.metadata.resource_version,
                             "labels": {"pool": "claimed", "run": self.run_id,
                                        "claim": uuid.uuid4().hex[:CLAIM_ID_CHARS]}}}


def _is_ready(pod):
    if pod.metadata.deletion_timestamp or pod.status.phase != POD_RUNNING_PHASE:
        return False
    return any(condition.type == POD_READY_CONDITION and condition.status == "True"
               for condition in (pod.status.conditions or []))


def _authenticated_session(configuration):
    """requests.Session carrying the kubeconfig's CA bundle and client certificate."""
    session = requests.Session()
    session.verify = configuration.ssl_ca_cert if configuration.verify_ssl else False
    if configuration.cert_file:
        session.cert = (configuration.cert_file, configuration.key_file)
    return session
