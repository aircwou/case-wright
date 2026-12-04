"""Security helpers shared by the routes. Owned by the accounts-and-security developer.

This is a minimal working version: the signatures are the contract (see CONTRACTS).
"""
import threading
import time
from collections import deque

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request

from . import auth, db

ADMIN_COOKIE = "cw_admin"
REAUTH_SECONDS = 5 * 60

_hits: dict[str, deque] = {}
_hits_lock = threading.Lock()


def app_kwargs() -> dict:
    """Extra arguments for FastAPI(...), e.g. turning off the API docs in production."""
    return {}


def install(app: FastAPI) -> None:
    """Add security middleware (headers, Origin check)."""


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def rate_limit(key: str, limit: int, window_seconds: float) -> None:
    """Count one attempt for `key`; raise 429 once more than `limit` happen within the window."""
    now = time.monotonic()
    with _hits_lock:
        hits = _hits.setdefault(key, deque())
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            wait = int(hits[0] + window_seconds - now) + 1 if hits else int(window_seconds)
            raise HTTPException(429, "Too many attempts. Please wait a little and try again.",
                                headers={"Retry-After": str(wait)})
        hits.append(now)


def reset_rate_limits() -> None:
    with _hits_lock:
        _hits.clear()


def require_admin(cw_admin: str | None = Cookie(default=None)) -> dict:
    """The signed-in administrator, from an admin session. 403 for everyone else.
    Returns the fields of auth.session_for plus "token" (for mark_reauth / end_session)."""
    s = auth.session_for(cw_admin, kind="admin")
    if not s or s["role"] != "admin":
        raise HTTPException(403, "Administrator sign-in required.")
    return {**s, "token": cw_admin}


def require_recent_auth(admin: dict = Depends(require_admin)) -> dict:
    """An administrator who re-entered their password in the last few minutes."""
    if not admin["reauth_at"] or admin["reauth_at"] < db.now() - REAUTH_SECONDS:
        raise HTTPException(403, "Please enter your password again.", headers={"X-Reauth-Required": "1"})
    return admin


def audit(action: str, *, actor: dict | None = None, target: str = "", detail: dict | None = None,
          request: Request | None = None) -> None:
    """Write one audit entry. `detail` must never contain passwords, keys, codes or tokens."""
    actor = actor or {}
    db.ex("""INSERT INTO audit_log (created_at,actor_id,actor_email,action,target,detail,ip)
             VALUES (?,?,?,?,?,?,?)""",
          (db.now(), actor.get("id", ""), actor.get("email", ""), action[:80], str(target)[:200],
           db.dumps(detail or {})[:2000], client_ip(request) if request else ""))
