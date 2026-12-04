"""Usage records: user actions (for limits) and AI calls (for the admin panel)."""
from . import db

ACTIONS = ("case", "refine", "scan", "source_read")
AI_CALL = "ai_call"


def record(kind: str, *, user_id: str = "", provider_id: str = "", model: str = "", task: str = "",
           input_tokens: int = 0, output_tokens: int = 0, ok: bool = True, error: str = "", case_id: str = "") -> None:
    """`error` is a short description. Never pass request headers, keys or source text."""
    db.ex("""INSERT INTO usage (created_at,kind,user_id,provider_id,model,task,input_tokens,output_tokens,ok,error,case_id)
             VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
          (db.now(), kind, user_id or "", provider_id, model, task, int(input_tokens or 0), int(output_tokens or 0),
           int(ok), (error or "")[:300], case_id or ""))


def count(kind: str, *, user_id: str | None = None, since: float | None = None) -> int:
    """How many `kind` records since a time (default: the last 24 hours), for one user or everyone."""
    since = db.now() - 86400 if since is None else since
    sql, args = "SELECT COUNT(*) n FROM usage WHERE kind=? AND created_at>=?", [kind, since]
    if user_id is not None:
        sql += " AND user_id=?"
        args.append(user_id)
    return db.q1(sql, args)["n"]
