"""Thin OpenRouter chat client: retries, cost accounting, hard budget cap."""
import json, os, re, threading, time
import requests

# TODO: why is this in llm.py? separate files or move these to one file called 'RuintimeErrors.py' or something
class BudgetExceeded(RuntimeError):
    pass


class _Retry(RuntimeError):
    pass


class ReplyTimeout(RuntimeError):
    """The model did not finish one reply within the deadline (it was still streaming / thinking)."""


class LLM:
    def __init__(self, cfg):
        self.cfg = cfg
        # TODO: rename to openrouter_api_key?
        self.key = os.environ.get("OPENROUTER_API_KEY")
        if not self.key:
            raise RuntimeError("OPENROUTER_API_KEY is not set")
        # # TODO: Cost for what? Calls for what? what is by_tag? more descriptive please. i need to be able to tell what it does just by glancing.
        self.cost = 0.0
        self.calls = 0
        self.by_tag = {}
        self._lock = threading.Lock()

    def chat(self, model, messages, tools=None, temperature=None, max_tokens=16000, tag="misc",
             reasoning=None, deadline=900, retry_timeouts=True, allow_empty=False, provider=None, max_price=None):
        """Streaming chat completion. Returns the assistant message dict
        ({"content", "tool_calls", "_finish", "_cost", "_tokens_in", "_tokens_out", "_reasoning"}). Streaming matters: reasoning models can be silent for
        minutes on a non-streaming request, so we use an idle timeout plus an overall deadline instead.
        Generator / judge calls retry a reply that hit the deadline or came back empty. Solver calls pass
        retry_timeouts=False and allow_empty=True: there, a too-slow or empty reply is the MODEL's
        behaviour and must be visible to the rollout loop (see docs/FAILURE_DEFINITION.md)."""
        # TODO: Move the if soup setup to another function.
        if self.cost >= self.cfg.MAX_RUN_COST_USD:
            raise BudgetExceeded(f"LLM spend ${self.cost:.3f} reached MAX_RUN_COST_USD")
        if model.startswith("anthropic/"):  # Anthropic caches only at marked breakpoints (others cache automatically)
            messages = _cache_marks(messages)
        body = {"model": model, "messages": messages, "max_tokens": max_tokens, "stream": True,
                "usage": {"include": True}}
        if tools:
            body["tools"] = tools
        if temperature is not None:
            body["temperature"] = temperature
        if reasoning:
            body["reasoning"] = {"effort": reasoning}
        if provider:                        # pin the host(s): same weights and cache every turn, no silent fallback
            body["provider"] = {"order": list(provider), "allow_fallbacks": False}
        if max_price:                       # default routing, but skip hosts dearer than (input, output) $ per million tokens
            body.setdefault("provider", {})["max_price"] = {"prompt": max_price[0], "completion": max_price[1]}

        # TODO: Refactor into another function, move magic number into constant.
        last = None
        for attempt in range(4):
            try:
                msg = self._stream_net(body, deadline)
                # TODO: move rvalues to constants. including the formatting string.
                if not msg.get("content") and not msg.get("tool_calls") and not allow_empty:
                    last = f"empty reply (finish={msg.get('_finish')}; reasoning used the whole token budget?)"
                    continue
                with self._lock:
                    self.calls += 1
                    self.by_tag[tag] = self.by_tag.get(tag, 0.0) + msg["_cost"]
                return msg
            except ReplyTimeout as e:
                if not retry_timeouts:
                    raise
                last = str(e)
            except _Retry as e:
                last = str(e)
                time.sleep(2 ** attempt)
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError, ValueError) as e:
                last = f"{type(e).__name__}: {e}"
                time.sleep(2 ** attempt)
        raise RuntimeError(f"OpenRouter call failed after retries ({model}): {last}")

    def _stream_net(self, body, deadline):
        """_stream, but a network outage on OUR side (cannot connect / resolve the host) is waited out for up to
        NET_OUTAGE_WAIT_S instead of using up the 4 retries in a few seconds and killing a long attempt."""
        # TODO: replace with start time? be descriptive.
        t0 = time.time()
        while True:
            try:
                return self._stream(body, deadline)
            except requests.ConnectionError:
                if time.time() - t0 > self.cfg.NET_OUTAGE_WAIT_S:
                    raise
                # TODO: magic number replacement.
                time.sleep(30)

    def _stream(self, body, deadline):
        t0, content, thinking, calls, finish, cost, usage, host = time.time(), [], [], {}, None, 0.0, {}, ""
        with requests.post(self.cfg.OPENROUTER_BASE_URL + "/chat/completions", json=body, stream=True,
                           timeout=(15, 120), headers={"Authorization": f"Bearer {self.key}"}) as r:
            if r.status_code in (408, 429) or r.status_code >= 500:
                raise _Retry(f"HTTP {r.status_code}: {r.text[:300]}")
            if r.status_code != 200:
                raise RuntimeError(f"OpenRouter HTTP {r.status_code} for {body['model']}: {r.text[:500]}")
            for line in r.iter_lines():
                if time.time() - t0 > deadline:
                    raise ReplyTimeout(f"no complete reply within {deadline}s")
                if not line.startswith(b"data: ") or line == b"data: [DONE]":
                    continue
                d = json.loads(line[6:])
                if d.get("error"):
                    raise _Retry(f"provider error: {json.dumps(d['error'])[:300]}")
                host = d.get("provider") or host
                if d.get("usage"):
                    usage = d["usage"]
                    cost = float(usage.get("cost") or 0.0)
                for ch in d.get("choices", []):
                    finish = ch.get("finish_reason") or finish
                    delta = ch.get("delta") or {}
                    if delta.get("content"):
                        content.append(delta["content"])
                    if delta.get("reasoning"):          # the model's visible reasoning stream, kept for logs only
                        thinking.append(delta["reasoning"])
                    for tc in delta.get("tool_calls") or []:
                        c = calls.setdefault(tc.get("index", 0), {"id": "", "type": "function",
                                                                  "function": {"name": "", "arguments": ""}})
                        c["id"] = tc.get("id") or c["id"]
                        fn = tc.get("function") or {}
                        c["function"]["name"] += fn.get("name") or ""
                        c["function"]["arguments"] += fn.get("arguments") or ""
        with self._lock:
            self.cost += cost          # spend counts even if the reply turns out unusable
        msg = {"role": "assistant", "content": "".join(content), "_finish": finish, "_cost": cost,
               "_reasoning": "".join(thinking), "_tokens_in": int(usage.get("prompt_tokens") or 0),
               "_tokens_cached": int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0), "_provider": host,
               "_tokens_out": int(usage.get("completion_tokens") or 0)}
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
            for i, c in enumerate(msg["tool_calls"]):
                c["id"] = c["id"] or f"call_{i}"
        return msg

    def text(self, model, system, user, **kw):
        m = self.chat(model, [{"role": "system", "content": system}, {"role": "user", "content": user}], **kw)
        return m.get("content") or ""


def _cache_marks(messages):
    """Copy of `messages` with Anthropic cache breakpoints on the system prompt and the newest message, so each turn
    re-reads the unchanged prefix at the cache price. Messages themselves are not modified (the transcript is saved)."""
    out = list(messages)
    for i in {0, len(out) - 1}:
        m = out[i] if out else None
        if not m or m.get("role") not in ("system", "user", "tool"):
            continue
        c = m.get("content")
        if isinstance(c, str) and c:
            out[i] = dict(m, content=[{"type": "text", "text": c, "cache_control": {"type": "ephemeral"}}])
    return out


def extract_json(text):
    """Pull the first balanced JSON object out of an LLM reply (tolerates code fences / prose)."""
    text = re.sub(r"```(?:json)?", "", text or "")
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                esc = (c == "\\") and not esc
                if c == '"' and not esc:
                    in_str = False
                if c != "\\":
                    esc = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None
