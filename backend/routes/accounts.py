"""Server status, accounts and the signed-in user's profile."""
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .. import ai, auth, config, db, limits, mailer, monitor, settings

router = APIRouter()


@router.get("/api/status")
def status():
    return {"demo_mode": settings.demo_mode(), "email": mailer.email_configured(), **ai.public_info(),
            "scan_hours": config.SCAN_HOURS, "next_scan": monitor.next_scan_time()}


class RegisterIn(BaseModel):
    name: limits.NameStr
    email: limits.EmailStr
    password: limits.NewPasswordStr
    institution: limits.InstitutionStr = ""


class LoginIn(BaseModel):
    email: limits.LoginEmailStr
    password: limits.LoginPasswordStr


def _set_cookie(resp: Response, token: str):
    resp.set_cookie("cw_session", token, httponly=True, samesite="lax", max_age=auth.SESSION_DAYS * 86400,
                    secure=config.BASE_URL.startswith("https"))


@router.post("/api/auth/register")
def register(body: RegisterIn, resp: Response):
    email = body.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    if db.q1("SELECT id FROM users WHERE email=?", (email,)):
        raise HTTPException(400, "An account with this email already exists. Please sign in.")
    uid = db.new_id()
    db.ex("INSERT INTO users (id,email,name,institution,password_hash,created_at) VALUES (?,?,?,?,?,?)",
          (uid, email, body.name.strip(), body.institution.strip(), auth.hash_password(body.password), db.now()))
    token = auth.create_session(uid)
    _set_cookie(resp, token)
    return {"ok": True, "token": token}


@router.post("/api/auth/login")
def login(body: LoginIn, resp: Response):
    u = auth.check_credentials(body.email, body.password)
    if not u:
        raise HTTPException(400, "Email or password is not correct.")
    token = auth.create_session(u["id"])
    _set_cookie(resp, token)
    return {"ok": True, "token": token}


@router.post("/api/auth/logout")
def logout(request: Request, resp: Response):
    tok = request.cookies.get("cw_session")
    if tok:
        auth.end_session(tok)
    resp.delete_cookie("cw_session")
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
