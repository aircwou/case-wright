"""The adapter interface, and the validate-and-retry loop both adapters share."""
import time
from dataclasses import dataclass

from ..provider_store import ProviderConfig
from . import jsonout

class ProviderError(Exception):
    """`message` is safe to show to users and to log: no keys, headers or response bodies.
    `kind` says what went wrong, so the caller can fail over, wait or stop: auth, rate_limit,
    unavailable, bad_output, refused, too_large or config."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None,
                 input_tokens: int = 0, output_tokens: int = 0):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


@dataclass
class Result:
    data: dict
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Reply:
    """The raw text of one request, before it is checked."""
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Attempt:
    """One request that was sent, for the usage records."""
    model: str
    input_tokens: int
    output_tokens: int
    ok: bool
    error: str = ""


class Adapter:
    def __init__(self, cfg: ProviderConfig):
        self.cfg = cfg
        self.attempts: list[Attempt] = []

    def complete_json(self, system: str, user: str, schema: dict, *, effort: str = "high",
                      max_tokens: int = 32000, check=None) -> Result:
        """Return a reply that matches `schema`, or raise ProviderError.
        `check(data)` may list further problems with the content (field names only, never reply text).
        `effort` is a hint only; adapters without such an option ignore it.
        A reply that does not match is asked for once more, with the problems listed."""
        self.attempts = []
        if not self.cfg.model:
            raise ProviderError("config", f"No model is set for {self.cfg.name}.")
        prompt, tokens_in, tokens_out = user, 0, 0
        for _ in range(2):
            try:
                reply = self._send(system, prompt, schema, effort=effort, max_tokens=max_tokens)
            except ProviderError as e:
                self._note(self.cfg.model, e.input_tokens, e.output_tokens, str(e))
                raise
            tokens_in += reply.input_tokens
            tokens_out += reply.output_tokens
            data, problems = jsonout.read(reply.text, schema)
            if not problems and check:
                problems = check(data)[:8]
            if not problems:
                self._note(reply.model, reply.input_tokens, reply.output_tokens)
                return Result(data, reply.model, tokens_in, tokens_out)
            self._note(reply.model, reply.input_tokens, reply.output_tokens,
                       "The reply did not match the required format.")
            prompt = (f"{user}\n\nYour previous reply could not be used: {'; '.join(problems)}.\n"
                      f"{jsonout.instruction(schema)}")
        raise ProviderError("bad_output", f"{self.cfg.name} returned an unreadable response.",
                            input_tokens=tokens_in, output_tokens=tokens_out)

    def _note(self, model: str, input_tokens: int, output_tokens: int, error: str = "") -> None:
        self.attempts.append(Attempt(model, input_tokens, output_tokens, not error, error))

    def _output_limit(self, max_tokens: int, default_cap: int | None = None) -> int:
        cap = self.cfg.max_output_tokens or default_cap
        return min(max_tokens, cap) if cap else max_tokens

    def _send(self, system: str, user: str, schema: dict, *, effort: str, max_tokens: int) -> Reply:
        raise NotImplementedError

    def test(self) -> dict:
        """See providers.test_connection."""
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                  "additionalProperties": False}
        start, model, error = time.monotonic(), self.cfg.model, ""
        try:
            # Reasoning models spend output tokens before answering, so don't set this very low.
            model = self.complete_json("You are a connection test.", "Reply with ok set to true.", schema,
                                       effort="low", max_tokens=2000).model
        except ProviderError as e:
            error = str(e)
        except Exception as e:
            error = f"The test failed ({e.__class__.__name__})."
        return {"ok": not error, "error": error, "model": model,
                "latency_ms": int((time.monotonic() - start) * 1000)}
