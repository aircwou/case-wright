"""Registration invite codes. Only a hash is stored; the code is shown once, when created."""
import hashlib
import secrets

from ..core import db


def _hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8", "surrogatepass")).hexdigest()


def _public(r: dict) -> dict:
    out = {k: r[k] for k in ("id", "code_hint", "email", "note", "created_at", "expires_at", "max_uses", "uses")}
    out["revoked"] = bool(r["revoked"])
    out["active"] = (not r["revoked"] and r["uses"] < r["max_uses"]
                     and (r["expires_at"] is None or r["expires_at"] > db.now()))
    return out


def create(created_by: str, *, email: str | None = None, note: str = "", max_uses: int = 1,
           expires_days: int | None = 14) -> dict:
    if not 1 <= max_uses <= 1000:
        raise ValueError("max_uses must be between 1 and 1000.")
    if expires_days is not None and not 1 <= expires_days <= 365:
        raise ValueError("expires_days must be between 1 and 365.")
    email = (email or "").strip().lower() or None
    if email and len(email) > 200:
        raise ValueError("That email address is too long.")
    code, iid, t = secrets.token_urlsafe(12), db.new_id(), db.now()
    db.ex("""INSERT INTO invitations (id,code_hash,code_hint,email,note,created_by,created_at,expires_at,max_uses)
             VALUES (?,?,?,?,?,?,?,?,?)""",
          (iid, _hash(code), code[:4], email, (note or "")[:200], created_by, t,
           t + expires_days * 86400 if expires_days else None, max_uses))
    return {**_public(db.q1("SELECT * FROM invitations WHERE id=?", (iid,))), "code": code}


def list_invitations() -> list[dict]:
    return [_public(r) for r in db.q("SELECT * FROM invitations ORDER BY created_at DESC LIMIT 500")]


def revoke(iid: str) -> bool:
    return db.ex("UPDATE invitations SET revoked=1 WHERE id=?", (iid,)) > 0


def redeem(code: str, email: str) -> bool:
    """Use up one use of a code, atomically. Call inside the same db.tx() that creates the account,
    so a failed registration does not consume the invitation."""
    return db.ex("""UPDATE invitations SET uses=uses+1 WHERE code_hash=? AND revoked=0 AND uses<max_uses
                    AND (expires_at IS NULL OR expires_at>?) AND (email IS NULL OR email=?)""",
                 (_hash(code or ""), db.now(), email.strip().lower())) == 1
