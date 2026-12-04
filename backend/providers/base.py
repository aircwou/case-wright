"""The adapter interface."""
from dataclasses import dataclass

from ..provider_store import ProviderConfig

# What went wrong, so the caller can decide to fail over, wait or stop.
ERROR_KINDS = ("auth", "rate_limit", "unavailable", "bad_output", "refused", "too_large", "config")


class ProviderError(Exception):
    """`message` is safe to show to users and to log: no keys, headers or response bodies."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


@dataclass
class Result:
    data: dict
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class Adapter:
    def __init__(self, cfg: ProviderConfig):
        self.cfg = cfg

    def complete_json(self, system: str, user: str, schema: dict, *, effort: str = "high",
                      max_tokens: int = 32000) -> Result:
        """Return a reply that matches `schema`, or raise ProviderError.
        `effort` is a hint only; adapters without such an option ignore it."""
        raise NotImplementedError

    def test(self) -> dict:
        """See providers.test_connection."""
        return {"ok": False, "error": "Connection testing is not implemented yet.", "model": self.cfg.model,
                "latency_ms": 0}
