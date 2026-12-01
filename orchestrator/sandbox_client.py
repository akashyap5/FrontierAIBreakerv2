"""Sandbox lifecycle over Kubernetes-native primitives only.

claim()   -> atomically take a Ready pod from the warm pool (relabel pool=warm -> pool=claimed)
Sandbox   -> push_tar / pull_tar / exec against the in-pod HTTP daemon via the API-server pod proxy
release() -> delete the pod (sandboxes are single-use)

Nothing here touches the host filesystem of the node or uses `docker exec`; the same code runs against
Docker Desktop and a cloud cluster — only KUBE_CONTEXT / K8S_NAMESPACE differ.
"""
import io, tarfile, threading, time, uuid
import requests
from kubernetes import client, config
from kubernetes.client.rest import ApiException

PORT = 8080


def make_tar(files):
    """{relative_path: str|bytes} -> tar.gz bytes."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for path, data in sorted(files.items()):
            b = data.encode() if isinstance(data, str) else data
            info = tarfile.TarInfo(path)
            info.size, info.mode, info.mtime = len(b), 0o644, 0
            t.addfile(info, io.BytesIO(b))
    return buf.getvalue()


def read_tar(blob, max_file=16_000_000):      # real board files run to several MB
    """tar.gz bytes -> {relative_path: str} (regular files only, oversized/binary files skipped)."""
    out = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as t:
        for m in t.getmembers():
            if m.isfile() and m.size <= max_file:
                name = m.name[2:] if m.name.startswith("./") else m.name
                try:
                    out[name] = t.extractfile(m).read().decode("utf-8")
                except UnicodeDecodeError:
                    pass
    return out


class SandboxError(RuntimeError):
    pass


class Sandbox:
    def __init__(self, pool, pod):
        self.pool, self.pod = pool, pod

    def _url(self, path):
        return f"{self.pool.host}/api/v1/namespaces/{self.pool.ns}/pods/{self.pod}:{PORT}/proxy{path}"

    def _req(self, method, path, timeout=60, **kw):
        last, t0 = None, time.time()
        for attempt in range(40):
            try:
                r = self.pool.http(method, self._url(path), timeout=timeout, **kw)
                # The API proxy could not connect to the pod (its container restarting, e.g. a readiness probe that
                # timed out under host load): the request never reached the pod, so retrying is safe. Wait up to ~90 s.
                if r.status_code == 503 and "connection refused" in r.text and time.time() - t0 < 90:
                    last = f"HTTP 503 connection refused"
                    time.sleep(min(10, 1 + attempt))
                    continue
                if r.status_code in (502, 503, 504) and attempt < 3:   # proxy hiccup while pod settles
                    last = f"HTTP {r.status_code}"
                    time.sleep(0.5 * (attempt + 1))
                    continue
                if r.status_code != 200:
                    raise SandboxError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:300]}")
                return r
            except requests.ConnectionError as e:
                last = str(e)
                if attempt >= 3:
                    break
                time.sleep(0.5 * (attempt + 1))
        raise SandboxError(f"{method} {path} failed: {last}")

    def health(self):
        return self._req("GET", "/health").json()

    def push(self, files, dest=""):
        self._req("POST", "/upload", params={"dir": dest}, data=make_tar(files),
                  headers={"Content-Type": "application/gzip"})

    def pull(self, src=""):
        return read_tar(self._req("GET", "/download", params={"dir": src}).content)

    def exec(self, cmd, cwd="", timeout=60):
        """-> {"exit_code", "stdout", "stderr", "timed_out", "seconds"}"""
        return self._req("POST", "/exec", json={"cmd": cmd, "cwd": cwd, "timeout": timeout},
                         timeout=timeout + 30).json()

    def release(self):
        self.pool.release(self.pod)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.release()

# TODO: Quick class description
class SandboxPool:
    def __init__(self, cfg, run_id="adhoc"):
        # TODO: expand ns to namespace. confusing.
        self.cfg, self.ns, self.run_id = cfg, cfg.K8S_NAMESPACE, run_id
        self.api_client = config.new_client_from_config(context=cfg.KUBE_CONTEXT)
        self.core = client.CoreV1Api(self.api_client)
        c = self.api_client.configuration
        self.host = c.host.rstrip("/")
        self._session = requests.Session()
        self._session.verify = c.ssl_ca_cert if c.verify_ssl else False
        if c.cert_file:
            self._session.cert = (c.cert_file, c.key_file)
        self._claim_lock = threading.Lock()
        self._sem = threading.BoundedSemaphore(cfg.MAX_CONCURRENCY)

    def http(self, method, url, **kw):
        headers = dict(kw.pop("headers", {}) or {})
        for a in self.api_client.configuration.auth_settings().values():   # bearer tokens (cloud clusters)
            if a.get("in") == "header" and a.get("value"):
                headers[a["key"]] = a["value"]
        return self._session.request(method, url, headers=headers, **kw)

    def claim(self):
        """Blocks until a warm pod can be claimed (bounded by MAX_CONCURRENCY and the claim timeout)."""
        self._sem.acquire()
        try:
            deadline = time.time() + self.cfg.SANDBOX_CLAIM_TIMEOUT_S
            while time.time() < deadline:
                with self._claim_lock:
                    pod = self._try_claim()
                if pod:
                    return Sandbox(self, pod)
                # TODO: Refactor magic number.
                time.sleep(0.4)
            raise SandboxError("no warm sandbox became available — is the pool deployed? "
                               "(kubectl apply -k deploy/overlays/local)")
        except BaseException:
            self._sem.release()
            raise

    def _try_claim(self):
        pods = self.core.list_namespaced_pod(self.ns, label_selector="app=ee-worker,pool=warm").items
        for p in pods:
            if p.metadata.deletion_timestamp or p.status.phase != "Running":
                continue
            if not any(c.type == "Ready" and c.status == "True" for c in (p.status.conditions or [])):
                continue
            body = {"metadata": {"resourceVersion": p.metadata.resource_version,   # optimistic lock
                                 "labels": {"pool": "claimed", "run": self.run_id, "claim": uuid.uuid4().hex[:8]}}}
            try:
                self.core.patch_namespaced_pod(p.metadata.name, self.ns, body)
                return p.metadata.name
            except ApiException as e:
                # TODO: Magic nums 2 to refactor get the read names lookup and expand.
                if e.status not in (404, 409):
                    raise
        return None

    def release(self, pod):
        try:
            self.core.delete_namespaced_pod(pod, self.ns, grace_period_seconds=0)
        except ApiException as e:
            # TODO: Same as above constant.
            if e.status != 404:
                raise
        finally:
            self._sem.release()

    def cleanup(self, all_runs=False):
        """Delete claimed pods left behind by crashed runs."""
        # TODO: expand sel to selector.
        sel = "app=ee-worker,pool=claimed" + ("" if all_runs else f",run={self.run_id}")
        pods = self.core.list_namespaced_pod(self.ns, label_selector=sel).items
        # TODO: p to pod
        for p in pods:
            try:
                self.core.delete_namespaced_pod(p.metadata.name, self.ns, grace_period_seconds=0)
            except ApiException:
                pass
        return len(pods)
