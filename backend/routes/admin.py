"""Admin panel: the /admin page and /api/admin/*.

Every /api/admin route except sign-in must depend on security.require_admin (or
security.require_recent_auth).

Responses never contain API keys, ciphertext, two-factor secrets, password hashes or invite code
hashes, and audit entries never contain passwords, keys, codes or tokens.
"""
import logging
import re
import secrets

from fastapi import APIRouter, Body, Cookie, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..accounts import auth, invites, totp
from ..ai_services import budgets, provider_store, providers
from ..core import mailer, crypto, db, settings
from .. import config
from ..sources import fetch
from ..web import assets, security

log = logging.getLogger("casewright.admin")


class AdminRoute(APIRoute):
    """Validation errors must not echo the input (it can hold a key or password), and nothing here
    may be cached."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def run(request: Request):
            try:
                response = await handler(request)
            except RequestValidationError as e:
                names = sorted({str(err["loc"][-1])[:40] for err in e.errors() if err.get("loc")})
                return JSONResponse({"detail": f"Please check these values: {', '.join(names[:8])}."}, status_code=400)
            response.headers["Cache-Control"] = "no-store"
            return response

        return run


router = APIRouter(route_class=AdminRoute)

Admin = Depends(security.require_admin)
Recent = Depends(security.require_recent_auth)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _audit(action: str, request: Request, admin: dict | None = None, target: str = "", detail: dict | None = None):
    security.audit(action, actor=admin, target=target, detail=detail, request=request)


@router.get("/admin", include_in_schema=False)
def admin_page():
    return HTMLResponse(assets.page("admin.html"), headers={"Cache-Control": "no-cache"})


# ============================================================ sign-in

class LoginIn(_In):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    code: str = Field(max_length=12)


def _second_factor(user: dict, code: str) -> bool:
    """Check the code of someone who gave the correct password. Wrong codes are limited for the whole
    account (only someone who knows the password can use that allowance up). Over the limit the answer
    is the ordinary failure, so it does not confirm the password."""
    key = f"admin-login:code:{user['id']}"
    try:
        ticket = security.rate_limit(key, 8, 15 * 60)
    except HTTPException:
        return False
    if not _check_code(user, code):
        return False
    security.rate_refund(key, ticket)
    return True


def _check_code(user: dict, code: str) -> bool:
    """Verify a two-factor code and use it up, so that it works only once."""
    if not user["totp_secret"]:
        return False
    try:
        secret = crypto.decrypt(user["totp_secret"], f"totp:{user['id']}")
    except crypto.SecretError as e:
        log.error("Two-factor secret of user %s: %s", user["id"], e)
        return False
    step = totp.verify(secret, code, user["totp_last_step"])
    if step is None:
        return False
    return db.ex("UPDATE users SET totp_last_step=? WHERE id=? AND totp_last_step < ?", (step, user["id"], step)) == 1


@router.post("/api/admin/login")
def login(body: LoginIn, request: Request, response: Response, cw_admin: str | None = Cookie(default=None)):
    ip, email = security.ip_key(request), auth.normalise_email(body.email)
    failed = HTTPException(401, "Sign-in failed.")
    security.rate_limit(f"admin-login:ip:{ip}", 20, 15 * 60)
    if not email:
        _audit("admin.login_failed", request, {"email": "(not an email address)"})
        raise failed
    # There is deliberately no limit that a stranger could fill for everyone: guesses are limited per
    # address, and guessing the password alone gains nothing without a code at the same moment.
    security.rate_limit(f"admin-login:pair:{ip}:{email}", 8, 15 * 60)
    user = auth.check_credentials(email, body.password)
    if not user or user["role"] != "admin" or not _second_factor(user, body.code):
        _audit("admin.login_failed", request, {"email": email})
        raise failed
    if cw_admin:
        auth.end_session(cw_admin)
    token = auth.create_session(user["id"], kind="admin")
    db.ex("UPDATE users SET last_login_at=? WHERE id=?", (db.now(), user["id"]))
    response.set_cookie(security.ADMIN_COOKIE, token, httponly=True, samesite="strict",
                        max_age=auth.ADMIN_SESSION_SECONDS, secure=config.secure_cookies())
    _audit("admin.login", request, user)
    return {"ok": True, "expires_at": auth.session_for(token, kind="admin")["session_expires_at"]}


@router.post("/api/admin/logout")
def logout(request: Request, response: Response, admin: dict = Admin):
    auth.end_session(admin["token"])
    response.delete_cookie(security.ADMIN_COOKIE, httponly=True, samesite="strict",
                           secure=config.secure_cookies())
    _audit("admin.logout", request, admin)
    return {"ok": True}


@router.get("/api/admin/me")
def me(admin: dict = Admin):
    until = (admin["reauth_at"] or 0) + security.REAUTH_SECONDS
    return {"id": admin["id"], "email": admin["email"], "name": admin["name"],
            "session_expires_at": admin["session_expires_at"],
            "reauth_valid_until": until if until > db.now() else None}


class ReauthIn(_In):
    password: str = Field(max_length=200)


@router.post("/api/admin/reauth")
def reauth(body: ReauthIn, request: Request, admin: dict = Admin):
    security.rate_limit(f"admin-reauth:ip:{security.ip_key(request)}", 20, 15 * 60)
    security.rate_limit(f"admin-reauth:user:{admin['id']}", 8, 15 * 60)
    if not auth.check_credentials(admin["email"], body.password):
        _audit("admin.reauth_failed", request, admin)
        raise HTTPException(401, "That password is not correct.")
    auth.mark_reauth(admin["token"])
    _audit("admin.reauth", request, admin)
    return {"ok": True, "valid_until": db.now() + security.REAUTH_SECONDS}


class PasswordIn(_In):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/api/admin/password")
def change_password(body: PasswordIn, request: Request, admin: dict = Admin):
    """Change the signed-in administrator's own password. It asks for the current one, so it needs no
    separate re-confirmation. Every other session of this account ends; this one stays."""
    security.rate_limit(f"admin-password:ip:{security.ip_key(request)}", 20, 15 * 60)
    security.rate_limit(f"admin-password:user:{admin['id']}", 8, 15 * 60)
    if not auth.check_credentials(admin["email"], body.current_password):
        _audit("admin.password_change_failed", request, admin)
        raise HTTPException(400, "Your current password is not correct.")
    if body.new_password == body.current_password:
        raise HTTPException(400, "Choose a password that is different from your current one.")
    try:
        auth.validate_password(body.new_password, admin["email"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    auth.set_password(admin["id"], body.new_password, keep_token=admin["token"])
    _audit("admin.password_changed", request, admin)
    return {"ok": True}


# ============================================================ overview

@router.get("/api/admin/overview")
def overview(admin: dict = Admin):
    users = db.q1("""SELECT COUNT(*) total,
                            SUM(CASE WHEN disabled=1 THEN 1 ELSE 0 END) disabled,
                            SUM(CASE WHEN role='admin' THEN 1 ELSE 0 END) admins FROM users""")
    cases = {"total": 0, "queued": 0, "running": 0, "ready": 0, "failed": 0}
    for r in db.q("SELECT status, COUNT(*) n FROM cases GROUP BY status"):
        cases["total"] += r["n"]
        if r["status"] in cases:
            cases[r["status"]] = r["n"]
    scan = db.q1("SELECT started_at, finished_at, items_flagged, error FROM scan_log ORDER BY id DESC LIMIT 1")
    return {"users": {k: int(v or 0) for k, v in users.items()}, "cases": cases,
            "demo_mode": settings.demo_mode(), "database": db.backend(), "last_scan": scan}


# ============================================================ AI providers

class ProviderChanges(_In):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_writing: str | None = None
    model_screening: str | None = None
    writing_priority: StrictInt | None = None
    screening_priority: StrictInt | None = None
    enabled: StrictBool = True
    max_input_chars: StrictInt | None = None
    max_output_tokens: StrictInt | None = None
    daily_limit: StrictInt | None = None


class ProviderNew(ProviderChanges):
    kind: str
    use_key_from: str | None = Field(default=None, max_length=64)  # reuse that provider's saved key


class OrderIn(_In):
    task: str
    ids: list[str] = Field(max_length=100)


def _check_address(kind: str, data: dict) -> None:
    """A custom address must be a public https one (presets are fixed by provider_store)."""
    if kind == "custom" and data.get("base_url"):
        try:
            fetch.check_url(data["base_url"].strip(), require_https=True)
        except (fetch.FetchError, ValueError):
            raise HTTPException(400, "A custom provider address must be a public https:// address that can be reached.")


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "x-real-ip")


def _check_secret_for_key(data: dict, request: Request) -> None:
    """A key encrypted with the secret printed in this repository is not protected. That is tolerated
    only when the panel is used directly on the machine it runs on."""
    if not data.get("api_key") or config.SECRET not in config.PUBLIC_SECRETS:
        return
    if request.url.hostname in _LOCAL_HOSTS and not any(h in request.headers for h in _PROXY_HEADERS):
        return
    raise HTTPException(400, "Set CASEWRIGHT_SECRET to your own random value on the server (and restart it) "
                             "before saving an API key.")


def _provider_detail(provider: dict, data: dict) -> dict:
    """What the audit log records about a change: field names, never the key."""
    return {"name": provider["name"], "kind": provider["kind"], "enabled": provider["enabled"],
            "fields": sorted(k for k in data if k not in ("api_key", "use_key_from")),
            "key_changed": data.get("api_key") is not None, "key_reused": bool(data.get("use_key_from"))}


def _provider_list() -> dict:
    listed = [{**p, **budgets.status(p["id"])} for p in provider_store.list_providers()]
    return {"presets": provider_store.presets(), "providers": listed, "routes": settings.get("job_routes"),
            "jobs": [{"id": job, "label": label} for job, label in settings.JOBS.items()]}


@router.get("/api/admin/providers")
def list_providers(admin: dict = Admin):
    return _provider_list()


@router.post("/api/admin/providers")
def create_provider(body: ProviderNew, request: Request, admin: dict = Recent):
    data = body.model_dump(exclude_unset=True)
    _check_secret_for_key(data, request)
    _check_address(body.kind, data)
    try:
        provider = provider_store.create_provider(data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _audit("provider.create", request, admin, provider["id"], _provider_detail(provider, data))
    return provider


@router.put("/api/admin/providers/order")
def order_providers(body: OrderIn, request: Request, admin: dict = Recent):
    try:
        provider_store.set_order(body.task, body.ids, admin["id"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    _audit("provider.order", request, admin, body.task, {"ids": body.ids[:50]})
    return {"providers": provider_store.list_providers()}


@router.patch("/api/admin/providers/{provider_id}")
def update_provider(provider_id: str, body: ProviderChanges, request: Request, admin: dict = Recent):
    data = body.model_dump(exclude_unset=True)
    current = provider_store.get_provider(provider_id)
    if not current:
        raise HTTPException(404, "Provider not found.")
    _check_secret_for_key(data, request)
    if (data.get("base_url") or "").strip().rstrip("/") != current["base_url"]:
        _check_address(current["kind"], data)
    try:
        provider = provider_store.update_provider(provider_id, data)
    except KeyError:
        raise HTTPException(404, "Provider not found.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    _audit("provider.update", request, admin, provider_id, _provider_detail(provider, data))
    return provider


@router.delete("/api/admin/providers/{provider_id}")
def delete_provider(provider_id: str, request: Request, admin: dict = Recent):
    current = provider_store.get_provider(provider_id)
    if not current or not provider_store.delete_provider(provider_id):
        raise HTTPException(404, "Provider not found.")
    _audit("provider.delete", request, admin, provider_id, {"name": current["name"], "kind": current["kind"]})
    return {"ok": True}


@router.post("/api/admin/providers/{provider_id}/test")
def test_provider(provider_id: str, request: Request, admin: dict = Admin):
    security.rate_limit(f"admin-test:{admin['id']}", 20, 10 * 60)
    current = provider_store.get_provider(provider_id)
    if not current:
        raise HTTPException(404, "Provider not found.")
    # A provider used only for screening may have no writing model.
    task = "screening" if not current["model_writing"] and current["model_screening"] else "writing"
    result = {"ok": False, "error": "", "model": "", "latency_ms": 0}
    key = ""
    try:
        cfg = provider_store.config_for(provider_id, task)
        key = cfg.api_key
        result.update(model=cfg.model)
        if not key:
            result["error"] = "No API key is stored for this provider."
        else:
            result.update(providers.test_connection(cfg))
    except KeyError:
        raise HTTPException(404, "Provider not found.")
    except crypto.SecretError as e:
        result["error"] = str(e)
    except Exception as e:  # an adapter fault must not reach the page or log with details
        log.error("Testing provider %s failed: %s", provider_id, type(e).__name__)
        result["error"] = "The test could not be run."
    # Last line of defence in case a service repeats the key in its error.
    error, model = str(result["error"] or ""), str(result["model"] or "")
    if key:
        error, model = error.replace(key, "[key]"), model.replace(key, "[key]")
    out = {"ok": bool(result["ok"]), "error": error[:300], "model": model[:200],
           "latency_ms": int(result["latency_ms"] or 0)}
    provider_store.record_test(provider_id, out["ok"], out["error"])
    _audit("provider.test", request, admin, provider_id, {"ok": out["ok"]})
    return out


# ============================================================ users

class UserPatch(_In):
    disabled: StrictBool


_USERS = """SELECT u.id, u.email, u.name, u.institution, u.role, u.disabled, u.must_change_password,
                   u.created_at, u.last_login_at,
                   (SELECT COUNT(*) FROM cases c WHERE c.user_id=u.id) AS cases
            FROM users u"""


def _user_out(r: dict) -> dict:
    return {**r, "disabled": bool(r["disabled"]), "must_change_password": bool(r["must_change_password"])}


def _find_user(user_id: str) -> dict:
    r = db.q1(_USERS + " WHERE u.id=?", (user_id,))
    if not r:
        raise HTTPException(404, "User not found.")
    return _user_out(r)


@router.get("/api/admin/users")
def list_users(admin: dict = Admin):
    return {"users": [_user_out(r) for r in db.q(_USERS + " ORDER BY u.created_at, u.id")]}


@router.patch("/api/admin/users/{user_id}")
def update_user(user_id: str, body: UserPatch, request: Request, admin: dict = Recent):
    with db.tx(lock="admin:users"):  # two administrators must not disable each other at once
        user = _find_user(user_id)
        if user_id == admin["id"]:
            raise HTTPException(400, "You can't disable or enable your own account.")
        if body.disabled:
            others = db.q1("SELECT COUNT(*) n FROM users WHERE role='admin' AND disabled=0 AND id!=?", (user_id,))["n"]
            if user["role"] == "admin" and not others:
                raise HTTPException(400, "This is the last administrator who can sign in.")
        db.ex("UPDATE users SET disabled=? WHERE id=?", (int(body.disabled), user_id))
        if body.disabled:
            auth.end_all_sessions(user_id)
        _audit("user.disable" if body.disabled else "user.enable", request, admin, user_id, {"email": user["email"]})
    return _find_user(user_id)


@router.post("/api/admin/users/{user_id}/reset-password")
def reset_password(user_id: str, request: Request, admin: dict = Recent):
    user = _find_user(user_id)
    if user["role"] == "admin" and user_id != admin["id"]:
        raise HTTPException(400, "Another administrator's password can't be reset here. Use the command line tool.")
    temporary = secrets.token_urlsafe(12)
    auth.set_password(user_id, temporary, must_change=True)
    _audit("user.reset_password", request, admin, user_id, {"email": user["email"]})
    emailed = mailer.send_temporary_password(user["email"], temporary, config.BASE_URL)
    return {"temporary_password": temporary, "emailed": emailed, "email_error": "" if emailed else mailer.last_error}


@router.post("/api/admin/users/{user_id}/end-sessions")
def end_sessions(user_id: str, request: Request, admin: dict = Recent):
    user = _find_user(user_id)
    # For yourself, keep the admin session you are using.
    auth.end_all_sessions(user_id, except_token=admin["token"] if user_id == admin["id"] else None)
    _audit("user.end_sessions", request, admin, user_id, {"email": user["email"]})
    return {"ok": True}


# ============================================================ invitations

class InviteIn(_In):
    email: str | None = Field(None, max_length=200)
    note: str = Field("", max_length=200)
    max_uses: StrictInt = 1
    expires_days: StrictInt = 14  # every invitation expires


@router.get("/api/admin/invitations")
def list_invitations(admin: dict = Admin):
    return {"invitations": invites.list_invitations()}


@router.post("/api/admin/invitations")
def create_invitation(body: InviteIn, request: Request, admin: dict = Recent):
    email = (body.email or "").strip() or None
    if email and (not auth.normalise_email(email) or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email)):
        raise HTTPException(400, "Please enter a valid email address, or leave it empty.")
    try:
        invitation = invites.create(admin["id"], email=email, note=body.note.strip(), max_uses=body.max_uses,
                                    expires_days=body.expires_days)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _audit("invitation.create", request, admin, invitation["id"],
           {"email": invitation["email"], "max_uses": invitation["max_uses"]})
    link = f"{config.BASE_URL}/#/register/{invitation['code']}"
    emailed = bool(invitation["email"]) and mailer.send_invitation(invitation["email"], link, invitation.get("note", ""))
    return {**invitation, "link": link, "emailed": emailed,
            "email_error": "" if emailed or not invitation["email"] else mailer.last_error}


@router.delete("/api/admin/invitations/{invitation_id}")
def revoke_invitation(invitation_id: str, request: Request, admin: dict = Admin):
    if not invites.revoke(invitation_id):
        raise HTTPException(404, "Invitation not found.")
    _audit("invitation.revoke", request, admin, invitation_id)
    return {"ok": True}


# ============================================================ settings

@router.get("/api/admin/settings")
def get_settings(admin: dict = Admin):
    return {"settings": settings.all(), "domain_registration_allowed": config.domain_registration_allowed()}


@router.patch("/api/admin/settings")
def update_settings(request: Request, changes: dict = Body(...), admin: dict = Recent):
    if changes.get("registration_mode") == "domain" and not config.domain_registration_allowed():
        raise HTTPException(400, "Registration by email domain is switched off: Casewright does not verify "
                                 "addresses, so anyone who knows an allowed domain could register. Use "
                                 "invitations, or set CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION=1 on the server.")
    try:
        values = settings.update(changes, admin["id"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    saved = {name: values[name] for name in changes}
    _audit("settings.update", request, admin, detail=saved if len(db.dumps(saved)) <= 1500 else {"names": list(saved)})
    return {"settings": values}


# ============================================================ usage and audit log

@router.get("/api/admin/usage")
def usage_report(days: int = Query(7, ge=1, le=90), admin: dict = Admin):
    since = db.now() - days * 86400
    names = {p["id"]: p["name"] for p in provider_store.list_providers()}

    def name_of(pid: str) -> str:
        return names.get(pid) or ("Removed provider" if pid else "Environment credentials")

    by_provider = [{"provider_id": r["provider_id"], "name": name_of(r["provider_id"]), "calls": r["calls"],
                    "errors": int(r["errors"] or 0), "input_tokens": int(r["input_tokens"] or 0),
                    "output_tokens": int(r["output_tokens"] or 0)}
                   for r in db.q("""SELECT provider_id, COUNT(*) calls,
                                           SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END) errors,
                                           SUM(input_tokens) input_tokens, SUM(output_tokens) output_tokens
                                    FROM usage WHERE kind='ai_call' AND created_at>=?
                                    GROUP BY provider_id ORDER BY COUNT(*) DESC""", (since,))]
    by_user: dict[str, dict] = {}
    for r in db.q("""SELECT g.user_id, g.kind, g.n, u.email
                     FROM (SELECT user_id, kind, COUNT(*) n FROM usage
                           WHERE kind IN ('case','refine','material','scan','source_read') AND created_at>=?
                           GROUP BY user_id, kind) g
                     LEFT JOIN users u ON u.id=g.user_id ORDER BY u.email, g.user_id""", (since,)):
        row = by_user.setdefault(r["user_id"], {"user_id": r["user_id"], "email": r["email"] or "",
                                                "case": 0, "refine": 0, "material": 0, "scan": 0,
                                                "source_read": 0})
        row[r["kind"]] = r["n"]
    errors = [{"created_at": r["created_at"], "provider": name_of(r["provider_id"]), "model": r["model"],
               "error": r["error"]}
              for r in db.q("""SELECT created_at, provider_id, model, error FROM usage
                               WHERE kind='ai_call' AND ok=0 AND created_at>=? ORDER BY id DESC LIMIT 20""", (since,))]
    return {"since": since, "by_provider": by_provider, "by_user": list(by_user.values()), "recent_errors": errors}


@router.get("/api/admin/audit")
def audit_log(limit: int = Query(100, ge=1, le=500), before_id: int | None = Query(None, ge=0, le=2 ** 62),
              admin: dict = Admin):
    where, args = ("WHERE id<?", [before_id]) if before_id is not None else ("", [])
    rows = db.q(f"""SELECT id, created_at, actor_email, action, target, detail, ip FROM audit_log {where}
                    ORDER BY id DESC LIMIT ?""", (*args, limit))
    return {"entries": [{**r, "detail": db.loads(r["detail"], {})} for r in rows]}
