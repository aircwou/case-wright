"""Optional paid adapter for Anthropic, using its SDK.

With a key from the admin panel the call goes to that provider's address; without one (the
environment-variable setup) the SDK reads ANTHROPIC_API_KEY itself.
"""
from .base import Adapter, ProviderError, Reply

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicAdapter(Adapter):
    def _client(self):
        import anthropic
        options = {"max_retries": 3}
        if self.cfg.api_key:
            options.update(api_key=self.cfg.api_key, base_url=self.cfg.base_url,
                           http_client=anthropic.DefaultHttpxClient(follow_redirects=False))
        return anthropic.Anthropic(**options)

    def _send(self, system: str, user: str, schema: dict, *, effort: str, max_tokens: int) -> Reply:
        import anthropic
        name = self.cfg.name
        try:
            with self._client() as client, client.beta.messages.stream(
                model=self.cfg.model,
                max_tokens=self._output_limit(max_tokens),
                system=system,
                messages=[{"role": "user", "content": user}],
                thinking={"type": "adaptive"},
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                msg = stream.get_final_message()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise ProviderError("auth", f"{name} rejected the API key.")
        except anthropic.RateLimitError as e:
            try:
                wait = float(e.response.headers.get("retry-after"))
            except (TypeError, ValueError, AttributeError):
                wait = None
            raise ProviderError("rate_limit", f"{name} has reached its usage limit.", retry_after=wait)
        except anthropic.APIStatusError as e:
            kind = "too_large" if e.status_code == 413 else "unavailable" if e.status_code >= 500 else "config"
            raise ProviderError(kind, f"{name} returned an error ({e.status_code}).")
        except anthropic.APIConnectionError:
            raise ProviderError("unavailable", f"Couldn't reach {name}.")
        except anthropic.AnthropicError as e:
            raise ProviderError("config", f"{name} could not be used ({e.__class__.__name__}).")

        usage = getattr(msg, "usage", None)
        tokens = {"input_tokens": getattr(usage, "input_tokens", 0) or 0,
                  "output_tokens": getattr(usage, "output_tokens", 0) or 0}
        if msg.stop_reason == "refusal":
            raise ProviderError("refused", f"{name} declined this request.", **tokens)
        if msg.stop_reason == "max_tokens":
            raise ProviderError("bad_output", f"The answer from {name} was cut off at its length limit.", **tokens)
        text = next((b.text for b in msg.content if b.type == "text"), "")
        return Reply(text, getattr(msg, "model", None) or self.cfg.model, **tokens)
