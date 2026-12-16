"""Daily request limits, so that the app moves to another provider before a service refuses it.

Requests are counted from the usage records over a rolling 24 hours, refused ones included. Entries
that share an API key share one count, and the smallest limit set on any of them applies to all.
"""
from ..core import db, settings, usage
from . import provider_store

DAY = 86400


def _requests(pid: str) -> tuple[list[float], int | None]:
    """(times of the account's requests in the last day, oldest first; its limit)."""
    ids = provider_store.sharing_account(pid)
    marks = ",".join("?" * len(ids))
    rows = db.q(f"SELECT created_at FROM usage WHERE kind=? AND created_at>=? AND provider_id IN ({marks}) "
                "ORDER BY created_at", (usage.AI_CALL, db.now() - DAY, *ids))
    budgets = settings.get("provider_budgets")
    limits = [budgets[i] for i in ids if i in budgets]
    return [r["created_at"] for r in rows], min(limits) if limits else None


def status(pid: str) -> dict:
    """For the admin panel: the account's requests in the last day and the limit that applies to it."""
    times, limit = _requests(pid)
    return {"used_today": len(times), "limit_in_force": limit}


def wait_for(pid: str) -> float | None:
    """None if the provider may be called; otherwise the seconds until it may be again."""
    if not pid or not settings.get("provider_budgets"):
        return None
    times, limit = _requests(pid)
    if limit is None or len(times) < limit:
        return None
    return max(times[len(times) - limit] + DAY - db.now(), 1.0)
