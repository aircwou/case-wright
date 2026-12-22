"""Server status, accounts and the signed-in user's profile."""
import re
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..accounts import auth, invites, lifecycle, resets
from ..cases import case_store
from .. import config
from ..core import db, mailer, settings
from ..web import limits, security
from ..ai_services import llm
from ..sources import monitor

router = APIRouter()


@router.get("/api/status")
def status():
    return {"demo_mode": settings.demo_mode(), "email": mailer.email_enabled(), **llm.public_info(),
            "scan_hours": config.SCAN_HOURS, "next_scan": monitor.next_scan_time(),
            "registration": settings.get("registration_mode")}


# One text for a bad invitation and for an existing account, so neither reveals who has an account.
CANNOT_REGISTER = ("We couldn't create an account with these details. Check your invitation code, "
                   "or sign in if you already have an account.")


ACCOUNT_FAILURES = 100  # failed sign-ins per account in 15 minutes, over all addresses


class RegisterIn(BaseModel):
    name: limits.NameStr
    email: limits.EmailStr
    password: limits.NewPasswordStr
    institution: limits.InstitutionStr = ""
    invite_code: Annotated[str, Field(max_length=100)] = ""


class LoginIn(BaseModel):
    email: limits.LoginEmailStr
    password: limits.LoginPasswordStr


class PasswordIn(BaseModel):
    current_password: Annotated[str, Field(max_length=200)]
    new_password: limits.NewPasswordStr


def _set_cookie(resp: Response, token: str):
    resp.set_cookie("cw_session", token, httponly=True, samesite="lax", max_age=auth.SESSION_DAYS * 86400,
                    secure=config.secure_cookies())


def _check_new_password(password: str, email: str) -> None:
    try:
        auth.validate_password(password, email)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/auth/register")
def register(body: RegisterIn, request: Request, resp: Response, background: BackgroundTasks):
    email = auth.normalise_email(body.email)  # "" if it holds control characters
    security.rate_limit(f"register:ip:{security.ip_key(request)}", 10, 3600)
    if email:
        security.rate_limit(f"register:email:{email}", 5, 3600)
    mode = settings.get("registration_mode")
    if mode == "closed":
        raise HTTPException(403, "Registration is closed. Please ask the administrator for access.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    if not body.name.strip():
        raise HTTPException(400, "Please enter your name.")
    _check_new_password(body.password, email)
    code = body.invite_code.strip()
    allowed_domain = mode == "domain" and email.rsplit("@", 1)[1] in settings.get("allowed_email_domains")
    needs_code = mode == "invite" or (mode == "domain" and not allowed_domain)
    if needs_code and not code:
        if mode == "domain":
            raise HTTPException(403, "Registration is limited to approved email domains. Use your institution "
                                     "address or an invitation code.")
        raise HTTPException(400, "You need an invitation code to register. Please ask the administrator.")
    password_hash = auth.hash_password(body.password)  # before the lookup: same work either way
    uid, t = db.new_id(), db.now()
    try:
        with db.tx(lock=f"register:{email}"):
            if db.q1("SELECT id FROM users WHERE email=?", (email,)):
                raise HTTPException(400, CANNOT_REGISTER)
            if needs_code and not invites.redeem(code, email):
                raise HTTPException(400, CANNOT_REGISTER)
            db.ex("""INSERT INTO users (id,email,name,institution,password_hash,created_at,last_login_at)
                     VALUES (?,?,?,?,?,?,?)""",
                  (uid, email, body.name.strip(), body.institution.strip(), password_hash, t, t))
    except db.IntegrityError:
        raise HTTPException(400, CANNOT_REGISTER)
    _set_cookie(resp, auth.create_session(uid))
    background.add_task(lifecycle.welcome, uid)
    return {"ok": True}


@router.post("/api/auth/login")
def login(body: LoginIn, request: Request, resp: Response):
    ip, email = security.ip_key(request), auth.normalise_email(body.email)
    wrong = HTTPException(400, "Email or password is not correct.")
    # Narrowest limit before the account-wide one, so one address can't use up the account's allowance.
    security.rate_limit(f"login:ip:{ip}", 40, 900)
    if not email:
        raise wrong
    security.rate_limit(f"login:pair:{ip}:{email}", 8, 900)
    # The account-wide limit counts failures only, is high, and does not apply to an address that signed
    # in to this account lately: strangers must not be able to keep the owner out.
    ticket = None
    if not security.recent_signin(email, ip):
        ticket = security.rate_limit(f"login:email:{email}", ACCOUNT_FAILURES, 900)
    u = auth.check_credentials(email, body.password)
    if not u:
        raise wrong
    if ticket is not None:
        security.rate_refund(f"login:email:{email}", ticket)
    security.remember_signin(email, ip)
    db.ex("UPDATE users SET last_login_at=? WHERE id=?", (db.now(), u["id"]))
    _set_cookie(resp, auth.create_session(u["id"]))
    return {"ok": True, "must_change_password": bool(u["must_change_password"])}


@router.post("/api/auth/logout")
def logout(resp: Response, cw_session: str | None = Cookie(default=None),
           authorization: str | None = Header(default=None)):
    tok = auth.request_token(cw_session, authorization)
    if tok:
        auth.end_session(tok)
    resp.delete_cookie("cw_session")
    return {"ok": True}


@router.post("/api/auth/password")
def change_password(body: PasswordIn, request: Request, user=Depends(auth.current_user),
                    cw_session: str | None = Cookie(default=None),
                    authorization: str | None = Header(default=None)):
    security.rate_limit(f"password:ip:{security.ip_key(request)}", 30, 900)
    security.rate_limit(f"password:user:{user['id']}", 10, 900)
    row = db.q1("SELECT password_hash FROM users WHERE id=?", (user["id"],))
    if not row or not auth.verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, "Your current password is not correct.")
    if body.new_password == body.current_password:
        raise HTTPException(400, "Choose a password that is different from your current one.")
    _check_new_password(body.new_password, user["email"])
    auth.set_password(user["id"], body.new_password, keep_token=auth.request_token(cw_session, authorization))
    return {"ok": True}


class ForgotIn(BaseModel):
    email: limits.LoginEmailStr


class ResetIn(BaseModel):
    token: Annotated[str, Field(max_length=200)]
    password: limits.NewPasswordStr


# The same answer whether or not the address has an account.
FORGOT_REPLY = {"ok": True, "message": "If an account uses that address, we have emailed it a link to choose a new password."}
BAD_RESET_LINK = "This reset link has expired or was already used. Please ask for a new one."


@router.post("/api/auth/forgot")
def forgot_password(body: ForgotIn, request: Request, background: BackgroundTasks):
    email = auth.normalise_email(body.email)
    security.rate_limit(f"forgot:ip:{security.ip_key(request)}", 10, 3600)
    security.rate_limit(f"forgot:email:{email}", 3, 3600)  # counts every address alike, so it shows nothing
    # Everything else runs after the reply, so an address with an account and one without answer alike and as fast.
    if email:
        background.add_task(resets.send_reset_email, email)
    return FORGOT_REPLY


@router.post("/api/auth/reset")
def reset_password(body: ResetIn, request: Request):
    security.rate_limit(f"reset:ip:{security.ip_key(request)}", 20, 900)
    u = resets.peek(body.token)
    if not u:
        raise HTTPException(400, BAD_RESET_LINK)
    _check_new_password(body.password, u["email"])  # before the link is used up, so a weak choice can be corrected
    u = resets.claim(body.token)
    if not u:
        raise HTTPException(400, BAD_RESET_LINK)
    auth.set_password(u["id"], body.password)  # also ends every session. Accounts with two-factor still need it to open the admin panel
    db.ex("DELETE FROM password_resets WHERE user_id=?", (u["id"],))
    return {"ok": True}


@router.get("/api/me")
def me(user=Depends(auth.current_user)):
    unread = db.q1("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read=0", (user["id"],))["n"]
    return {**user, "unread": unread}


class ProfileIn(BaseModel):
    name: limits.ProfileNameStr | None = None
    institution: limits.InstitutionStr | None = None
    email_alerts: bool | None = None


@router.patch("/api/me")
def update_me(body: ProfileIn, user=Depends(auth.current_user)):
    for k, v in body.model_dump(exclude_none=True).items():
        db.ex(f"UPDATE users SET {k}=? WHERE id=?", (int(v) if isinstance(v, bool) else v, user["id"]))
    return {"ok": True}


# ---- your data: a copy of it, and deleting the account

@router.get("/api/me/export")
def export_my_data(user=Depends(auth.current_user)):
    """Everything the person has put in: profile, cases (with their source text) and learning materials.
    No password hash, session, two-factor secret or other person's data."""
    profile = db.q1("SELECT id,email,name,institution,email_alerts,role,created_at FROM users WHERE id=?", (user["id"],))
    cases = []
    for c in db.q("SELECT * FROM cases WHERE user_id=? ORDER BY created_at", (user["id"],)):
        mats = db.q("SELECT kind,status,content_json FROM case_materials WHERE case_id=? ORDER BY kind", (c["id"],))
        ctx = db.loads(c["context_json"], {})
        cases.append({"id": c["id"], "title": c["title"], "status": c["status"], "created_at": c["created_at"],
                      "source_kind": c["source_kind"], "source_text": c["source_text"],
                      "context": {k: v for k, v in ctx.items() if not k.startswith("_")} if isinstance(ctx, dict) else ctx,
                      "package": db.loads(c["package_json"]),
                      "materials": {m["kind"]: db.loads(m["content_json"]) for m in mats if m["content_json"]}})
    body = {"exported_at": db.now(), "profile": profile, "cases": cases}
    return JSONResponse(body, headers={"Content-Disposition": 'attachment; filename="casewright-my-data.json"',
                                       "Cache-Control": "no-store"})


class DeleteAccountIn(BaseModel):
    password: Annotated[str, Field(max_length=200)]


@router.post("/api/me/delete")
def delete_my_account(body: DeleteAccountIn, request: Request, resp: Response, user=Depends(auth.current_user)):
    security.rate_limit(f"delete-account:ip:{security.ip_key(request)}", 30, 900)
    security.rate_limit(f"delete-account:user:{user['id']}", 5, 900)
    row = db.q1("SELECT password_hash, role FROM users WHERE id=?", (user["id"],))
    if not row or not auth.verify_password(body.password, row["password_hash"]):
        raise HTTPException(400, "Your password is not correct.")
    if row["role"] == "admin":
        raise HTTPException(400, "An administrator account can't be deleted here. Ask another administrator, "
                                 "or use the command line tool.")
    uid = user["id"]
    for c in db.q("SELECT id FROM cases WHERE user_id=?", (uid,)):
        case_store.delete(c["id"])  # the case, its games, quizzes, versions and materials
    with db.tx():
        for tbl in ("sessions", "watchlists", "events", "notifications", "arena_presets", "usage", "password_resets"):
            db.ex(f"DELETE FROM {tbl} WHERE user_id=?", (uid,))
        db.ex("DELETE FROM users WHERE id=?", (uid,))
    security.audit("account.deleted_by_owner", target=uid)  # the id only: the address is gone with the account
    resp.delete_cookie("cw_session")
    return {"ok": True}
