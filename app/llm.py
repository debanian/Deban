import itertools
import json
import logging
import os
import queue
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from . import config, consent, localization

log = logging.getLogger("llm")

ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "grok": "https://api.x.ai/v1",
    "kimi": "https://api.moonshot.ai/v1",
    "kimi_cn": "https://api.moonshot.cn/v1",
    "deepseek": "https://api.deepseek.com",
    "openrouter": "https://openrouter.ai/api/v1",
    "opencode_chat": "https://opencode.ai/zen/v1",
    "opencode_responses": "https://opencode.ai/zen/v1",
    "opencode_messages": "https://opencode.ai/zen/v1",
}


class LLMUnavailable(Exception):
    pass


# Requests someone is waiting for. Summaries and the like keep the model's full effort.
_HURRIED = {"opportunity", "answer", "translation"}
# Room for a model that can only be told to think less: the answer comes after the thinking.
_ROOM_TO_THINK = 4000


def thinking_controls(connection):
    """What to add to a hurried request so that the model thinks less.

    Returns (fields, whether it may still think). Only what the provider's own
    documentation gives is sent; providers not listed here are left alone.
    """
    provider, model = connection.provider, connection.model.lower()
    off = {"thinking": {"type": "disabled"}}
    low = {"reasoning_effort": "low"}
    if provider in ("anthropic", "deepseek"):
        return off, False
    if provider == "gemini":
        return low, True  # cannot be turned off
    if provider in ("kimi", "kimi_cn"):
        if model.startswith("kimi-k3"):
            return low, True  # cannot be turned off
        if model.startswith("kimi-k2"):
            return off, False
    if provider == "compatible" and connection.less_thinking:
        # Servers and models differ in which of the two they heed, so both are sent.
        return {**low, "chat_template_kwargs": {"enable_thinking": False}}, True
    return {}, False


@dataclass(frozen=True)
class Connection:
    provider: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    less_thinking: bool = False  # asked for by the user; only used for their own endpoint

    def public(self):
        asked = {"less_thinking": True} if self.less_thinking else {}
        return {"provider": self.provider, "model": self.model,
                "base_url": self.base_url if self.provider == "compatible" else "",
                "has_key": bool(self.api_key), "configured": True, **asked}


def _connection(data, current=None):
    provider = data.get("provider")
    model = data.get("model", "").strip()
    base_url = data.get("base_url", "").strip().rstrip("/")
    key = data.get("api_key", "").strip()
    if provider not in (*ENDPOINTS, "compatible") or not model or len(model) > 200:
        raise ValueError("invalid_model")
    if len(key) > 4096 or any(c.isspace() or not c.isascii() for c in key):
        raise ValueError("invalid_key")
    if provider == "compatible":
        try:
            url = urlsplit(base_url)
            if not (len(base_url) <= 2048 and url.hostname and not (url.username or url.password or url.query or url.fragment)
                    and not any(c.isspace() or c == "\\" for c in base_url)
                    and (url.scheme == "https" or
                         (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}))):
                raise ValueError
            _ = url.port
        except ValueError:
            raise ValueError("invalid_url") from None
    else:
        base_url = ENDPOINTS[provider]
    if not key and current and (provider, base_url) == (current.provider, current.base_url):
        key = current.api_key
    if not key and (provider != "compatible" or urlsplit(base_url).hostname not in {"127.0.0.1", "localhost", "::1"}):
        raise ValueError("missing_key")
    less = provider == "compatible" and data.get("less_thinking") is True
    return Connection(provider, model, base_url, key, less)


def _leading_object(text, key):
    """The JSON object made of everything before `key`, once `key` has started."""
    match = re.search(r',\s*"%s"\s*:' % re.escape(key), text)
    if not match:
        return None
    head = text[:match.start()].strip().removeprefix("```json").removeprefix("```")
    try:
        value = json.loads(head + "}")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# An error message saying the server will not stream.
_STREAM_REFUSED = re.compile(
    r"(?:not|n't) support\w*\W+(?:\w+\W+){0,3}?stream"
    r"|\bstream\w*\W+(?:\w+\W+){0,4}?(?:not supported|unsupported|not allowed|not available|not permitted)"
    r"|(?:unsupported|unknown|unrecognized|unexpected)\W+(?:\w+\W+){0,3}?stream"
    r'|"loc"\s*:\s*\[\s*"body"\s*,\s*"stream', re.IGNORECASE)


class LLM:
    def __init__(self):
        self._lock = threading.Lock()
        self._tls = threading.local()
        self._client = httpx.Client(follow_redirects=False, trust_env=False)
        self._path = config.DATA_DIR / "ai-connection.json"
        self.connection = None
        self._valid = False
        self.check_error = ""  # why the last connection check failed: a fixed code, never text from the provider
        self._no_stream = None
        self._refused_controls = None  # (connection, meeting) whose provider rejected the thinking controls
        try:
            self.connection = _connection(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            pass
        except (ValueError, OSError, AttributeError, TypeError):
            log.warning("Unable to load AI connection settings")

    @property
    def available(self):
        return self.connection is not None and self._valid and not self.notice_pending

    @property
    def notice_pending(self):
        """True while a saved connection still needs its "what gets sent" notice."""
        connection = self.connection
        return connection is not None and not consent.ai_allowed(connection.provider, connection.base_url)

    @property
    def label(self):
        connection = self.connection
        return f"{connection.provider} / {connection.model}" if connection else "none"

    def settings(self):
        connection = self.connection
        if not connection:
            return {"configured": False, "has_key": False, "available": False}
        failed = {"check_error": self.check_error} if self.check_error else {}
        return {**connection.public(), "available": self.available, **failed}

    def save(self, data):
        with self._lock:
            connection = _connection(data, self.connection)
            self._test_connection(connection)
            config.ensure_dirs()
            with tempfile.NamedTemporaryFile(mode="w", dir=self._path.parent, encoding="utf-8", delete=False) as handle:
                temp_path = self._path.parent / os.path.basename(handle.name)
                try:
                    data = {**connection.public(), "api_key": connection.api_key}
                    json.dump(data, handle)
                    handle.close()
                    temp_path.replace(self._path)
                finally:
                    temp_path.unlink(missing_ok=True)
            self.connection = connection
            self._valid = True
            self.check_error = ""
            return self.settings()

    def clear(self):
        with self._lock:
            self._path.unlink(missing_ok=True)
            self.connection = None
            self._valid = False
            self.check_error = ""

    def test(self, data):
        current = self.connection
        connection = _connection(data, current)
        try:
            self._test_connection(connection)
        except LLMUnavailable as error:
            if current is not None and connection == current:
                with self._lock:
                    if self.connection is current:
                        self._valid = False
                        self.check_error = str(error)
                from .pipeline import pipeline
                pipeline._pub_state()
            raise
        if current is not None and connection == current:
            with self._lock:
                if self.connection is current:
                    self._valid = True
                    self.check_error = ""
            from .pipeline import pipeline
            pipeline._pub_state()

    def _test_connection(self, connection):
        text, _usage = self._request(connection, "Reply with OK.", "Connection test.", 512, 15, False)
        if not text:
            raise LLMUnavailable("empty_response")

    def verify_saved(self):
        connection = self.connection
        # Nothing at all goes to a provider before the notice has been read; the
        # check runs again when it has.
        if connection is None or self.notice_pending:
            return
        try:
            self._test_connection(connection)
            valid, failure = True, ""
        except LLMUnavailable as error:
            valid, failure = False, str(error)
        with self._lock:
            if self.connection is not connection:
                return
            self._valid = valid
            self.check_error = failure
        from .pipeline import pipeline
        pipeline._pub_state()

    def _stream(self, url, headers, body, timeout):
        """The answer to a streamed request: ("line", text) for each server-sent
        line, or ("whole", payload) from a server that ignores "stream".

        httpx's timeout limits the wait for each piece, so a provider sending
        slowly could hold the caller for ever. The request is read on its own
        thread and `timeout` also limits the whole answer; what has arrived by
        then is all the caller gets, and ("cut", None) says so."""
        pieces, stop = queue.Queue(), threading.Event()

        def read():
            try:
                with self._client.stream("POST", url, headers=headers, json=body, timeout=timeout) as response:
                    if response.status_code >= 400:
                        response.read()  # the reason, for the caller to look at
                    response.raise_for_status()
                    if "text/event-stream" not in response.headers.get("content-type", ""):
                        response.read()
                        pieces.put(("whole", response.json()))
                    else:
                        for line in response.iter_lines():
                            if stop.is_set():
                                return
                            pieces.put(("line", line))
                pieces.put(("end", None))
            except Exception as error:
                pieces.put(("error", error))

        deadline = time.monotonic() + timeout
        threading.Thread(target=read, daemon=True, name="llm-stream").start()
        started = False
        try:
            while True:
                try:
                    kind, value = pieces.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    kind, value = "error", httpx.ReadTimeout("total time limit")
                if kind == "error":
                    if started and isinstance(value, httpx.TimeoutException):
                        yield "cut", None
                        return
                    raise value
                if kind == "end":
                    return
                started = started or kind == "line"
                yield kind, value
                if time.monotonic() > deadline:
                    yield "cut", None
                    return
        finally:
            stop.set()

    def _request(self, connection, system, user, max_tokens, timeout, json_mode, on_text=None, extra=None):
        headers = {}
        messages = [{"role": "user", "content": user}]
        body = {"model": connection.model, "messages": messages}
        if connection.provider in ("anthropic", "opencode_messages"):
            headers = {"x-api-key": connection.api_key, "anthropic-version": "2023-06-01"}
            body.update(system=system, max_tokens=max_tokens)
            path = "/messages"
        elif connection.provider == "opencode_responses":
            headers = {"Authorization": f"Bearer {connection.api_key}"}
            body = {"model": connection.model, "instructions": system, "input": user,
                    "max_output_tokens": max_tokens}
            path = "/responses"
        else:
            if connection.api_key:
                headers["Authorization"] = f"Bearer {connection.api_key}"
            messages.insert(0, {"role": "system", "content": system})
            token_field = "max_completion_tokens" if connection.provider == "openai" else "max_tokens"
            body[token_field] = max_tokens
            if json_mode and connection.provider != "compatible":
                body["response_format"] = {"type": "json_object"}
            path = "/chat/completions"
        body.update(extra or {})
        try:
            url = connection.base_url + path
            if on_text:
                body["stream"] = True
                if connection.provider == "openai":
                    body["stream_options"] = {"include_usage": True}
                answer = self._stream(url, headers, body, timeout)
                try:
                    first = next(answer, None)
                    if first is None or first[0] != "whole":
                        return self._read_stream(itertools.chain([first] if first else [], answer), on_text)
                    payload = first[1]  # a server that ignores "stream" answers in one piece
                finally:
                    answer.close()
            else:
                response = self._client.post(url, headers=headers, json=body, timeout=timeout)
                response.raise_for_status()
                payload = response.json()
            usage = payload.get("usage") or {}
            if connection.provider in ("anthropic", "opencode_messages"):
                text = "".join(block["text"] for block in payload["content"] if block["type"] == "text")
                tokens = (usage.get("input_tokens"), usage.get("output_tokens"), usage.get("cache_read_input_tokens"))
            elif connection.provider == "opencode_responses":
                text = "".join(part.get("text", "") for item in payload.get("output", [])
                               for part in item.get("content", []) if part.get("type") == "output_text")
                tokens = (usage.get("input_tokens"), usage.get("output_tokens"),
                          (usage.get("input_tokens_details") or {}).get("cached_tokens"))
            else:
                text = payload["choices"][0]["message"].get("content") or ""
                tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"),
                          (usage.get("prompt_tokens_details") or {}).get("cached_tokens"))
            return text.strip(), tuple(int(n or 0) for n in tokens)
        except httpx.HTTPStatusError as error:
            failure = LLMUnavailable(f"http_{error.response.status_code}")
            if on_text and error.response.status_code == 400:
                failure.about_streaming = bool(_STREAM_REFUSED.search(error.response.text))
            raise failure from None
        except httpx.TimeoutException:
            raise LLMUnavailable("timeout") from None
        except (httpx.RequestError, httpx.InvalidURL):
            raise LLMUnavailable("connection_error") from None
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise LLMUnavailable("invalid_response") from None

    def _read_stream(self, pieces, on_text):
        """Server-sent events of the three request formats."""
        text, tokens = "", [0, 0, 0]
        for kind, line in pieces:
            if kind == "cut":
                log.warning("AI answer cut off at its time limit after %d characters", len(text))
                self._tls.cut = True
                break
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            event = json.loads(data)
            kind = event.get("type")
            if kind in ("error", "response.failed") or event.get("error"):
                raise LLMUnavailable("stream_error")
            usage = event.get("usage") or (event.get("message") or {}).get("usage") \
                or (event.get("response") or {}).get("usage") or {}
            tokens[0] = usage.get("input_tokens") or usage.get("prompt_tokens") or tokens[0]
            tokens[1] = usage.get("output_tokens") or usage.get("completion_tokens") or tokens[1]
            delta = ""
            if kind == "content_block_delta":
                delta = (event.get("delta") or {}).get("text") or ""
            elif kind == "response.output_text.delta":
                delta = event.get("delta") or ""
            elif event.get("choices"):
                delta = (event["choices"][0].get("delta") or {}).get("content") or ""
            if delta:
                text += delta
                on_text(text)
        return text.strip(), tuple(int(n or 0) for n in tokens)

    def _ask(self, connection, system, user, max_tokens, timeout, json_mode, on_text, role):
        """One answer, with the thinking controls unless this provider refuses them."""
        fields, may_think = thinking_controls(connection) if role in _HURRIED else ({}, False)
        meeting = self._meeting()
        if self._refused_controls == (connection, meeting):
            fields, may_think = {}, False
        limit = max(max_tokens, _ROOM_TO_THINK) if may_think else max_tokens
        try:
            return self._send(connection, system, user, limit, timeout, json_mode, on_text, fields)
        except LLMUnavailable as error:
            if not fields or str(error) not in ("http_400", "http_422"):
                raise
        # Asked again as before. Remembered only if that works: the fault was then in what was added.
        answer = self._send(connection, system, user, max_tokens, timeout, json_mode, on_text, {})
        self._refused_controls = (connection, meeting)
        log.warning("AI provider refused the thinking controls; leaving them out for this meeting")
        return answer

    def _send(self, connection, system, user, max_tokens, timeout, json_mode, on_text, fields):
        request = (connection, system, user, max_tokens, timeout, json_mode)
        if on_text and self._no_stream != connection:
            try:
                return self._request(*request, on_text=on_text, extra=fields)
            except LLMUnavailable as error:
                if str(error) != "http_400":
                    raise
                # Ask plainly. Remember it only if the refusal was about streaming: a 400
                # can also mean, say, that this one request was too long.
                if getattr(error, "about_streaming", False):
                    self._no_stream = connection
        return self._request(*request, extra=fields)

    def _meeting(self):
        from .pipeline import pipeline
        return getattr(self._tls, "mid", None) or pipeline.meeting_id

    def chat(self, system, user, max_tokens=1200, timeout=None, role="answer", json_mode=False, on_text=None):
        connection = self.connection
        if connection is not None and not consent.ai_allowed(connection.provider, connection.base_url):
            raise LLMUnavailable("notice_required")
        if not self.available or connection is None:
            raise LLMUnavailable("missing_connection")
        start = time.monotonic()
        try:
            text, tokens = self._ask(connection, localization.prompt(system), user, max_tokens, timeout or 30,
                                     json_mode, on_text, role)
        except LLMUnavailable as error:
            if str(error) in {"http_401", "http_403", "http_404"}:
                with self._lock:
                    if self.connection is connection:
                        self._valid = False
                        self.check_error = str(error)
                from .pipeline import pipeline
                pipeline._pub_state()
            raise
        self._record(connection, role, tokens, int((time.monotonic() - start) * 1000))
        return text

    def chat_json(self, system, user, max_tokens=1800, timeout=None, role="answer", early=None):
        """`early` is (key, callback): the answer is streamed, and the callback gets the
        fields before `key` as soon as they are complete. It returns True once it has
        used them, after which the same request is never repeated."""
        on_text, used = None, []
        if early:
            key, callback = early

            def on_text(text):
                if not used:
                    head = _leading_object(text, key)
                    if head is not None and callback(head):
                        used.append(head)

        for _ in range(2):
            self._tls.cut = False
            extra = {"on_text": on_text} if on_text else {}
            raw = self.chat(system, user, max_tokens, timeout=timeout, role=role, json_mode=True, **extra)
            raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            try:
                return json.loads(raw)
            except ValueError:
                if used:
                    return used[0]
                if getattr(self._tls, "cut", False):
                    raise LLMUnavailable("timeout") from None  # asking again would take as long
                user += "\nReturn only valid JSON."
        log.warning("Invalid JSON from AI provider for %s", role)
        return None

    def set_meeting_ctx(self, mid):
        self._tls.mid = mid

    def _record(self, connection, role, tokens, ms):
        from . import db
        from .pipeline import pipeline

        try:
            n_in, n_out, cached = tokens
            db.insert("llm_calls", {"ts": time.time(), "meeting_id": getattr(self._tls, "mid", None) or pipeline.meeting_id,
                                    "role": role, "backend": connection.provider, "model": connection.model,
                                    "tokens_in": n_in, "tokens_out": n_out, "tokens_cached": cached,
                                    "latency_ms": ms, "cost_usd": 0})
        except Exception:
            log.warning("Unable to record local AI usage")
