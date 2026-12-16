"""Accounts and sessions using only the standard library (PBKDF2 password hashing)."""
import hashlib
import hmac
import re
import secrets

from fastapi import Cookie, Header, HTTPException, Request

from ..core import db

SESSION_DAYS = 30
ADMIN_SESSION_SECONDS = 30 * 60
MIN_PASSWORD, MAX_PASSWORD = 8, 200
MUST_CHANGE_MESSAGE = "Please change your password to continue."

# What a signed-in person who must change their password may still call (logout needs no session check).
_ALLOWED_BEFORE_CHANGE = {("GET", "/api/me"), ("POST", "/api/auth/password")}

# Frequently guessed passwords of 8 characters or more, compared in lower case.
_COMMON = frozenset("""
password password1 password12 password123 password1234 password! password1! passw0rd p@ssword p@ssw0rd
p@ssw0rd1 12345678 123456789 1234567890 0123456789 987654321 87654321 11223344 12341234 123123123
1q2w3e4r 1q2w3e4r5t 1qaz2wsx qazwsxedc qwerty12 qwerty123 qwerty1234 qwertyuiop asdfghjkl asdf1234
abcd1234 abc12345 abc123456 a1234567 a12345678 aa123456 iloveyou iloveyou1 sunshine sunshine1 princess
princess1 football football1 baseball baseball1 basketball superman superman1 starwars whatever trustno1
welcome1 welcome123 letmein1 letmein123 monkey123 dragon123 master123 shadow123 michael1 jennifer
computer computer1 internet samsung1 liverpool chelsea1 arsenal1 charlie1 passpass changeme changeme1
changeme123 admin123 admin1234 administrator root1234 test1234 testtest guest123 default1 temp1234
casewright casewright1 casewright123 professor professor1 university university1 student123 teacher123
""".split())

# Words that stay weak however many digits or symbols follow them.
_COMMON_BASES = frozenset("""
password passw0rd p@ssword p@ssw0rd qwerty qwertyuiop welcome letmein changeme admin casewright iloveyou
""".split())


def _pbkdf2(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8", "surrogatepass"), salt.encode(), 240_000).hex()


def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    return f"pbkdf2${salt}${_pbkdf2(pw, salt)}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(_pbkdf2(pw, salt), digest)


def validate_password(pw: str, email: str = "") -> None:
    """Raise ValueError with a plain message if a new password is not acceptable."""
    if not MIN_PASSWORD <= len(pw) <= MAX_PASSWORD:
        raise ValueError(f"Use a password of {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    low = pw.lower()
    base = re.sub(r"[\d\W_]+$", "", low)
    if (low in _COMMON or base in _COMMON_BASES or len(set(low)) < 4
            or low in "01234567890123456789" or low in "abcdefghijklmnopqrstuvwxyz"):
        raise ValueError("That password is too easy to guess. Please choose a less common one.")
    email = email.strip().lower()
    name = email.split("@")[0]
    if email and (low == email or (len(name) >= 4 and low.rstrip("0123456789!.@#_-") == name)):
        raise ValueError("Don't use your email address as your password.")


# Checked when no account matches, so that unknown and known addresses take the same time.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def normalise_email(email: str) -> str:
    """The one form of an address used for limits, lookups and storage: trimmed and lower case.
    "" for anything that cannot be an address because it holds control or other unprintable
    characters (or is too long); no account has such an address."""
    email = (email or "").strip().lower()
    return email if len(email) <= 200 and email.isprintable() else ""


def check_credentials(email: str, password: str) -> dict | None:
    """The user row for a correct email and password on an enabled account, else None."""
    email = normalise_email(email)
    u = db.q1("SELECT * FROM users WHERE email=?", (email,)) if email else None
    correct = verify_password(password, u["password_hash"] if u else _DUMMY_HASH)
    if not u or not correct or u["disabled"]:
        return None
    return u


def set_password(user_id: str, new_password: str, *, must_change: bool = False, keep_token: str | None = None) -> None:
    """Store a new password and end the user's other sessions. Does not validate the password."""
    hashed = hash_password(new_password)
    with db.tx():
        db.ex("UPDATE users SET password_hash=?, must_change_password=?, password_changed_at=? WHERE id=?",
              (hashed, int(must_change), db.now(), user_id))
        end_all_sessions(user_id, except_token=keep_token)


# Session tokens: only the functions below know how they are stored (as a SHA-256 hash).

def _stored(token: str) -> str:
    return "h:" + hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def create_session(user_id: str, kind: str = "user", ttl: float | None = None) -> str:
    token = secrets.token_urlsafe(32)
    t = db.now()
    if ttl is None:
        ttl = ADMIN_SESSION_SECONDS if kind == "admin" else SESSION_DAYS * 86400
    db.ex("INSERT INTO sessions (token,user_id,created_at,expires_at,kind) VALUES (?,?,?,?,?)",
          (_stored(token), user_id, t, t + ttl, kind))
    return token


def session_for(token: str | None, kind: str = "user") -> dict | None:
    """The live session of this kind for an enabled user: user fields plus session timing."""
    if not token:
        return None
    return db.q1("""SELECT u.id, u.email, u.name, u.institution, u.email_alerts, u.role,
                           s.expires_at AS session_expires_at, s.reauth_at
                    FROM sessions s JOIN users u ON u.id=s.user_id
                    WHERE s.token=? AND s.kind=? AND s.expires_at>=? AND u.disabled=0""",
                 (_stored(token), kind, db.now()))


def mark_reauth(token: str) -> None:
    """Record that the person just re-entered their password on this session."""
    db.ex("UPDATE sessions SET reauth_at=? WHERE token=?", (db.now(), _stored(token)))


def end_session(token: str) -> None:
    db.ex("DELETE FROM sessions WHERE token=?", (_stored(token),))


def end_all_sessions(user_id: str, except_token: str | None = None) -> None:
    if except_token:
        db.ex("DELETE FROM sessions WHERE user_id=? AND token!=?", (user_id, _stored(except_token)))
    else:
        db.ex("DELETE FROM sessions WHERE user_id=?", (user_id,))


def purge_sessions() -> int:
    """Remove expired sessions, and any left over from before tokens were hashed."""
    return db.ex("DELETE FROM sessions WHERE expires_at<? OR token NOT LIKE 'h:%'", (db.now(),))


def request_token(cw_session: str | None, authorization: str | None) -> str | None:
    """The user session token sent with a request: the cookie, else a Bearer header."""
    if cw_session:
        return cw_session
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:]
    return None


def current_user(request: Request, cw_session: str | None = Cookie(default=None),
                 authorization: str | None = Header(default=None)) -> dict:
    token = request_token(cw_session, authorization)
    if not token:
        raise HTTPException(401, "Please sign in.")
    s = session_for(token)
    if not s:
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    row = db.q1("SELECT must_change_password FROM users WHERE id=?", (s["id"],))
    must_change = bool(row and row["must_change_password"])
    if must_change and (request.method, request.url.path) not in _ALLOWED_BEFORE_CHANGE:
        raise HTTPException(403, MUST_CHANGE_MESSAGE)
    return {**{k: s[k] for k in ("id", "email", "name", "institution", "email_alerts", "role")},
            "must_change_password": must_change}
