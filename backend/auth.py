"""Accounts and sessions using only the standard library (PBKDF2 password hashing)."""
import hashlib
import hmac
import secrets

from fastapi import Cookie, Header, HTTPException

from . import db

SESSION_DAYS = 30


def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 240_000)
    return f"pbkdf2${salt}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 240_000)
    return hmac.compare_digest(dk.hex(), digest)


def create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    t = db.now()
    db.ex("INSERT INTO sessions VALUES (?,?,?,?)", (token, user_id, t, t + SESSION_DAYS * 86400))
    return token


def end_session(token: str) -> None:
    db.ex("DELETE FROM sessions WHERE token=?", (token,))


def current_user(cw_session: str | None = Cookie(default=None),
                 authorization: str | None = Header(default=None)) -> dict:
    token = cw_session
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:]
    if not token:
        raise HTTPException(401, "Please sign in.")
    s = db.q1("SELECT * FROM sessions WHERE token=?", (token,))
    if not s or s["expires_at"] < db.now():
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    u = db.q1("SELECT id,email,name,institution,email_alerts FROM users WHERE id=?", (s["user_id"],))
    if not u:
        raise HTTPException(401, "Please sign in.")
    return u
