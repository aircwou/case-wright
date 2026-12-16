"""Who may touch what: the ownership checks shared by the route modules. Each raises a 404 (never a 403) so that
another user's ids reveal nothing."""
from fastapi import HTTPException

from ..core import db


def own_case(cid: str, user: dict) -> dict:
    c = db.q1("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"]))
    if not c:
        raise HTTPException(404, "Case not found.")
    return c
