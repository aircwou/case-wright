"""A case's life in the database: create, keep versions within the storage limit, delete."""
from __future__ import annotations

from fastapi import HTTPException

from ..live import arena_session, quiz
from ..core import db

MAX_VERSIONS = 20                  # per case: the first draft and the newest ones
MAX_STORED_CHARS = 40_000_000      # per user: current packages plus every kept version


def insert_queued(cid: str, user_id: str, title: str, kind: str, ref: str, text: str, ctx: dict) -> None:
    """A new case waiting to be written. The caller holds the quota and submits the job."""
    t = db.now()
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_ref,source_text,context_json,
             created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (cid, user_id, title[:200], "queued", kind, ref, text, db.dumps(ctx), t, t))


def delete(cid: str) -> None:
    """A case and everything made from it."""
    with db.tx() as t:
        arena_session.purge_case(t, cid)   # the class games made from this case, with their students' answers
        quiz.purge_case(t, cid)            # and its live quizzes, with their players
        t.execute("DELETE FROM case_versions WHERE case_id=?", (cid,))
        t.execute("DELETE FROM case_stages WHERE case_id=?", (cid,))
        t.execute("DELETE FROM case_materials WHERE case_id=?", (cid,))
        t.execute("DELETE FROM cases WHERE id=?", (cid,))
        t.execute("UPDATE events SET status='new', case_id=NULL WHERE case_id=?", (cid,))


def stored_chars(user_id: str) -> int:
    row = db.q1("""SELECT (SELECT COALESCE(SUM(LENGTH(v.package_json)),0) FROM case_versions v
                           JOIN cases c ON c.id=v.case_id WHERE c.user_id=?)
                        + (SELECT COALESCE(SUM(LENGTH(package_json)),0) FROM cases WHERE user_id=?)
                        + (SELECT COALESCE(SUM(LENGTH(m.content_json)),0) FROM case_materials m
                           JOIN cases c ON c.id=m.case_id WHERE c.user_id=?) AS n""",
                (user_id, user_id, user_id))
    return int(row["n"] or 0)


def store_package(user_id: str, cid: str, pj: str, note: str, title: str | None = None) -> None:
    """Make `pj` the case's package and keep it as a version. Old versions are dropped to stay within
    the limits; if even then the user is over, nothing is changed (413)."""
    with db.tx(lock=f"storage:{user_id}"):
        db.ex("UPDATE cases SET package_json=?, updated_at=? WHERE id=?", (pj, db.now(), cid))
        if title is not None:
            db.ex("UPDATE cases SET title=? WHERE id=?", (title, cid))
        db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
              (cid, pj, note[:200], db.now()))
        ids = [r["id"] for r in db.q("SELECT id FROM case_versions WHERE case_id=? ORDER BY id DESC", (cid,))]
        for old in ids[MAX_VERSIONS - 1:-1]:  # keeps the newest ones and the very first
            db.ex("DELETE FROM case_versions WHERE id=?", (old,))
        excess = stored_chars(user_id) - MAX_STORED_CHARS
        if excess <= 0:
            return
        # Then the oldest versions of any of the user's cases, never the newest one of a case.
        for r in db.q("""SELECT v.id, LENGTH(v.package_json) AS n FROM case_versions v
                         JOIN cases c ON c.id=v.case_id
                         WHERE c.user_id=? AND v.id < (SELECT MAX(m.id) FROM case_versions m WHERE m.case_id=v.case_id)
                         ORDER BY v.id""", (user_id,)):
            db.ex("DELETE FROM case_versions WHERE id=?", (r["id"],))
            excess -= r["n"]
            if excess <= 0:
                return
        raise HTTPException(413, "Your saved cases have reached the storage limit. Delete a case you no longer "
                                 "need, then try again.")
