"""Security helpers shared by the routes."""
import ipaddress
import logging
import math
import os
import threading
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from urllib.parse import urlsplit

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection

from ..accounts import auth
from .. import config
from ..core import db, settings, usage
from . import assets, limits

log = logging.getLogger("casewright.security")

ADMIN_COOKIE = "cw_admin"
REAUTH_SECONDS = 5 * 60

CSP = ("default-src 'self'; script-src 'self' " + assets.FORWARD_CSP_SOURCE + "; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
       "form-action 'self'")
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_DEFAULT_PORTS = {"http": 80, "https": 443}
_MAX_KEYS = 20_000
_KNOWN_SECONDS = 30 * 86400

_hits: dict[str, deque] = {}  # key -> times at which each counted attempt expires
_known: dict[tuple[str, str], float] = {}  # (account, address) that signed in -> until when it is remembered
_hits_lock = threading.Lock()


# --------------------------------------------------------------------------- middleware

def app_kwargs() -> dict:
    """Extra arguments for FastAPI(...): no public API docs in production."""
    if config.is_production():
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


def _origin_parts(url: str, scheme: str | None = None) -> tuple[str, int] | None:
    """(host, port) of an origin or Host header, or None if it can't be read."""
    try:
        u = urlsplit(url if scheme is None else f"{scheme}://{url}")
        if u.scheme not in _DEFAULT_PORTS or not u.hostname:
            return None
        return u.hostname.lower(), u.port or _DEFAULT_PORTS[u.scheme]
    except ValueError:
        return None


def _origin_allowed(headers: Headers) -> bool:
    """A browser's Origin must be this site. Absent is fine (cron, scripts)."""
    origin = headers.get("origin")
    if origin is None:
        return True
    parts = _origin_parts(origin)
    if parts is None:  # includes "null"
        return False
    if parts == _origin_parts(headers.get("host", ""), urlsplit(origin).scheme.lower()):
        return True
    base = urlsplit(config.BASE_URL)
    return urlsplit(origin).scheme.lower() == base.scheme.lower() and parts == _origin_parts(config.BASE_URL)


async def _refuse_unsigned(scope) -> JSONResponse | None:
    """401 unless the request carries a live user session (the route still applies its own checks)."""
    conn = HTTPConnection(scope)
    token = auth.request_token(conn.cookies.get("cw_session"), conn.headers.get("authorization"))
    if not token:
        return JSONResponse({"detail": "Please sign in."}, 401)
    if not await run_in_threadpool(auth.session_for, token):
        return JSONResponse({"detail": "Your session has expired. Please sign in again."}, 401)
    return None


class _SecurityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def send_with_headers(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                h = MutableHeaders(scope=message)
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "no-referrer"
                h["Content-Security-Policy"] = CSP
                if config.is_production():
                    h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            await send(message)

        if scope["method"] in _UNSAFE_METHODS and not _origin_allowed(Headers(scope=scope)):
            refused = JSONResponse({"detail": "This request came from another website and was refused."}, 403)
            return await refused(scope, receive, send_with_headers)
        if scope["method"] == "POST" and scope["path"].rstrip("/") == limits.UPLOAD_PATH:
            # Checked here, before the body is read: an upload is large and nobody anonymous may send one.
            refusal = await _refuse_unsigned(scope)
            if refusal:
                return await refusal(scope, receive, send_with_headers)
        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            if not started:  # so that error pages carry the headers too; the error is still logged
                await JSONResponse({"detail": "Something went wrong."}, 500)(scope, receive, send_with_headers)
            raise


def install(app: FastAPI) -> None:
    """Add security headers and the Origin check, and clear out old sessions at start-up."""
    app.add_middleware(_SecurityMiddleware)
    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        async with inner(a) as state:  # the app's own start-up opens the database first
            auth.purge_sessions()
            yield state

    app.router.lifespan_context = lifespan


# --------------------------------------------------------------------------- addresses and limits

def client_ip(request: Request) -> str:
    """The caller's address. Behind N trusted proxies, the Nth value from the right of
    X-Forwarded-For (CASEWRIGHT_TRUSTED_PROXY_HOPS=N); values further left can be forged."""
    peer = request.client.host if request.client else ""
    try:
        hops = int(os.getenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", "0") or 0)
    except ValueError:
        hops = 0
    chain = [p.strip() for p in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if p.strip()]
    if hops <= 0:
        if chain and config.is_production():
            _warn_proxy("A proxy is forwarding requests but CASEWRIGHT_TRUSTED_PROXY_HOPS is 0: all users "
                        "share one address for rate limits.")
        return peer
    if len(chain) < hops:
        _warn_proxy("CASEWRIGHT_TRUSTED_PROXY_HOPS is higher than the number of forwarded addresses: all users "
                    "may share one address for rate limits.")
        return peer
    try:
        return str(ipaddress.ip_address(chain[-hops]))
    except ValueError:
        return peer


_warned: set[str] = set()


def _warn_proxy(message: str) -> None:
    if message not in _warned:  # once per process
        _warned.add(message)
        log.warning("%s See step 7 of the free hosting guide in docs/DEPLOYMENT.md.", message)


def ip_key(request: Request) -> str:
    """The address as used in rate limits. One IPv6 subscriber controls a whole /64, so those are
    counted together."""
    address = client_ip(request)
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.IPv6Network((int(ip) >> 64 << 64, 64)))
    return str(ip)


def _make_room(now: float) -> None:
    """Bound the memory an attacker can use: drop expired keys, then those with the fewest attempts,
    so that inventing many keys does not wipe a count that is close to its limit."""
    for k in [k for k, v in _hits.items() if not v or v[-1] <= now]:
        del _hits[k]
    if len(_hits) >= _MAX_KEYS:
        for k in sorted(_hits, key=lambda k: len(_hits[k]))[:max(1, _MAX_KEYS // 10)]:
            del _hits[k]


def rate_limit(key: str, limit: int, window_seconds: float) -> float:
    """Count one attempt for `key`; raise 429 once more than `limit` happen within the window.
    Returns a ticket that rate_refund() accepts, for limits that only count failures."""
    now = time.monotonic()
    with _hits_lock:
        if key not in _hits and len(_hits) >= _MAX_KEYS:
            _make_room(now)
        hits = _hits.setdefault(key, deque())
        while hits and hits[0] <= now:
            hits.popleft()
        if len(hits) >= limit:
            wait = int(hits[0] - now) + 1 if hits else int(window_seconds)
            raise HTTPException(429, "Too many attempts. Please wait a little and try again.",
                                headers={"Retry-After": str(wait)})
        hits.append(now + window_seconds)
        return now + window_seconds


def rate_refund(key: str, ticket: float) -> None:
    """Take back one counted attempt (it turned out to be a success)."""
    with _hits_lock:
        try:
            _hits[key].remove(ticket)
        except (KeyError, ValueError):
            pass


def remember_signin(account: str, address: str) -> None:
    with _hits_lock:
        _known.pop((account, address), None)
        while len(_known) >= _MAX_KEYS:
            del _known[next(iter(_known))]
        _known[(account, address)] = time.monotonic() + _KNOWN_SECONDS


def recent_signin(account: str, address: str) -> bool:
    """Has this account signed in successfully from this address lately? Such an address is not held
    back by the account-wide limit, which strangers can fill."""
    with _hits_lock:
        return _known.get((account, address), 0) > time.monotonic()


def reset_rate_limits() -> None:
    with _hits_lock:
        _hits.clear()
        _known.clear()


# --------------------------------------------------------------------------- slow work

# Source reads, scans and AI revisions run for a long time in the same thread pool that serves
# every other request, so only a few of each group may run at once.
SLOTS_TOTAL = 4
SLOTS_PER_USER = 1
_busy: dict[str, dict[str, int]] = {}
_busy_lock = threading.Lock()


@contextmanager
def slow_slot(group: str, user_id: str):
    """`with slow_slot("read", uid):` refuses at once (429 for this user, 503 for the server) instead
    of letting slow requests pile up."""
    with _busy_lock:
        users = _busy.setdefault(group, {})
        if users.get(user_id, 0) >= SLOTS_PER_USER:
            raise HTTPException(429, "Please wait until your previous request has finished, then try again.",
                                headers={"Retry-After": "10"})
        if sum(users.values()) >= SLOTS_TOTAL:
            raise HTTPException(503, "The server is busy. Please try again in a minute.",
                                headers={"Retry-After": "30"})
        users[user_id] = users.get(user_id, 0) + 1
    try:
        yield
    finally:
        with _busy_lock:
            users[user_id] -= 1
            if not users[user_id]:
                del users[user_id]


# --------------------------------------------------------------------------- usage quotas

# kind -> (per-user setting, global setting or None, words for the message)
_QUOTAS = {
    "case": ("limit_cases_per_user_day", "limit_cases_global_day", "new cases"),
    "refine": ("limit_refines_per_user_day", "limit_refines_global_day", "AI revisions"),
    "material": ("limit_materials_per_user_day", "limit_materials_global_day", "learning materials"),
    "arena": ("limit_arena_per_user_day", "limit_arena_global_day", "Case Arena game plans"),
    "quiz": ("limit_quiz_per_user_day", "limit_quiz_global_day", "live quiz writings"),
    "scan": ("limit_scans_per_user_day", "limit_scans_global_day", "manual scans"),
    "source_read": ("limit_source_reads_per_user_day", "limit_source_reads_global_day", "source readings"),
}


def _wait_words(seconds: float) -> str:
    if seconds < 3600:
        n = max(1, math.ceil(seconds / 60))
        return f"about {n} minute{'s' if n != 1 else ''}"
    n = math.ceil(seconds / 3600)
    return f"about {n} hour{'s' if n != 1 else ''}"


def _check_window(kind: str, limit: int, user_id: str | None, who: str, what: str) -> None:
    used = usage.count(kind, user_id=user_id)
    if used < limit:
        return
    if limit <= 0:
        raise HTTPException(429, f"The administrator has turned off {what} for now.")
    sql, args = "SELECT created_at FROM usage WHERE kind=? AND created_at>=?", [kind, db.now() - 86400]
    if user_id is not None:
        sql += " AND user_id=?"
        args.append(user_id)
    # The record that has to leave the 24-hour window before there is room again.
    row = db.q1(sql + " ORDER BY created_at LIMIT 1 OFFSET ?", (*args, used - limit))
    wait = max(1, int(row["created_at"] + 86400 - db.now()) + 1) if row else 86400
    raise HTTPException(429, f"{who} limit of {limit} {what} in 24 hours has been reached. "
                             f"Please try again in {_wait_words(wait)}.", headers={"Retry-After": str(wait)})


def check_quota(kind: str, user_id: str) -> None:
    """Raise 429 if one more `kind` action would break a limit. Records nothing."""
    per_user, overall, what = _QUOTAS[kind]
    if kind == "case":
        allowed = settings.get("limit_active_cases_per_user")
        busy = db.q1("SELECT COUNT(*) n FROM cases WHERE user_id=? AND status IN ('queued','running')",
                     (user_id,))["n"]
        if busy >= allowed:
            if allowed <= 0:
                raise HTTPException(429, "The administrator has turned off new cases for now.")
            raise HTTPException(429, f"You can have {allowed} case{'s' if allowed != 1 else ''} being written at a "
                                     "time. Please try again when one has finished.", headers={"Retry-After": "300"})
    _check_window(kind, settings.get(per_user), user_id, "Your", what)
    if overall:
        _check_window(kind, settings.get(overall), None, "The service-wide", what)


@contextmanager
def quota(kind: str, user_id: str):
    """`with quota("case", uid):` checks the limits and records one use, atomically.
    Insert any row that counts towards a limit inside the block; no network calls there."""
    with db.tx(lock=f"quota:{kind}"):
        check_quota(kind, user_id)
        usage.record(kind, user_id=user_id)
        yield


# --------------------------------------------------------------------------- administrators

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
