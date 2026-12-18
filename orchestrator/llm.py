"""Thin OpenRouter chat client: streaming replies, retries, spend accounting and the run's hard spend cap."""
import json
import os
import re
import threading
import time

import requests

from .errors import BudgetExceeded, NoZeroDataRetentionHost, ReplyTimeout, RetryableProviderError
from .zdr_hosts import ZdrDirectory

API_KEY_ENV_VAR = "OPENROUTER_API_KEY"
CHAT_COMPLETIONS_PATH = "/chat/completions"
MAX_CALL_ATTEMPTS = 4                      # one call plus three retries
RETRY_BACKOFF_BASE_S = 2                   # waits 1, 2, 4 s between attempts
NETWORK_OUTAGE_POLL_S = 30                 # while our own network is down, try again this often
CONNECT_TIMEOUT_S = 15
STREAM_IDLE_TIMEOUT_S = 120                # no byte from the host for this long = dead connection
RETRYABLE_HTTP_STATUSES = (408, 429)       # request timeout, rate limited; every 5xx is retryable too
FIRST_SERVER_ERROR_STATUS = 500
HTTP_OK = 200
ERROR_TEXT_CHARS = 300
FATAL_ERROR_TEXT_CHARS = 500
SSE_DATA_PREFIX = b"data: "
SSE_DONE_LINE = b"data: [DONE]"
ANTHROPIC_MODEL_PREFIX = "anthropic/"      # Anthropic caches only at marked breakpoints; other hosts cache automatically
CACHEABLE_ROLES = ("system", "user", "tool")
EMPTY_REPLY_REASON = "empty reply (finish={finish}; reasoning used the whole token budget?)"
DEFAULT_TOOL_CALL_ID = "call_{index}"
DEFAULT_REPLY_MAX_TOKENS = 16000
DEFAULT_REPLY_DEADLINE_S = 900
NETWORK_ERRORS = (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError, ValueError)


class LLM:
    """OpenRouter client shared by all roles of one run (generator, judge, solver, evolver). Tracks what the run
    has spent so far and refuses new calls once MAX_RUN_COST_USD is reached."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.openrouter_api_key = os.environ.get(API_KEY_ENV_VAR)
        if not self.openrouter_api_key:
            raise RuntimeError(f"{API_KEY_ENV_VAR} is not set")
        self.run_spend_usd = 0.0               # every reply's cost this run, usable or not
        self.successful_call_count = 0         # calls that returned a usable reply
        self.spend_usd_by_purpose = {}         # e.g. {"generate": 0.41, "solve:screen": 1.2}: the `tag` of each call
        self.models_without_zdr_host = set()   # models already seen to have no ZDR host this run
        self.zdr_directory = ZdrDirectory(cfg.OPENROUTER_BASE_URL)
        self._lock = threading.Lock()

    def chat(self, model, messages, tools=None, temperature=None, max_tokens=DEFAULT_REPLY_MAX_TOKENS, tag="misc",
             reasoning=None, deadline=DEFAULT_REPLY_DEADLINE_S, retry_timeouts=True, allow_empty=False, provider=None,
             max_price=None):
        """Streaming chat completion. Returns the assistant message dict
        ({"content", "tool_calls", "_finish", "_cost", "_tokens_in", "_tokens_cached", "_tokens_out", "_reasoning",
        "_provider"}). Streaming matters: reasoning models can be silent for minutes on a non-streaming request, so
        an idle timeout plus an overall deadline is used instead.
        Generator / judge calls retry a reply that hit the deadline or came back empty. Solver calls pass
        retry_timeouts=False and allow_empty=True: there, a too-slow or empty reply is the MODEL's behaviour and
        must be visible to the rollout loop (see docs/FAILURE_DEFINITION.md)."""
        self._refuse_if_over_budget()
        request_body = build_request_body(model, messages, tools, temperature, max_tokens, reasoning, provider,
                                          max_price)
        reply = self._call_preferring_zero_data_retention(request_body, deadline, retry_timeouts, allow_empty)
        self._record_successful_call(tag, reply["_cost"])
        return reply

    def text(self, model, system, user, **chat_options):
        """One system + user exchange; returns the reply text ("" if none)."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return self.chat(model, messages, **chat_options).get("content") or ""

    def _refuse_if_over_budget(self):
        if self.run_spend_usd >= self.cfg.MAX_RUN_COST_USD:
            raise BudgetExceeded(f"LLM spend ${self.run_spend_usd:.3f} reached MAX_RUN_COST_USD")

    def _record_successful_call(self, tag, cost_usd):
        with self._lock:
            self.successful_call_count += 1
            self.spend_usd_by_purpose[tag] = self.spend_usd_by_purpose.get(tag, 0.0) + cost_usd

    def _call_preferring_zero_data_retention(self, request_body, deadline, retry_timeouts, allow_empty):
        """Call with a ZDR host required; a model without one that is not a task generator is retried without ZDR
        (once per run: later calls for that model skip the ZDR attempt)."""
        model = request_body["model"]
        request_body["provider"]["zdr"] = self._should_request_zero_data_retention(model, request_body["provider"])
        try:
            return self._call_with_retries(request_body, deadline, retry_timeouts, allow_empty)
        except NoZeroDataRetentionHost:
            if requires_zero_data_retention(model):
                raise
            print(ZDR_FALLBACK_WARNING.format(model=model), flush=True)
            self.models_without_zdr_host.add(model)
            request_body["provider"]["zdr"] = False
            return self._call_with_retries(request_body, deadline, retry_timeouts, allow_empty)

    def _should_request_zero_data_retention(self, model, provider_options):
        """Decide the request's ZDR setting from OpenRouter's ZDR list before calling: ask for ZDR when a ZDR host
        exists (or the list cannot be read); a task generator with none fails here; any other model goes without."""
        if model in self.models_without_zdr_host:
            return False
        pinned = provider_options.get("order")
        if self.zdr_directory.has_zdr_host(model, pinned) is not False:
            return True
        pinned_text = f" on {', '.join(pinned)}" if pinned else ""
        if requires_zero_data_retention(model):
            raise NoZeroDataRetentionHost(f"OpenRouter lists no ZDR host for task generator {model}{pinned_text}")
        print(ZDR_UNLISTED_WARNING.format(model=model, pinned=pinned_text), flush=True)
        self.models_without_zdr_host.add(model)
        return False

    def _call_with_retries(self, request_body, deadline, retry_timeouts, allow_empty):
        """Up to MAX_CALL_ATTEMPTS tries; transient provider and network errors back off and retry."""
        last_failure = None
        for attempt in range(MAX_CALL_ATTEMPTS):
            try:
                reply = self._stream_waiting_out_outages(request_body, deadline)
                if is_empty_reply(reply) and not allow_empty:
                    last_failure = EMPTY_REPLY_REASON.format(finish=reply.get("_finish"))
                    continue
                return reply
            except ReplyTimeout as e:
                if not retry_timeouts:
                    raise
                last_failure = str(e)
            except RetryableProviderError as e:
                last_failure = str(e)
                time.sleep(RETRY_BACKOFF_BASE_S ** attempt)
            except NETWORK_ERRORS as e:
                last_failure = f"{type(e).__name__}: {e}"
                time.sleep(RETRY_BACKOFF_BASE_S ** attempt)
        raise RuntimeError(f"OpenRouter call failed after retries ({request_body['model']}): {last_failure}")

    def _stream_waiting_out_outages(self, request_body, deadline):
        """_stream, but a network outage on OUR side (cannot connect / resolve the host) is waited out for up to
        NET_OUTAGE_WAIT_S instead of using up the retries in a few seconds and killing a long attempt."""
        outage_started_at = time.time()
        while True:
            try:
                return self._stream(request_body, deadline)
            except requests.ConnectionError:
                if time.time() - outage_started_at > self.cfg.NET_OUTAGE_WAIT_S:
                    raise
                time.sleep(NETWORK_OUTAGE_POLL_S)

    def _stream(self, request_body, deadline):
        """Send one request and assemble the streamed reply. Its cost is added to the run's spend even if the reply
        turns out unusable."""
        reply_parts = StreamedReply()
        request_started_at = time.time()
        with requests.post(self.cfg.OPENROUTER_BASE_URL + CHAT_COMPLETIONS_PATH, json=request_body, stream=True,
                           timeout=(CONNECT_TIMEOUT_S, STREAM_IDLE_TIMEOUT_S),
                           headers={"Authorization": f"Bearer {self.openrouter_api_key}"}) as response:
            raise_for_http_status(response, request_body["model"])
            for line in response.iter_lines():
                if time.time() - request_started_at > deadline:
                    raise ReplyTimeout(f"no complete reply within {deadline}s")
                if line.startswith(SSE_DATA_PREFIX) and line != SSE_DONE_LINE:
                    reply_parts.add_event(json.loads(line[len(SSE_DATA_PREFIX):]))
        with self._lock:
            self.run_spend_usd += reply_parts.cost_usd
        return reply_parts.as_message()


class StreamedReply:
    """Accumulates the server-sent events of one streamed reply into a single assistant message."""

    def __init__(self):
        self.content_chunks = []
        self.reasoning_chunks = []           # the model's visible reasoning stream, kept for logs only
        self.tool_calls_by_index = {}
        self.finish_reason = None
        self.cost_usd = 0.0
        self.usage = {}
        self.serving_host = ""

    def add_event(self, event):
        if event.get("error"):
            raise RetryableProviderError(f"provider error: {json.dumps(event['error'])[:ERROR_TEXT_CHARS]}")
        self.serving_host = event.get("provider") or self.serving_host
        if event.get("usage"):
            self.usage = event["usage"]
            self.cost_usd = float(self.usage.get("cost") or 0.0)
        for choice in event.get("choices", []):
            self.finish_reason = choice.get("finish_reason") or self.finish_reason
            self._add_delta(choice.get("delta") or {})

    def _add_delta(self, delta):
        if delta.get("content"):
            self.content_chunks.append(delta["content"])
        if delta.get("reasoning"):
            self.reasoning_chunks.append(delta["reasoning"])
        for tool_call_delta in delta.get("tool_calls") or []:
            self._add_tool_call_delta(tool_call_delta)

    def _add_tool_call_delta(self, tool_call_delta):
        """Tool calls arrive in pieces keyed by index: the name and JSON arguments are concatenated."""
        empty_call = {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
        tool_call = self.tool_calls_by_index.setdefault(tool_call_delta.get("index", 0), empty_call)
        tool_call["id"] = tool_call_delta.get("id") or tool_call["id"]
        function_delta = tool_call_delta.get("function") or {}
        tool_call["function"]["name"] += function_delta.get("name") or ""
        tool_call["function"]["arguments"] += function_delta.get("arguments") or ""

    def as_message(self):
        prompt_details = self.usage.get("prompt_tokens_details") or {}
        message = {"role": "assistant", "content": "".join(self.content_chunks), "_finish": self.finish_reason,
                   "_cost": self.cost_usd, "_reasoning": "".join(self.reasoning_chunks),
                   "_tokens_in": int(self.usage.get("prompt_tokens") or 0),
                   "_tokens_cached": int(prompt_details.get("cached_tokens") or 0), "_provider": self.serving_host,
                   "_tokens_out": int(self.usage.get("completion_tokens") or 0)}
        if self.tool_calls_by_index:
            message["tool_calls"] = [self.tool_calls_by_index[index] for index in sorted(self.tool_calls_by_index)]
            for index, tool_call in enumerate(message["tool_calls"]):
                tool_call["id"] = tool_call["id"] or DEFAULT_TOOL_CALL_ID.format(index=index)
        return message


# Every request first asks for a zero-data-retention (ZDR) host. Task-generator models must get one (the call fails
# otherwise); any other model falls back to a host that may keep prompts when OpenRouter has no ZDR host for it.
ZDR_REQUIRED_MODEL_PREFIXES = ("amazon/ergo",)
HTTP_NOT_FOUND = 404
ZDR_ROUTING_FAILURE_MARK = "Filter by Data Policy"      # OpenRouter's failed routing step when no ZDR host exists
ZDR_FALLBACK_WARNING = "WARNING: no zero-data-retention host for {model}; retrying without ZDR"
ZDR_UNLISTED_WARNING = "WARNING: OpenRouter lists no zero-data-retention host for {model}{pinned}; calling without ZDR"

def build_request_body(model, messages, tools, temperature, max_tokens, reasoning, provider, max_price):
    """OpenRouter request JSON with only the options that were given."""
    if model.startswith(ANTHROPIC_MODEL_PREFIX):
        messages = with_cache_breakpoints(messages)
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "stream": True, "usage": {"include": True}}
    if tools:
        body["tools"] = tools
    if temperature is not None:
        body["temperature"] = temperature
    if reasoning:
        body["reasoning"] = {"effort": reasoning}
    if provider:        # pin the host(s): same weights and cache every turn, no silent fallback
        body["provider"] = {"order": list(provider), "allow_fallbacks": False}
    if max_price:       # default routing, but skip hosts dearer than (input, output) $ per million tokens
        body.setdefault("provider", {})["max_price"] = {"prompt": max_price[0], "completion": max_price[1]}
    body.setdefault("provider", {})["zdr"] = True
    return body


def requires_zero_data_retention(model):
    """True for models that generate tasks: their requests never go to a host that may keep prompts."""
    return model.startswith(ZDR_REQUIRED_MODEL_PREFIXES)


def raise_for_http_status(response, model):
    """Transient statuses raise RetryableProviderError; any other non-200 status is fatal."""
    status = response.status_code
    if status == HTTP_NOT_FOUND and ZDR_ROUTING_FAILURE_MARK in response.text:
        raise NoZeroDataRetentionHost(f"OpenRouter has no ZDR host for {model}: {response.text[:ERROR_TEXT_CHARS]}")
    if status in RETRYABLE_HTTP_STATUSES or status >= FIRST_SERVER_ERROR_STATUS:
        raise RetryableProviderError(f"HTTP {status}: {response.text[:ERROR_TEXT_CHARS]}")
    if status != HTTP_OK:
        raise RuntimeError(f"OpenRouter HTTP {status} for {model}: {response.text[:FATAL_ERROR_TEXT_CHARS]}")


def is_empty_reply(reply):
    return not reply.get("content") and not reply.get("tool_calls")


def with_cache_breakpoints(messages):
    """Copy of `messages` with Anthropic cache breakpoints on the system prompt and the newest message, so each turn
    re-reads the unchanged prefix at the cache price. Messages themselves are not modified (the transcript is saved)."""
    marked = list(messages)
    for index in {0, len(marked) - 1}:
        message = marked[index] if marked else None
        if not message or message.get("role") not in CACHEABLE_ROLES:
            continue
        text = message.get("content")
        if isinstance(text, str) and text:
            marked[index] = dict(message, content=[{"type": "text", "text": text,
                                                     "cache_control": {"type": "ephemeral"}}])
    return marked


def extract_json(text):
    """Pull the first balanced JSON object out of an LLM reply (tolerates code fences / prose)."""
    text = re.sub(r"```(?:json)?", "", text or "")
    start = text.find("{")
    while start != -1:
        end = _balanced_object_end(text, start)
        if end is not None:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass
        start = text.find("{", start + 1)
    return None


def _balanced_object_end(text, start):
    """Index of the "}" closing the "{" at `start`, skipping braces inside JSON strings; None if never closed."""
    depth, inside_string, after_backslash = 0, False, False
    for index in range(start, len(text)):
        char = text[index]
        if inside_string:
            after_backslash = (char == "\\") and not after_backslash
            if char == '"' and not after_backslash:
                inside_string = False
            if char != "\\":
                after_backslash = False
        elif char == '"':
            inside_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return None
