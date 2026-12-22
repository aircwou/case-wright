"""Emailed password reset: a random single-use token, stored only as a hash, valid for 30 minutes."""
import hashlib
import hmac
import logging
import secrets

from .. import config
from ..core import db, mailer

log = logging.getLogger("casewright.reset")

TOKEN_MINUTES = 30


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def send_reset_email(email: str) -> None:
    """Email a reset link if an enabled account has this address. Never raises, never says whether it found one."""
    try:
        u = db.q1("SELECT id, email FROM users WHERE email=? AND disabled=0", (email,))
        if not u or not mailer.email_enabled():
            return
        token, t = secrets.token_urlsafe(32), db.now()
        with db.tx():
            db.ex("DELETE FROM password_resets WHERE user_id=? OR expires_at<?", (u["id"], t))  # one live link at a time
            db.ex("INSERT INTO password_resets (token_hash,user_id,created_at,expires_at) VALUES (?,?,?,?)",
                  (_hash(token), u["id"], t, t + TOKEN_MINUTES * 60))
        mailer.send_password_reset(u["email"], f"{config.BASE_URL}/#/reset/{token}", TOKEN_MINUTES)
    except Exception as e:
        log.error("Could not send a password reset email: %s", e.__class__.__name__)  # never the token


def claim(token: str) -> dict | None:
    """Use up a valid token and return its user row; None if it is unknown, expired or already used.
    Pass the result of peek() first when the new password must be checked before the token is spent."""
    digest, t = _hash(token), db.now()
    with db.tx():
        row = db.q1("SELECT * FROM password_resets WHERE token_hash=?", (digest,))
        if not row or not hmac.compare_digest(row["token_hash"], digest):
            return None
        if db.ex("UPDATE password_resets SET used_at=? WHERE token_hash=? AND used_at IS NULL AND expires_at>=?",
                 (t, digest, t)) != 1:
            return None
        return db.q1("SELECT * FROM users WHERE id=? AND disabled=0", (row["user_id"],))


def peek(token: str) -> dict | None:
    """The user a live token belongs to, without using it up."""
    digest = _hash(token)
    row = db.q1("""SELECT u.* FROM password_resets r JOIN users u ON u.id=r.user_id
                   WHERE r.token_hash=? AND r.used_at IS NULL AND r.expires_at>=? AND u.disabled=0""",
                (digest, db.now()))
    return row
