"""The only route to an AI model: choosing providers, calling them, failing over and recording usage.

Callers ask for JSON matching a schema (call_json). Which service answers comes from the
administrator's lists, read afresh on every call. What is asked for lives in ai.py.
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import Callable

from . import budgets, free_limits, pacing, provider_store, providers
from .. import config
from ..core import settings

log = logging.getLogger("casewright.llm")

NOT_SET_UP = ("No AI service is set up for this yet. Please ask the administrator to add an AI provider "
              "(or to turn on demo mode).")
# Providers of these kinds are only ever used to screen news.
SCREENING_ONLY_KINDS = ("groq",)


class AIError(Exception):
    """The message is safe to show to users. `kind` is a providers error kind ("" if not known);
    rate_limit and unavailable mean that trying again later may work."""

    def __init__(self, message: str, kind: str = "", retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


_attribution: ContextVar[dict | None] = ContextVar("ai_attribution", default=None)
answered_by: ContextVar[dict | None] = ContextVar("aianswered_by", default=None)


@contextmanager
def attribution(*, user_id: str = "", case_id: str = ""):
    """Say who the AI calls inside this block are for, so usage can be recorded against them."""
    token = _attribution.set({"user_id": user_id, "case_id": case_id})
    try:
        yield
    finally:
        _attribution.reset(token)


def attributed_to() -> dict:
    return _attribution.get() or {"user_id": "", "case_id": ""}


def _env_provider(task: str) -> provider_store.ProviderConfig:
    return provider_store.ProviderConfig(
        id="", name="Anthropic", kind="anthropic", base_url="",
        model=config.SCREEN_MODEL if task == "screening" else config.MODEL, api_key="")


def _chain(task: str, job: str = "") -> list[provider_store.ProviderConfig]:
    """The providers to try for a task, read afresh so that changes apply to the next call.
    A case-writing `job` tries its own providers first, then the rest of the writing order."""
    def allowed(chain):
        return [p for p in chain if p.kind not in SCREENING_ONLY_KINDS]

    def writing():
        return allowed(provider_store.chain("writing"))

    if task == "screening":
        found = provider_store.chain("screening") or writing()
    else:
        found = writing()
        if job:
            first = allowed(provider_store.chain_of(settings.get("job_routes").get(job, [])))
            taken = {p.id for p in first}
            found = first + [p for p in found if p.id not in taken]
    if not found and config.has_ai_credentials() and not provider_store.has_usable("writing"):
        found = [_env_provider(task)]
    return found


def public_info() -> dict:
    """What /api/status says about the AI: the model label and who receives users' material."""
    names: list[str] = []
    model = config.MODEL
    if not settings.demo_mode():
        drafting = _chain("writing", "drafting")
        if drafting:
            model = drafting[0].model or drafting[0].name
        chains = [_chain("writing", job) for job in settings.JOBS] + [_chain("screening")]
        for p in (p for chain in chains for p in chain):
            if p.name not in names:
                names.append(p.name)
    return {"model": model, "providers": names}


def _failure(errors: list[providers.ProviderError]) -> AIError:
    """One message for the user after every provider has failed."""
    waitable = [e for e in errors if e.kind in ("rate_limit", "unavailable")]
    if waitable:
        hints = [e.retry_after for e in waitable if e.retry_after is not None]
        limited = any(e.kind == "rate_limit" for e in waitable)
        message = ("The AI services have reached their usage limit. Please try again later." if limited else
                   "The AI services are not available right now. Please try again in a few minutes.")
        return AIError(message, "rate_limit" if limited else "unavailable", min(hints) if hints else None)
    last = errors[-1]
    advice = {
        "auth": "Please ask the administrator to check the AI provider settings.",
        "config": "Please ask the administrator to check the AI provider settings.",
        "too_large": "Try a shorter source, or ask the administrator to check the provider's size limits.",
        "refused": "Try a different source or adjust the context.",
        "bad_output": "Please try again.",
    }.get(last.kind, "Please try again.")
    return AIError(f"{last} {advice}", last.kind)


def call_json(system: str, user: str, schema: dict, *, task: str = "writing", job: str = "",
              model: str | None = None, effort: str = "high", max_tokens: int = 32000,
              check: Callable[[dict], list[str]] | None = None) -> dict:
    """One AI call that must return JSON matching `schema`. The pipeline's only route to a model.
    `task` is "writing" or "screening" and `job` one of settings.JOBS; together they select the
    provider chain. Providers are tried in order, skipping any that has used its daily limit.
    `check(data)` returns problems that make the reply unusable, such as empty required parts.
    `model` overrides the configured model for Anthropic only (model names differ elsewhere)."""
    chain = _chain(task, job)
    if not chain:
        raise AIError(NOT_SET_UP, "config")
    who = attributed_to()
    errors: list[providers.ProviderError] = []
    for cfg in pacing.rested_first(free_limits.rotate(chain)):
        if model and cfg.kind == "anthropic":
            cfg = replace(cfg, model=model)
        if cfg.max_input_chars and len(system) + len(user) > cfg.max_input_chars:
            errors.append(providers.ProviderError("too_large", f"The material is too long for {cfg.name}."))
            continue
        wait = budgets.wait_for(cfg.id)
        if wait is not None:
            errors.append(providers.ProviderError(
                "rate_limit", f"{cfg.name} has reached its daily request limit.", retry_after=wait))
            continue
        blocked = pacing.blocked_for(cfg)
        if blocked:
            why, left = blocked
            errors.append(providers.ProviderError(why, f"{cfg.name} rejected the API key.") if why == "auth" else
                          providers.ProviderError(why, f"{cfg.name} has reached its usage limit.", retry_after=left))
            continue
        full = free_limits.reserve(cfg, (len(system) + len(user)) // 4)  # about 4 characters a token
        if full is not None:
            errors.append(providers.ProviderError(
                "rate_limit", f"{cfg.name} has reached its usage limit.", retry_after=full))
            continue
        adapter = None
        pacing.wait_turn(cfg)
        try:
            adapter = providers.get_adapter(cfg)
            result = adapter.complete_json(system, user, schema, effort=effort, max_tokens=max_tokens,
                                           **({"check": check} if check else {}))
        except providers.ProviderError as e:
            error = e
        except Exception as e:  # only the class name: the text could hold request details
            log.error("Provider %s failed unexpectedly: %s", cfg.name, e.__class__.__name__)
            error = providers.ProviderError("unavailable", f"{cfg.name} could not be used.")
        else:
            error = None
        pacing.finished(cfg, limited=error is not None and error.kind in ("rate_limit", "unavailable"),
                        retry_after=error.retry_after if error else None,
                        bad_key=error is not None and error.kind == "auth")
        if adapter is not None:
            providers.record_attempts(cfg, adapter, task=task, **who)
        if error is None:
            answered_by.set({"provider": cfg.name, "model": result.model})
            return result.data
        log.warning("AI provider %s: %s (%s)", cfg.name, error.kind, error)
        errors.append(error)
    raise _failure(errors)


# Waits before trying again while someone is watching the screen. Longer limits are reported to them.
INTERACTIVE_WAITS = (8, 20)


def patiently(call: Callable[[], dict]) -> dict:
    """Run an AI call made for a waiting user, sitting out a short limit or outage."""
    for default in INTERACTIVE_WAITS:
        try:
            return call()
        except AIError as e:
            wait = default if e.retry_after is None else e.retry_after + 1
            if e.kind not in ("rate_limit", "unavailable") or wait > max(INTERACTIVE_WAITS) + 1:
                raise
            time.sleep(wait)
    return call()
