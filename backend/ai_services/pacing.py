"""Staying inside AI rate limits: space calls out, and rest a provider that has just refused one.

Free models refuse calls that arrive back to back. State is per process. Spacing is per account (address and
API key), since a service counts all its models together; resting is per provider, model and key. Changing
any of them in the admin panel takes effect at once.
"""
import hashlib
import os
import threading
import time

FREE_MODEL_GAP = 6.0     # seconds between calls to a ":free" model: at most 10 a minute
DEFAULT_COOLDOWN = 30.0  # when the service gives no hint
MAX_COOLDOWN = 600.0
BAD_KEY_PAUSE = 900.0    # a rejected key is left alone: repeated bad sign-ins can get an account banned

_lock = threading.Lock()
_next_free: dict[tuple, float] = {}
_resting_until: dict[tuple, float] = {}
_blocked: dict[tuple, tuple[float, str]] = {}  # not to be called at all until then, and why


def _account(cfg) -> tuple:
    return cfg.base_url, hashlib.sha256(cfg.api_key.encode()).hexdigest()


def _key(cfg) -> tuple:
    return cfg.id, cfg.model, *_account(cfg)


def gap(cfg) -> float:
    """CASEWRIGHT_AI_MIN_GAP (seconds) applies to every provider; otherwise only free models are spaced."""
    value = os.getenv("CASEWRIGHT_AI_MIN_GAP", "").strip()
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            pass
    return FREE_MODEL_GAP if cfg.model.endswith(":free") else 0.0


def wait_turn(cfg) -> None:
    """Sleep until this provider may be called again, and reserve that slot."""
    key, spacing = _account(cfg), gap(cfg)
    if not spacing:
        return
    with _lock:
        now = time.monotonic()
        start = max(now, _next_free.get(key, 0.0))
        _next_free[key] = start + spacing
    if start > now:
        time.sleep(start - now)


def blocked_for(cfg) -> tuple[str, float] | None:
    """(why, seconds left) while this provider must not be called: the service named a time to wait, or
    rejected the key (which stops every model on that key). A new key or model is not blocked."""
    now = time.monotonic()
    with _lock:
        for key in (_key(cfg), _account(cfg)):
            until, why = _blocked.get(key, (0.0, ""))
            if until > now:
                return why, until - now
    return None


def finished(cfg, *, limited: bool, retry_after: float | None = None, bad_key: bool = False) -> None:
    key, account = _key(cfg), _account(cfg)
    with _lock:
        now = time.monotonic()
        if gap(cfg):
            _next_free[account] = max(_next_free.get(account, 0.0), now + gap(cfg))
        if limited:
            _resting_until[key] = now + min(retry_after or DEFAULT_COOLDOWN, MAX_COOLDOWN)
        else:
            _resting_until.pop(key, None)
        if bad_key:
            _blocked[account] = now + BAD_KEY_PAUSE, "auth"
        elif limited and retry_after:
            _blocked[key] = now + min(retry_after, MAX_COOLDOWN), "rate_limit"


def rested_first(chain: list) -> list:
    """The same providers, with any that are resting moved to the end (still tried if the others fail)."""
    now = time.monotonic()
    with _lock:
        return sorted(chain, key=lambda cfg: _resting_until.get(_key(cfg), 0.0) > now)
