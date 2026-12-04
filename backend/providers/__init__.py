"""AI provider adapters. Owned by the AI-providers developer.

The rest of the app only uses: get_adapter(), test_connection() and the types in base.py.
Provider records and keys come from ../provider_store.py.
"""
from ..provider_store import ProviderConfig
from .base import Adapter, ProviderError, Result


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
    return get_adapter(cfg).test()
