"""AI provider adapters.

The rest of the app only uses: get_adapter(), test_connection() and the types in base.py.
Provider records and keys come from ../provider_store.py.
"""
import logging

from ...core import usage
from ..provider_store import ProviderConfig
from .base import Adapter, ProviderError  # ProviderError is used as providers.ProviderError


def get_adapter(cfg: ProviderConfig) -> Adapter:
    """OpenAI-compatible for openrouter, gemini, groq and custom; the Anthropic SDK for anthropic."""
    if cfg.kind == "anthropic":
        from .anthropic_adapter import AnthropicAdapter
        return AnthropicAdapter(cfg)
    from .openai_compat import OpenAICompatAdapter
    return OpenAICompatAdapter(cfg)


def test_connection(cfg: ProviderConfig) -> dict:
    """Try a tiny request. Never raises and never includes the key:
    {"ok": bool, "error": str, "model": str, "latency_ms": int}."""
    try:
        adapter = get_adapter(cfg)
        result = adapter.test()
    except Exception as e:
        return {"ok": False, "error": f"The test failed ({e.__class__.__name__}).", "model": cfg.model,
                "latency_ms": 0}
    record_attempts(cfg, adapter, task="test")
    return result


def record_attempts(cfg: ProviderConfig, adapter: Adapter, *, task: str, user_id: str = "",
                    case_id: str = "") -> None:
    """Write one usage record for each request the adapter sent. Never raises."""
    for a in adapter.attempts:
        try:
            usage.record(usage.AI_CALL, user_id=user_id, case_id=case_id, provider_id=cfg.id, model=a.model,
                         task=task, input_tokens=a.input_tokens, output_tokens=a.output_tokens, ok=a.ok,
                         error=a.error)
        except Exception as e:
            logging.getLogger("casewright.providers").error("Usage record failed: %s", e.__class__.__name__)
