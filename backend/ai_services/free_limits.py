"""Published free-tier limits, and the turn-taking that keeps the app inside them.

Both services count each model separately. The numbers are from the Google AI Studio and Groq limit pages
(December 2026): change them here when the services do. Models not listed are not limited here.
"""
import threading
import time

from ..core import db, usage

DAY = 86400

# (kind, model): (tier, requests/minute, tokens/minute, requests/day, tokens/day or None)
# Models of one tier take turns; a lower tier number is the better model.
LIMITS = {
    ("gemini", "gemini-4-hydrogen"): (1, 5, 250_000, 20, None),
    ("gemini", "gemini-3.8-flash"): (1, 5, 250_000, 20, None),
    ("gemini", "gemini-3.6-flash"): (1, 5, 250_000, 20, None),
    ("gemini", "gemini-3-flash-preview"): (1, 5, 250_000, 20, None),
    ("gemini", "gemini-3.5-flash-lite"): (2, 15, 250_000, 500, None),
    ("gemini", "gemini-3.1-flash-lite"): (2, 15, 250_000, 500, None),
    ("groq", "openai/gpt-oss-20b"): (3, 10, 8_000, 100, 200_000),
    ("groq", "openai/gpt-oss-120b"): (3, 10, 8_000, 100, 200_000),
}

_lock = threading.Lock()
_recent: dict[str, list[tuple[float, int]]] = {}  # provider id -> (time, tokens) of calls in the last minute
_last_used: dict[str, float] = {}


def rotate(chain: list) -> list:
    """The same chain, with models of one tier reordered among their places: least recently used first."""
    out = list(chain)
    tiers: dict[int, list[int]] = {}
    for i, cfg in enumerate(chain):
        if (cfg.kind, cfg.model) in LIMITS:
            tiers.setdefault(LIMITS[cfg.kind, cfg.model][0], []).append(i)
    with _lock:
        for places in tiers.values():
            turn = sorted((chain[i] for i in places), key=lambda c: _last_used.get(c.id, 0.0))
            for i, cfg in zip(places, turn):
                out[i] = cfg
    return out


def reserve(cfg, tokens: int) -> float | None:
    """None, and the call is counted, if this model may be called now; else the seconds until it may be."""
    limits = LIMITS.get((cfg.kind, cfg.model))
    if not limits:
        return None
    _, rpm, tpm, rpd, tpd = limits
    since = db.now() - DAY
    rows = db.q("SELECT created_at, input_tokens + output_tokens AS n FROM usage WHERE kind=? AND provider_id=? "
                "AND created_at>=? ORDER BY created_at", (usage.AI_CALL, cfg.id, since))
    if len(rows) >= rpd or (tpd and sum(r["n"] for r in rows) >= tpd):
        return max(rows[0]["created_at"] - since, 1.0)
    now = time.monotonic()
    with _lock:
        window = _recent[cfg.id] = [(t, n) for t, n in _recent.get(cfg.id, []) if now - t < 60]
        # A single request larger than the token limit is let through: waiting would never help it.
        if len(window) >= rpm or (window and sum(n for _, n in window) + tokens > tpm):
            return max(60 - (now - window[0][0]), 1.0)
        window.append((now, tokens))
        _last_used[cfg.id] = now
    return None
