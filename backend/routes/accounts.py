"""Server status, accounts and the signed-in user's profile."""
import re
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import ai, auth, config, db, invites, limits, mailer, monitor, security, settings

router = APIRouter()


@router.get("/api/status")
def status():
    return {"demo_mode": settings.demo_mode(), "email": mailer.email_configured(), **ai.public_info(),
            "scan_hours": config.SCAN_HOURS, "next_scan": monitor.next_scan_time(),
            "registration": settings.get("registration_mode")}


# One text for a bad invitation and for an existing account, so neither reveals who has an account.
CANNOT_REGISTER = ("We couldn't create an account with these details. Check your invitation code, "
                   "or sign in if you already have an account.")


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
                    secure=config.BASE_URL.startswith("https"))


def _check_new_password(password: str, email: str) -> None:
    try:
        auth.validate_password(password, email)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/auth/register")
def register(body: RegisterIn, request: Request, resp: Response):
    email = body.email.strip().lower()
    security.rate_limit(f"register:ip:{security.client_ip(request)}", 10, 3600)
    security.rate_limit(f"register:email:{email[:200]}", 5, 3600)
    mode = settings.get("registration_mode")
    if mode == "closed":
        raise HTTPException(403, "Registration is closed. Please ask the administrator for access.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or not email.isprintable():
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
    return {"ok": True}


@router.post("/api/auth/login")
def login(body: LoginIn, request: Request, resp: Response):
    ip, email = security.client_ip(request), body.email.strip().lower()[:200]
    # Narrowest limit before the account-wide one, so one address can't use up the account's allowance.
    security.rate_limit(f"login:ip:{ip}", 40, 900)
    security.rate_limit(f"login:pair:{ip}:{email}", 8, 900)
    security.rate_limit(f"login:email:{email}", 30, 900)
    u = auth.check_credentials(body.email, body.password)
    if not u:
        raise HTTPException(400, "Email or password is not correct.")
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
    security.rate_limit(f"password:ip:{security.client_ip(request)}", 30, 900)
    security.rate_limit(f"password:user:{user['id']}", 10, 900)
    row = db.q1("SELECT password_hash FROM users WHERE id=?", (user["id"],))
    if not row or not auth.verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, "Your current password is not correct.")
    if body.new_password == body.current_password:
        raise HTTPException(400, "Choose a password that is different from your current one.")
    _check_new_password(body.new_password, user["email"])
    auth.set_password(user["id"], body.new_password, keep_token=auth.request_token(cw_session, authorization))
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
