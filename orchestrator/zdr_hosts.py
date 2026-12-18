"""Which models OpenRouter can serve from a zero-data-retention (ZDR) host, read from its public endpoint list.

The list is fetched once and cached in memory, so a run decides the ZDR setting of each model before its first call
instead of learning it from a failed request."""
import threading
import time

import requests

ZDR_ENDPOINTS_PATH = "/endpoints/zdr"
LISTING_TTL_S = 3600            # the list changes rarely; a long run re-reads it hourly
FAILED_FETCH_RETRY_S = 60       # after a failed fetch, wait this long before trying again
FETCH_TIMEOUT_S = 15
HOST_TAG_SEPARATOR = "/"        # host tags look like "amazon-bedrock/global"


class ZdrDirectory:
    """OpenRouter's ZDR endpoint list as {model id: set of host names}, cached with a time-to-live."""

    def __init__(self, base_url):
        self.url = base_url.rstrip("/") + ZDR_ENDPOINTS_PATH
        self._hosts_by_model = None
        self._next_fetch_at = 0.0
        self._lock = threading.Lock()

    def has_zdr_host(self, model, providers=None):
        """True when the model has a ZDR host (among the pinned providers, if any), False when it has none, None
        when the list could not be read (the caller then asks for ZDR and lets OpenRouter decide)."""
        hosts_by_model = self._listing()
        if hosts_by_model is None:
            return None
        hosts = hosts_by_model.get(model, set())
        if not providers:
            return bool(hosts)
        return any(host_matches(host, provider) for host in hosts for provider in providers)

    def _listing(self):
        """The cached list, re-read when its time-to-live has passed; the previous list when a re-read fails."""
        with self._lock:
            if time.time() >= self._next_fetch_at:
                fetched = fetch_hosts_by_model(self.url)
                if fetched is not None:
                    self._hosts_by_model = fetched
                self._next_fetch_at = time.time() + (LISTING_TTL_S if fetched is not None else FAILED_FETCH_RETRY_S)
            return self._hosts_by_model


def fetch_hosts_by_model(url):
    """{model id: {host tag, host name, ...}} from OpenRouter's ZDR list, or None when it cannot be read."""
    try:
        response = requests.get(url, timeout=FETCH_TIMEOUT_S)
        response.raise_for_status()
        listing = response.json()
    except (requests.RequestException, ValueError):
        return None
    rows = listing.get("data", listing) if isinstance(listing, dict) else listing
    hosts_by_model = {}
    for row in rows:
        names = {str(row.get("tag") or "").lower(), str(row.get("provider_name") or "").lower()}
        hosts_by_model.setdefault(row.get("model_id"), set()).update(name for name in names if name)
    return hosts_by_model


def host_matches(host, provider):
    """True when a listed host is the pinned provider: same name, or a region of it ("amazon-bedrock/us")."""
    provider = provider.lower()
    return host == provider or host.startswith(provider + HOST_TAG_SEPARATOR)
