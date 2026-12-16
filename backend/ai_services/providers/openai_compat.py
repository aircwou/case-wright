"""Adapter for OpenAI-compatible chat APIs (OpenRouter, Gemini, Groq, custom).

JSON-schema output is asked for first. If the model or endpoint rejects it, the request is sent
again with the schema written into the instructions. Every reply is checked either way.
"""
import json
import re
import time
from email.utils import parsedate_to_datetime

import httpx

from ...sources import fetch
from . import jsonout
from .base import Adapter, ProviderError, Reply

transport: httpx.BaseTransport | None = None  # tests put a fake here
READ_TIMEOUT = 300.0      # silence on the connection
TOTAL_TIMEOUT = 600.0     # whole reply
MAX_REPLY_BYTES = 5_000_000
# Groq's free plan counts the requested output against a small tokens-per-minute budget.
GROQ_DEFAULT_OUTPUT = 4000

_SCHEMA_WORDS = ("response_format", "json_schema", "structured", "schema", "requested parameters", "json mode")
_SIZE_WORDS = ("context length", "context_length", "context window", "too large", "too long",
               "maximum context", "reduce the length", "input token")


class OpenAICompatAdapter(Adapter):
    def __init__(self, cfg):
        super().__init__(cfg)
        self._use_schema = True

    def _send(self, system: str, user: str, schema: dict, *, effort: str, max_tokens: int) -> Reply:
        """`effort` is not sent: the option differs between providers and models."""
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        if self.cfg.kind == "custom":
            try:
                fetch.check_url(url, require_https=True)
            except fetch.FetchError as e:
                raise ProviderError("config", f"{self.cfg.name}: {e}")
        if self._use_schema:
            status, headers, payload = self._post(url, self._body(system, user, schema, max_tokens))
            code, detail = _error_of(status, payload)
            if not self._schema_rejected(code, detail):
                return self._reply(code, detail, headers, payload)
            self._use_schema = False
            self._note(self.cfg.model, 0, 0, "Structured output was not accepted; asking in plain text.")
        status, headers, payload = self._post(url, self._body(system, user, schema, max_tokens))
        code, detail = _error_of(status, payload)
        return self._reply(code, detail, headers, payload)

    def _body(self, system: str, user: str, schema: dict, max_tokens: int) -> dict:
        if not self._use_schema:
            system = f"{system}\n\n{jsonout.instruction(schema)}"
        groq = self.cfg.kind == "groq"
        body = {
            "model": self.cfg.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_completion_tokens" if groq else "max_tokens":
                self._output_limit(max_tokens, GROQ_DEFAULT_OUTPUT if groq else None),
        }
        if self._use_schema:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "reply", "strict": True, "schema": schema}}
            if self.cfg.kind == "openrouter":
                body["provider"] = {"require_parameters": True}  # only endpoints that honour the schema
        return body

    def _post(self, url: str, body: dict) -> tuple[int, httpx.Headers, object]:
        name = self.cfg.name
        deadline = time.monotonic() + TOTAL_TIMEOUT
        via = transport
        if via is None and self.cfg.kind == "custom":
            via = fetch.GuardedTransport(TOTAL_TIMEOUT)
        try:
            with httpx.Client(transport=via, follow_redirects=False,
                              timeout=httpx.Timeout(READ_TIMEOUT, connect=15.0)) as client:
                with client.stream("POST", url, json=body,
                                   headers={"Authorization": f"Bearer {self.cfg.api_key}"}) as r:
                    raw = bytearray()
                    for chunk in r.iter_bytes():
                        raw += chunk
                        if len(raw) > MAX_REPLY_BYTES:
                            raise ProviderError("bad_output", f"The reply from {name} was too large.")
                        if time.monotonic() > deadline:
                            raise ProviderError("unavailable", f"{name} took too long to answer.")
                    status, headers = r.status_code, r.headers
        except fetch.FetchError as e:
            raise ProviderError("config", f"{name}: {e}")
        except httpx.HTTPError as e:
            raise ProviderError("unavailable", f"Couldn't reach {name} ({e.__class__.__name__}).")
        except httpx.InvalidURL:
            raise ProviderError("config", f"The address set for {name} is not valid.")
        try:
            payload = json.loads(bytes(raw).decode("utf-8", errors="replace").strip())
        except (json.JSONDecodeError, RecursionError):
            payload = None
        return status, headers, payload

    def _schema_rejected(self, code: int, detail: str) -> bool:
        if code == 404 and self.cfg.kind == "openrouter":
            return True  # "no endpoint supports the requested parameters"
        return code in (400, 404, 422) and any(w in detail for w in _SCHEMA_WORDS)

    def _reply(self, code: int, detail: str, headers: httpx.Headers, payload) -> Reply:
        """`detail` is the provider's error text: used to classify, never repeated."""
        name = self.cfg.name
        if 300 <= code < 400:
            raise ProviderError("config", f"{name} redirected the request. Check its address.")
        if code in (401, 403) or (code == 400 and "api key" in detail):
            raise ProviderError("auth", f"{name} rejected the API key.")
        if code == 429:
            raise ProviderError("rate_limit", f"{name} has reached its usage limit.",
                                retry_after=_retry_after(headers, payload))
        if code == 402:
            wait = _retry_after(headers, payload)
            raise ProviderError("rate_limit" if wait else "config",
                                f"{name} has no credit left for this request.", retry_after=wait)
        if code == 413 or (code in (400, 422) and any(w in detail for w in _SIZE_WORDS)):
            raise ProviderError("too_large", f"The request was too large for {name}.")
        if code in (408, 409) or code >= 500:
            raise ProviderError("unavailable", f"{name} is not available right now (error {code}).",
                                retry_after=_retry_after(headers, payload))
        if code == 404:
            raise ProviderError("config", f"{name} has nothing available for the model {self.cfg.model}. Check the "
                                          "model name and the account's privacy settings.")
        if code >= 400:
            raise ProviderError("config", f"{name} refused the request (error {code}). Check the model name and limits.")

        choice = _first_choice(payload)
        if choice is None:
            raise ProviderError("unavailable", f"{name} sent an empty or unreadable answer.")
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        tokens = {"input_tokens": _count(usage.get("prompt_tokens")),
                  "output_tokens": _count(usage.get("completion_tokens"))}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        finish = choice.get("finish_reason")
        if finish == "content_filter" or message.get("refusal"):
            raise ProviderError("refused", f"{name} declined this request.", **tokens)
        if finish == "length":
            raise ProviderError("bad_output", f"The answer from {name} was cut off at its length limit.", **tokens)
        if finish == "error" or choice.get("error"):
            raise ProviderError("unavailable", f"{name} stopped with an error.", **tokens)
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        return Reply(content if isinstance(content, str) else "", str(payload.get("model") or self.cfg.model)[:200],
                     **tokens)


def _error_of(status: int, payload) -> tuple[int, str]:
    """(status code, lower-case error text). Some services report errors inside a 200 reply, and
    Gemini may wrap the error object in a list."""
    if isinstance(payload, list):
        payload = payload[0] if payload else None
    error = payload.get("error") if isinstance(payload, dict) else None
    if not error:
        return status, ""
    if status == 200:
        code = error.get("code") if isinstance(error, dict) else None
        status = code if isinstance(code, int) and 400 <= code < 600 else 502
    return status, json.dumps(error).lower()[:4000]


def _first_choice(payload) -> dict | None:
    choices = payload.get("choices") if isinstance(payload, dict) else None
    return choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None


def _count(v) -> int:
    return v if isinstance(v, int) and v >= 0 else 0


def _retry_after(headers: httpx.Headers, payload) -> float | None:
    """Seconds to wait, from whichever hint the service gave."""
    value = (headers.get("retry-after") or "").strip()
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
            except (TypeError, ValueError):
                pass
    text = json.dumps(payload) if payload is not None else ""
    m = re.search(r'"retryDelay": "(\d+(?:\.\d+)?)s"', text)  # Gemini
    if m:
        return float(m.group(1))
    reset = headers.get("x-ratelimit-reset")  # OpenRouter: a time in epoch milliseconds
    if not reset:
        m = re.search(r'"X-RateLimit-Reset": "?(\d+)', text)
        reset = m.group(1) if m else None
    try:
        at = float(reset)
    except (TypeError, ValueError):
        return None
    if at > 1e12:
        at /= 1000
    return max(0.0, at - time.time()) if at > 1e9 else None
