"""Optional paid adapter for Anthropic. STUB: the working call is still in ai.call_json."""
from .base import Adapter, ProviderError, Result


class AnthropicAdapter(Adapter):
    def complete_json(self, system: str, user: str, schema: dict, *, effort: str = "high",
                      max_tokens: int = 32000) -> Result:
        raise ProviderError("config", "This AI provider is not supported yet.")
