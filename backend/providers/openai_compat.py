"""Adapter for OpenAI-compatible chat APIs (OpenRouter, Gemini, Groq, custom). STUB."""
from .base import Adapter, ProviderError, Result


class OpenAICompatAdapter(Adapter):
    def complete_json(self, system: str, user: str, schema: dict, *, effort: str = "high",
                      max_tokens: int = 32000) -> Result:
        raise ProviderError("config", "This AI provider is not supported yet.")
