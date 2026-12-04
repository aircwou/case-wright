"""Accounts and sessions using only the standard library (PBKDF2 password hashing)."""
import hashlib
import hmac
import secrets

from fastapi import Cookie, Header, HTTPException

from . import db

SESSION_DAYS = 30
ADMIN_SESSION_SECONDS = 30 * 60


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


def validate_password(pw: str, email: str = "") -> None:
    """Raise ValueError with a plain message if a new password is not acceptable."""
    if not 8 <= len(pw) <= 200:
        raise ValueError("Use a password of 8 to 200 characters.")


def check_credentials(email: str, password: str) -> dict | None:
    """The user row for a correct email and password on an enabled account, else None."""
    u = db.q1("SELECT * FROM users WHERE email=?", (email.strip().lower(),))
    if not u or not verify_password(password, u["password_hash"]) or u["disabled"]:
        return None
    return u


def set_password(user_id: str, new_password: str, *, must_change: bool = False, keep_token: str | None = None) -> None:
    """Store a new password and end the user's other sessions. Does not validate the password."""
    with db.tx():
        db.ex("UPDATE users SET password_hash=?, must_change_password=?, password_changed_at=? WHERE id=?",
              (hash_password(new_password), int(must_change), db.now(), user_id))
        end_all_sessions(user_id, except_token=keep_token)


# Session tokens: only the functions below know how they are stored.

def create_session(user_id: str, kind: str = "user", ttl: float | None = None) -> str:
    token = secrets.token_urlsafe(32)
    t = db.now()
    if ttl is None:
        ttl = ADMIN_SESSION_SECONDS if kind == "admin" else SESSION_DAYS * 86400
    db.ex("INSERT INTO sessions (token,user_id,created_at,expires_at,kind) VALUES (?,?,?,?,?)",
          (token, user_id, t, t + ttl, kind))
    return token


def session_for(token: str | None, kind: str = "user") -> dict | None:
    """The live session of this kind for an enabled user: user fields plus session timing."""
    if not token:
        return None
    return db.q1("""SELECT u.id, u.email, u.name, u.institution, u.email_alerts, u.role,
                           s.expires_at AS session_expires_at, s.reauth_at
                    FROM sessions s JOIN users u ON u.id=s.user_id
                    WHERE s.token=? AND s.kind=? AND s.expires_at>=? AND u.disabled=0""", (token, kind, db.now()))


def mark_reauth(token: str) -> None:
    """Record that the person just re-entered their password on this session."""
    db.ex("UPDATE sessions SET reauth_at=? WHERE token=?", (db.now(), token))


def end_session(token: str) -> None:
    db.ex("DELETE FROM sessions WHERE token=?", (token,))


def end_all_sessions(user_id: str, except_token: str | None = None) -> None:
    if except_token:
        db.ex("DELETE FROM sessions WHERE user_id=? AND token!=?", (user_id, except_token))
    else:
        db.ex("DELETE FROM sessions WHERE user_id=?", (user_id,))


def current_user(cw_session: str | None = Cookie(default=None),
                 authorization: str | None = Header(default=None)) -> dict:
    token = cw_session
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:]
    if not token:
        raise HTTPException(401, "Please sign in.")
    s = session_for(token)
    if not s:
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    return {k: s[k] for k in ("id", "email", "name", "institution", "email_alerts")}
