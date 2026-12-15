"""Case Arena HTTP and WebSocket routes.

Three separate audiences, each with its own permission check:
  * the instructor (signed-in owner of the case): set-up, host console, scoring, exports;
  * teams (no account): a session-scoped team token issued at join time (HMAC-signed, stored hashed);
  * the projector: a per-session screen key, so the classroom PC needn't be signed in.
The projector and teams never receive drafts, member names of other teams, teaching-note material or scores
of rounds that have not been revealed.

Live updates: clients hold a WebSocket that only announces "something changed" (the session revision) and then
fetch their own role-filtered view over HTTP. If the socket drops, clients fall back to polling. All timestamps,
deadlines and scores are computed on the server.
"""
from __future__ import annotations

import asyncio
import csv
import hmac
import io
import json
import logging
import re
import secrets
import threading
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.datastructures import Headers

from .. import arena, auth, config, db, evidence, jobs, llm, security, settings
from ..arena import ArenaError, MODES

log = logging.getLogger("casewright.arena")
router = APIRouter()
GRACE = 2.0  # seconds of network grace after a deadline


# ------------------------------------------------------------------------------------------- helpers
def _bad(e: ArenaError):
    raise HTTPException(400, str(e))


def _session(sid: str) -> dict:
    s = db.q1("SELECT * FROM arena_sessions WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "Session not found.")
    return s


def _own_session(sid: str, user: dict) -> dict:
    s = db.q1("SELECT * FROM arena_sessions WHERE id=? AND user_id=?", (sid, user["id"]))
    if not s:
        raise HTTPException(404, "Session not found.")
    return s


def _bp(s: dict) -> dict:
    return db.loads(s["blueprint_json"], {}) or {}


def _st(s: dict) -> dict:
    return db.loads(s.get("state_json"), {}) or {}


_id_lock = threading.Lock()
_last_id = 0


def _team_id() -> str:
    """A team id that sorts in join order, even when the clock does not advance between two joins."""
    global _last_id
    with _id_lock:
        _last_id = max(time.time_ns() // 1000, _last_id + 1)
        return f"{_last_id:013x}{secrets.token_hex(2)}"


def _lock(sid: str) -> str:
    """Transactions that count rows and then write, or rewrite a game's state, take this lock (PostgreSQL)."""
    return f"arena:{sid}"


def _own_case(cid: str, user: dict) -> dict:
    c = db.q1("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"]))
    if not c:
        raise HTTPException(404, "Case not found.")
    return c


def _own_ready_case(cid: str, user: dict) -> tuple[dict, dict]:
    c = _own_case(cid, user)
    if c["status"] != "ready" or not c["package_json"]:
        raise HTTPException(400, "The case is not finished yet.")
    return c, db.loads(c["package_json"], {})


def _event(t, sid: str, typ: str, payload: dict | None = None) -> int | None:
    return t.insert("INSERT INTO arena_events (session_id, ts, type, payload_json) VALUES (?,?,?,?)",
                    (sid, db.now(), typ, db.dumps(payload or {})))


def _instructor_disabled(user_id: str) -> bool:
    return bool(db.q1("SELECT 1 AS x FROM users WHERE id=? AND disabled=1", (user_id,)))


def _cell(v):
    """A CSV cell that a spreadsheet will not run as a formula (team names are typed by students)."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def purge_case(t, cid: str) -> None:
    """Delete every game of a case, inside the caller's transaction."""
    for r in t.q("SELECT id FROM arena_sessions WHERE case_id=?", (cid,)):
        _purge(t, r["id"])


def _purge(t, sid: str) -> None:
    t.execute("DELETE FROM arena_members WHERE team_id IN (SELECT id FROM arena_teams WHERE session_id=?)", (sid,))
    for tbl in ("arena_teams", "arena_submissions", "arena_scores", "arena_votes", "arena_events"):
        t.execute(f"DELETE FROM {tbl} WHERE session_id=?", (sid,))
    t.execute("DELETE FROM arena_sessions WHERE id=?", (sid,))


def _players(sid: str, t=None) -> int:
    """Students in a game: named members, plus teams that joined without naming anyone."""
    sql = """SELECT (SELECT COUNT(*) FROM arena_members m JOIN arena_teams tm ON tm.id=m.team_id WHERE tm.session_id=?)
                  + (SELECT COUNT(*) FROM arena_teams tm WHERE tm.session_id=? AND NOT EXISTS
                     (SELECT 1 FROM arena_members m WHERE m.team_id=tm.id)) AS n"""
    return int((t or db).q1(sql, (sid, sid))["n"])


def _bump(t, sid: str) -> None:
    t.execute("UPDATE arena_sessions SET rev=rev+1, updated_at=? WHERE id=?", (db.now(), sid))


def _save_state(t, sid: str, st: dict) -> None:
    t.execute("UPDATE arena_sessions SET state_json=? WHERE id=?", (db.dumps(st), sid))


def _round(s: dict, bp: dict | None = None) -> dict | None:
    bp = bp or _bp(s)
    i = s["round_idx"]
    return bp["rounds"][i] if 0 <= i < len(bp.get("rounds") or []) else None


def _remaining(s: dict) -> float | None:
    if s["round_state"] == "paused":
        return s["paused_remaining"]
    if s["round_state"] == "open" and s["deadline_at"]:
        return max(0.0, s["deadline_at"] - db.now())
    return None


def _teams(sid: str) -> list[dict]:
    return db.q("SELECT * FROM arena_teams WHERE session_id=? ORDER BY created_at, id", (sid,))


def _join_url(request: Request | None, code: str) -> str:
    base = config.BASE_URL
    if request is not None and ("localhost" in base or "127.0.0.1" in base):
        base = str(request.base_url).rstrip("/")
    return f"{base}/#/play/{code}"


def _team_from_token(token: str | None) -> dict:
    if not token or not token.startswith("t.") or token.count(".") != 2:
        raise HTTPException(401, "Join the session again with your team PIN.")
    _, tid, mac = token.split(".")
    if not hmac.compare_digest(arena.team_token(tid), token):
        raise HTTPException(401, "Join the session again with your team PIN.")
    t = db.q1("SELECT * FROM arena_teams WHERE id=?", (tid,))
    if not t or not hmac.compare_digest(t["token_hash"], arena.token_hash(token)):
        raise HTTPException(401, "Join the session again with your team PIN.")
    return t


def team_auth(x_arena_team: str | None = Header(default=None)) -> tuple[dict, dict]:
    t = _team_from_token(x_arena_team)
    s = _session(t["session_id"])
    if s["expires_at"] < db.now():
        raise HTTPException(410, "This Case Arena session has expired.")
    return t, s


def _check_screen(s: dict, k: str) -> None:
    if not k or not hmac.compare_digest(arena.screen_key(s["id"]), k):
        raise HTTPException(403, "This projector link is not valid. Open it again from the host console.")


def _latest(sid: str, team_id: str, ridx: int, kind: str = "official") -> dict | None:
    return db.q1("""SELECT * FROM arena_submissions WHERE session_id=? AND team_id=? AND round_idx=? AND kind=?
                    ORDER BY revision DESC LIMIT 1""", (sid, team_id, ridx, kind))


def _draft(sid: str, team_id: str, ridx: int, stage: str = "main") -> dict | None:
    return db.q1("""SELECT * FROM arena_submissions WHERE session_id=? AND team_id=? AND round_idx=? AND kind='draft'
                    AND revision=?""", (sid, team_id, ridx, 0 if stage == "main" else -1))


def _team_status(s: dict, team: dict, ridx: int) -> str:
    if ridx < 0:
        return "waiting"
    st = _st(s)
    reply = st.get("phase") == "reply" and ridx == s["round_idx"]
    sub = _latest(s["id"], team["id"], ridx, "reply" if reply else "official")
    if sub:
        return "submitted"
    if ridx == s["round_idx"] and s["round_state"] in ("locked", "revealed"):
        return "locked"
    if _draft(s["id"], team["id"], ridx, "reply" if reply else "main"):
        return "drafting"
    return "not_started"


def _excerpt(content: dict) -> str:
    for k in ("root_cause", "rationale", "change", "actions", "pitch", "weakness", "agreement", "response", "reply"):
        if content.get(k):
            return str(content[k])[:160]
    return ""


def _team_index(teams: list[dict], team_id: str) -> int:
    return next((i for i, t in enumerate(teams) if t["id"] == team_id), 0)


def _source_round(bp: dict, ridx: int) -> int | None:
    for i in range(ridx - 1, -1, -1):
        if bp["rounds"][i]["mode"] not in ("challenge", "escape"):
            return i
    return None


def _rival(s: dict, bp: dict, teams: list[dict], team_id: str, ridx: int) -> tuple[dict | None, dict | None]:
    """In a Challenge round, team k reviews the next team (in join order) that has an answer to challenge."""
    src = _source_round(bp, ridx)
    if src is None or len(teams) < 2:
        return None, None
    k = _team_index(teams, team_id)
    for step in range(1, len(teams)):
        cand = teams[(k + step) % len(teams)]
        sub = _latest(s["id"], cand["id"], src)
        if sub and not sub["hidden"] and not cand["disqualified"]:
            return cand, sub
    return None, None


def _challengers(s: dict, bp: dict, teams: list[dict], team_id: str, ridx: int) -> list[tuple[dict, dict]]:
    out = []
    for t in teams:
        if t["id"] == team_id:
            continue
        rival, _ = _rival(s, bp, teams, t["id"], ridx)
        if rival and rival["id"] == team_id:
            ch = _latest(s["id"], t["id"], ridx)
            if ch and not ch["hidden"]:
                out.append((t, ch))
    return out


def _role_for(bp: dict, teams: list[dict], team_id: str) -> tuple[dict | None, dict | None]:
    roles = bp.get("roles") or []
    if not roles:
        return None, None
    k = _team_index(teams, team_id)
    partner = teams[k ^ 1] if (k ^ 1) < len(teams) else None
    return roles[k % len(roles)], partner


def _wildcard_for(bp: dict, team: dict, rnd: dict, ridx: int) -> dict | None:
    pu = db.loads(team["powerups_json"], {}) or {}
    wid = (pu.get("swap") or {}).get("wildcard_id") if (pu.get("swap") or {}).get("round") == ridx else None
    wid = wid or rnd.get("wildcard_id")
    return next((w for w in bp.get("wildcards") or [] if w["id"] == wid), (bp.get("wildcards") or [None])[0])


def _option_names(bp: dict) -> list[str]:
    return [o["name"] for o in (bp.get("extract") or {}).get("options") or [] if o.get("origin") == "case"] or \
           [o["name"] for o in (bp.get("extract") or {}).get("options") or []]


def _distribution(s: dict, bp: dict, ridx: int) -> dict:
    first, second = {}, {}
    for t in _teams(s["id"]):
        sub = _latest(s["id"], t["id"], ridx)
        if sub and not sub["hidden"]:
            o = (db.loads(sub["content_json"], {}) or {}).get("option") or "No choice"
            first[o] = first.get(o, 0) + 1
    for v in db.q("SELECT target FROM arena_votes WHERE session_id=? AND round_idx=? AND kind='decision2'",
                  (s["id"], ridx)):
        second[v["target"]] = second.get(v["target"], 0) + 1
    return {"first": first, "second": second}


def _round_context(s: dict, bp: dict, team: dict, ridx: int) -> dict:
    """Mode-specific material the evaluator needs (never the teaching note)."""
    rnd = bp["rounds"][ridx]
    teams = _teams(s["id"])
    ctx: dict = {}
    if rnd["mode"] == "plot_twist":
        tw = next((t for t in bp.get("twists") or [] if t["id"] == rnd.get("twist_id")), {})
        ctx["twist"] = {"title": tw.get("title"), "description": tw.get("description")}
        prev = next((i for i in range(ridx - 1, -1, -1) if bp["rounds"][i]["mode"] in ("boardroom", "first_mover")), None)
        if prev is not None:
            sub = _latest(s["id"], team["id"], prev)
            ctx["team_decision_before_twist"] = db.loads(sub["content_json"], {}) if sub else "No earlier decision"
    elif rnd["mode"] == "challenge":
        rival, rsub = _rival(s, bp, teams, team["id"], ridx)
        ctx["rival_answer_challenged"] = db.loads(rsub["content_json"], {}) if rsub else None
        ctx["challenges_received"] = [db.loads(c["content_json"], {}) for _, c in _challengers(s, bp, teams, team["id"], ridx)]
        reply = _latest(s["id"], team["id"], ridx, "reply")
        ctx["team_reply"] = db.loads(reply["content_json"], {}) if reply else "No reply submitted yet: score defence as 0"
    elif rnd["mode"] == "negotiation":
        role, partner = _role_for(bp, teams, team["id"])
        ctx["role_brief"] = role
    elif rnd["mode"] == "market_shock":
        sub = _latest(s["id"], team["id"], ridx)
        if sub:
            ctx["simulated_consequence"] = arena.simulate(bp, (db.loads(sub["content_json"], {}) or {}).get("allocation"))
    elif rnd["mode"] == "wildcard":
        ctx["wildcard"] = (_wildcard_for(bp, team, rnd, ridx) or {}).get("text")
    return ctx


# ------------------------------------------------------------------------------------- evaluation jobs
EVAL_RETRIES = 3          # times a scoring waits for an AI service that is at its limit, before the instructor is asked
_eval_tries: dict[str, int] = {}


def _fresh(t, sid: str) -> dict | None:
    return t.q1("SELECT * FROM arena_sessions WHERE id=?", (sid,))


def _new_score(t, s: dict, sub_id: str, team_id: str, ridx: int, now: float) -> str | None:
    """A pending AI score for a submission, or None when this game has used its AI scoring allowance."""
    n = t.q1("SELECT COUNT(*) AS n FROM arena_scores WHERE session_id=? AND source='ai'", (s["id"],))["n"]
    sid = db.new_id()
    if n >= config.ARENA_MAX_EVALS_PER_GAME:
        t.execute("""INSERT INTO arena_scores (id, session_id, submission_id, team_id, round_idx, source, status,
                     flags_json, created_at) VALUES (?,?,?,?,?,'ai','failed',?,?)""",
                  (sid, s["id"], sub_id, team_id, ridx,
                   db.dumps(["This game has used all its AI scorings. Score this answer by hand."]), now))
        return None
    t.execute("""INSERT INTO arena_scores (id, session_id, submission_id, team_id, round_idx, source, status,
                 created_at) VALUES (?,?,?,?,?,'ai','pending',?)""", (sid, s["id"], sub_id, team_id, ridx, now))
    return sid


def evaluate_job(score_id: str) -> None:
    sc = db.q1("SELECT * FROM arena_scores WHERE id=?", (score_id,))
    if not sc or sc["status"] != "pending":
        return
    s = db.q1("SELECT * FROM arena_sessions WHERE id=?", (sc["session_id"],))
    if not s:
        return
    sub = db.q1("SELECT * FROM arena_submissions WHERE id=?", (sc["submission_id"],))
    team = db.q1("SELECT * FROM arena_teams WHERE id=?", (sc["team_id"],))
    case = db.q1("SELECT * FROM cases WHERE id=?", (s["case_id"],))
    try:
        if not (sub and team and case):
            raise ArenaError("The submission or case no longer exists.")
        if _instructor_disabled(s["user_id"]):
            raise ArenaError("The instructor's account is disabled, so answers are not scored by AI.")
        pkg = db.loads(case["package_json"], {})
        bp = _bp(s)
        rnd = bp["rounds"][sub["round_idx"]]
        content = db.loads(sub["content_json"], {}) or {}
        if rnd["mode"] == "challenge":
            ch = _latest(s["id"], team["id"], sub["round_idx"])
            content = {"challenge": db.loads(ch["content_json"], {}) if ch else {},
                       "reply": content if sub["kind"] == "reply" else {}}
        with llm.attribution(user_id=s["user_id"], case_id=s["case_id"]):
            ev = arena.evaluate(case, pkg, bp, rnd, content, _round_context(s, bp, team, sub["round_idx"]))
        rationale = {k: ev[k] for k in ("strengths", "gaps", "improvement", "claims", "defensible_alternatives")}
        rationale["hold_feedback"] = bool(ev.get("hold_feedback"))
        with db.tx(lock=_lock(s["id"])) as t:
            t.execute("""UPDATE arena_scores SET status='ready', criteria_json=?, quality=?, rationale_json=?,
                         confidence=?, flags_json=?, rubric_version=? WHERE id=? AND status='pending'""",
                      (db.dumps(ev["criteria"]), ev["quality"], db.dumps(rationale), ev["confidence"],
                       db.dumps(ev["flags"]), bp.get("rubric_version", 1), score_id))
            _event(t, s["id"], "score", {"score_id": score_id, "team_id": team["id"], "round": sub["round_idx"],
                                         "source": "ai", "quality": ev["quality"], "demo": settings.demo_mode()})
            _bump(t, s["id"])
        _eval_tries.pop(score_id, None)
    except Exception as e:  # keep the game going; the instructor can re-run or score by hand
        if isinstance(e, llm.AIError) and e.kind in ("rate_limit", "unavailable") \
                and _eval_tries.get(score_id, 0) < EVAL_RETRIES:
            n = _eval_tries[score_id] = _eval_tries.get(score_id, 0) + 1
            jobs.submit_eval_later(evaluate_job, score_id, min(120, max(e.retry_after or 0, 20 * n)))
            return
        _eval_tries.pop(score_id, None)
        log.warning("Arena evaluation %s failed: %s", score_id, e.__class__.__name__)
        msg = str(e) if isinstance(e, (ArenaError, llm.AIError)) else "The evaluation failed."
        with db.tx(lock=_lock(s["id"])) as t:
            t.execute("UPDATE arena_scores SET status='failed', flags_json=? WHERE id=?", (db.dumps([msg]), score_id))
            _bump(t, s["id"])


def blueprint_job(sid: str, preset: str | None) -> None:
    s = db.q1("SELECT * FROM arena_sessions WHERE id=?", (sid,))
    case = s and db.q1("SELECT * FROM cases WHERE id=?", (s["case_id"],))
    if not (s and case):
        return

    def done(**fields):
        """Save the result against the game as it is now (the host cannot edit while it is being drafted)."""
        with db.tx(lock=_lock(sid)) as t:
            cur = _fresh(t, sid)
            if not cur:
                return
            st = _st(cur)
            for k in ("error", "generated_content"):
                st.pop(k, None)
            st.update(fields.pop("state", {}))
            cols = ", ".join(f"{k}=?" for k in fields)
            if cols:
                t.execute(f"UPDATE arena_sessions SET {cols} WHERE id=?", (*fields.values(), sid))
            _save_state(t, sid, st)
            if "blueprint_json" in fields:
                bpn = db.loads(fields["blueprint_json"], {})
                _event(t, sid, "blueprint", {"preset": bpn.get("preset"), "demo": settings.demo_mode()})
            _bump(t, sid)

    try:
        if _instructor_disabled(s["user_id"]):
            raise ArenaError("This was stopped because the account was disabled.")
        pkg = db.loads(case["package_json"], {})
        with llm.attribution(user_id=s["user_id"], case_id=s["case_id"]):
            content = arena.generate_content(case, pkg)
        custom = _st(s).get("custom")
        bp = arena.build_blueprint(case, pkg, content, None if custom else preset, custom=custom or None,
                                   settings_override=_st(s).get("settings"))
        done(blueprint_json=db.dumps(bp), status="setup", state={"generated_content": content})
    except Exception as e:
        log.warning("Arena blueprint for %s failed: %s", sid, e.__class__.__name__)
        msg = str(e) if isinstance(e, (ArenaError, llm.AIError)) else "Couldn't design the game. Please try again."
        done(status="failed", state={"error": msg})


def debrief_job(sid: str) -> None:
    s = db.q1("SELECT * FROM arena_sessions WHERE id=?", (sid,))
    case = s and db.q1("SELECT * FROM cases WHERE id=?", (s["case_id"],))
    if not (s and case):
        return
    try:
        with llm.attribution(user_id=s["user_id"], case_id=s["case_id"]):
            body = arena.debrief(case, db.loads(case["package_json"], {}), s)
        status = "ready"
    except Exception as e:
        log.warning("Arena debrief for %s failed: %s", sid, e.__class__.__name__)
        body, status = {"error": str(e) if isinstance(e, llm.AIError) else "Couldn't write the debrief. Try again."}, "failed"
    with db.tx(lock=_lock(sid)) as t:
        cur = _fresh(t, sid)
        if not cur:
            return
        st = _st(cur)
        st["debrief"] = dict(body, status=status)
        _save_state(t, sid, st)
        _event(t, sid, "debrief", {"status": status})
        _bump(t, sid)


# ------------------------------------------------------------------------------------- instructor setup
class CreateIn(BaseModel):
    preset: str | None = Field(default=None, max_length=40)
    preset_id: str | None = Field(default=None, max_length=40)
    title: str = Field(default="", max_length=200)


def _session_out(s: dict, request: Request | None = None) -> dict:
    case = db.q1("SELECT id, title FROM cases WHERE id=?", (s["case_id"],)) or {}
    st = _st(s)
    return {"id": s["id"], "case_id": s["case_id"], "case_title": case.get("title", ""), "code": s["code"],
            "title": s["title"], "status": s["status"], "round_idx": s["round_idx"], "round_state": s["round_state"],
            "rev": s["rev"], "expires_at": s["expires_at"], "created_at": s["created_at"],
            "error": st.get("error"), "teams": db.q1("SELECT COUNT(*) n FROM arena_teams WHERE session_id=?",
                                                     (s["id"],))["n"],
            "players": _players(s["id"]), "auto": bool(st.get("auto")),
            "play_mode": (_bp(s).get("settings") or {}).get("play_mode", "teams"),
            "max_players": (_bp(s).get("settings") or {}).get("max_players", config.ARENA_MAX_PLAYERS)}


def _leader(s: dict) -> dict | None:
    if s["status"] not in ("live", "ended") or s["round_idx"] < 0:
        return None
    rows = [r for r in arena.leaderboard(s, visible_only=False)["rows"] if not r["disqualified"]]
    return {"name": rows[0]["name"], "total": rows[0]["total"]} if rows else None


@router.get("/api/arena/sessions")
def list_sessions(user=Depends(auth.current_user)):
    """Every Case Arena game of this instructor, newest first, with the current leader."""
    out = []
    for s in db.q("SELECT * FROM arena_sessions WHERE user_id=? ORDER BY created_at DESC LIMIT 200", (user["id"],)):
        o = _session_out(s)
        o["leader"] = _leader(s)
        out.append(o)
    return out


@router.get("/api/arena/sessions/{sid}/rankings")
def rankings(sid: str, user=Depends(auth.current_user)):
    """Full ranking of every student (individual play) or team, with member names and per-round quality.
    Includes rounds not yet revealed to the class: this view is for the instructor only."""
    s = _own_session(sid, user)
    bp = _bp(s)
    board = arena.leaderboard(s, visible_only=False) if s["round_idx"] >= 0 else {"rows": []}
    members = {}
    for m in db.q("""SELECT m.team_id, m.display_name FROM arena_members m JOIN arena_teams t ON t.id=m.team_id
                     WHERE t.session_id=? ORDER BY m.joined_at""", (sid,)):
        members.setdefault(m["team_id"], []).append(m["display_name"])
    rows = [{"rank": r["rank"], "team_id": r["team_id"], "name": r["name"], "emblem": r["emblem"],
             "members": members.get(r["team_id"], []), "total": r["total"], "quality": r["quality"],
             "speed": r["speed"], "bonus": r["bonus"], "disqualified": r["disqualified"],
             "rounds": {str(i): (v or {}).get("quality") for i, v in (r.get("rounds") or {}).items()}}
            for r in board["rows"]]
    if not rows:   # nobody has played yet: list who has joined
        rows = [{"rank": None, "team_id": t["id"], "name": t["name"], "emblem": t["emblem"],
                 "members": members.get(t["id"], []), "total": 0, "quality": 0, "speed": 0, "bonus": 0,
                 "disqualified": bool(t["disqualified"]), "rounds": {}} for t in _teams(sid)]
    out = _session_out(s)
    out.update({"rows": rows, "rounds": [{"title": r["title"], "mode": r["mode"]} for r in bp.get("rounds") or []],
                "played": s["round_idx"] + 1 if s["round_idx"] >= 0 else 0,
                "disclaimer": arena.SCORE_DISCLAIMER})
    return out


@router.get("/api/arena/meta")
def arena_meta(user=Depends(auth.current_user)):
    """Static game definitions the set-up screen needs."""
    return {"modes": MODES, "forms": arena.FORMS, "rubrics": arena.DEFAULT_RUBRICS, "presets": arena.PRESETS,
            "powerups": arena.POWERUPS, "achievements": arena.ACHIEVEMENTS, "settings": arena.DEFAULT_SETTINGS,
            "metrics": arena.METRIC_LABELS, "max_teams": config.ARENA_MAX_TEAMS, "emblems": arena.EMBLEMS,
            "max_players": config.ARENA_MAX_PLAYERS, "play_modes": arena.PLAY_MODES,
            "colors": arena.COLORS, "demo": settings.demo_mode()}


@router.get("/api/cases/{cid}/arena")
def list_case_sessions(cid: str, user=Depends(auth.current_user)):
    _own_case(cid, user)
    return [_session_out(s) for s in db.q("SELECT * FROM arena_sessions WHERE case_id=? AND user_id=? "
                                          "ORDER BY created_at DESC", (cid, user["id"]))]


@router.post("/api/cases/{cid}/arena")
def create_session(cid: str, body: CreateIn, user=Depends(auth.current_user)):
    """Launch Case Arena from a finished case: the case and its evidence load automatically."""
    case, pkg = _own_ready_case(cid, user)
    custom = None
    if body.preset_id:
        p = db.q1("SELECT * FROM arena_presets WHERE id=? AND user_id=?", (body.preset_id, user["id"]))
        if not p:
            raise HTTPException(404, "Preset not found.")
        custom = db.loads(p["config_json"], {})
    elif body.preset and body.preset not in arena.PRESETS:
        raise HTTPException(400, "Unknown preset.")
    sid, t0 = db.new_id(), db.now()
    with security.quota("arena", user["id"]):
        _insert_session(sid, cid, user["id"], body.title or f"Case Arena: {case['title']}", t0,
                        {"custom": custom} if custom else {})
    jobs.submit_task(blueprint_job, sid, body.preset)
    return _session_out(_session(sid))


def _insert_session(sid: str, cid: str, user_id: str, title: str, t0: float, state: dict, auto: bool = False) -> None:
    for _ in range(5):
        try:
            with db.tx() as t:
                t.execute("""INSERT INTO arena_sessions (id, case_id, user_id, code, title, status, blueprint_json, rev,
                             expires_at, created_at, updated_at, state_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (sid, cid, user_id, arena.new_code(), title[:200], "generating", "{}", 1,
                           t0 + config.ARENA_SESSION_HOURS * 3600, t0, t0, db.dumps(state)))
                _event(t, sid, "created", {"case_id": cid, **({"auto": True} if auto else {})})
            return
        except db.IntegrityError:   # two games drew the same join code at once
            continue
    raise HTTPException(503, "Couldn't create the game. Please try again.")


AUTO_SETTINGS = {"play_mode": "individual", "max_players": 100}


def auto_draft(case_id: str) -> str | None:
    """Every newly written case gets a Case Arena game plan, drafted in the background: individual play for a
    class of up to 100. The instructor still reviews and approves it before students can join."""
    if not config.ARENA_AUTO_DRAFT:
        return None
    case = db.q1("SELECT id, user_id, title, status FROM cases WHERE id=?", (case_id,))
    if not case or case["status"] != "ready" or not case["user_id"] or _instructor_disabled(case["user_id"]):
        return None
    if db.q1("SELECT 1 AS x FROM arena_sessions WHERE case_id=?", (case_id,)):
        return None
    sid, t0 = db.new_id(), db.now()
    _insert_session(sid, case_id, case["user_id"], f"Case Arena: {case['title']}", t0,
                    {"auto": True, "settings": dict(AUTO_SETTINGS, max_players=min(
                        config.ARENA_MAX_PLAYERS, AUTO_SETTINGS["max_players"]))}, auto=True)
    jobs.submit_task(blueprint_job, sid, None)
    return sid


@router.get("/api/arena/sessions/{sid}")
def host_view(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    return _host_view(s, request)


class BlueprintIn(BaseModel):
    blueprint: dict
    rev: int


@router.put("/api/arena/sessions/{sid}/blueprint")
def save_blueprint(sid: str, body: BlueprintIn, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    if s["status"] not in ("setup", "lobby"):
        raise HTTPException(400, "The game plan can't be changed once the game has started. Use the live settings.")
    if s["rev"] != body.rev:
        raise HTTPException(409, "This game was changed in another window. Reload to see the latest version.")
    old = _bp(s)
    try:
        bp = arena.validate_blueprint(body.blueprint, old)
    except ArenaError as e:
        _bad(e)
    for k in ("extract", "content", "case_type", "industry", "recommended_preset", "recommendation_reason", "schema"):
        bp[k] = old.get(k, bp.get(k))
    with db.tx() as t:
        cur = t.execute("UPDATE arena_sessions SET blueprint_json=?, rev=rev+1, updated_at=? WHERE id=? AND rev=?",
                        (db.dumps(bp), db.now(), sid, body.rev))
        if not cur.rowcount:
            raise HTTPException(409, "This game was changed in another window. Reload to see the latest version.")
        _event(t, sid, "blueprint_edit", {"rubric_version": bp["rubric_version"]})
    return {"rev": body.rev + 1, "blueprint": bp, "problems": arena.start_problems(bp)}


class PresetApplyIn(BaseModel):
    preset: str


@router.post("/api/arena/sessions/{sid}/apply-preset")
def apply_preset(sid: str, body: PresetApplyIn, user=Depends(auth.current_user)):
    """Swap the rounds for a built-in preset, reusing the case content already generated (no new AI call)."""
    s = _own_session(sid, user)
    if s["status"] not in ("setup", "lobby") or body.preset not in arena.PRESETS:
        raise HTTPException(400, "Choose a preset before the game starts.")
    bp = _bp(s)
    content = {"round_texts": (bp.get("content") or {}).get("round_texts") or {}, "twists": bp["twists"],
               "wildcards": bp["wildcards"]}
    bp["rounds"] = [arena.make_round(m, content) for m in arena.PRESETS[body.preset]["modes"]]
    bp["preset"] = body.preset
    with db.tx() as t:
        t.execute("UPDATE arena_sessions SET blueprint_json=? WHERE id=?", (db.dumps(bp), sid))
        _event(t, sid, "preset", {"preset": body.preset})
        _bump(t, sid)
    return _host_view(_session(sid), None)


@router.post("/api/arena/sessions/{sid}/regenerate")
def regenerate_blueprint(sid: str, body: CreateIn, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    if s["status"] not in ("setup", "failed", "lobby"):
        raise HTTPException(400, "The game has already started.")
    with security.quota("arena", user["id"]):
        db.ex("UPDATE arena_sessions SET status='generating', rev=rev+1 WHERE id=?", (sid,))
    jobs.submit_task(blueprint_job, sid, body.preset)
    return _session_out(_session(sid))


@router.post("/api/arena/sessions/{sid}/open")
def open_lobby(sid: str, request: Request, user=Depends(auth.current_user)):
    """Approve the game plan and let teams join. Refused until every twist and simulation assumption is approved."""
    s = _own_session(sid, user)
    if s["status"] != "setup":
        raise HTTPException(400, "This session is not in set-up.")
    probs = arena.start_problems(_bp(s))
    if probs:
        raise HTTPException(400, " ".join(probs))
    with db.tx() as t:
        # the join window starts now, not when the plan was drafted (plans are drafted with the case, days ahead)
        t.execute("UPDATE arena_sessions SET status='lobby', expires_at=? WHERE id=?",
                  (db.now() + config.ARENA_SESSION_HOURS * 3600, sid))
        _event(t, sid, "lobby", {})
        _bump(t, sid)
    return _host_view(_session(sid), request)


@router.delete("/api/arena/sessions/{sid}")
def delete_session(sid: str, user=Depends(auth.current_user)):
    _own_session(sid, user)
    with db.tx(lock=_lock(sid)) as t:
        _purge(t, sid)
    return {"ok": True}


# presets ------------------------------------------------------------------------------------------
class PresetIn(BaseModel):
    name: str = Field(max_length=200)
    session_id: str = Field(max_length=40)


@router.get("/api/arena/presets")
def list_presets(user=Depends(auth.current_user)):
    mine = [{"id": p["id"], "name": p["name"], "config": db.loads(p["config_json"], {}), "created_at": p["created_at"]}
            for p in db.q("SELECT * FROM arena_presets WHERE user_id=? ORDER BY created_at DESC", (user["id"],))]
    return {"builtin": arena.PRESETS, "mine": mine}


@router.post("/api/arena/presets")
def save_preset(body: PresetIn, user=Depends(auth.current_user)):
    """Save this session's rounds, rubrics and settings to reuse with other cases."""
    s = _own_session(body.session_id, user)
    bp = _bp(s)
    name = body.name.strip()[:80]
    if not name:
        raise HTTPException(400, "Give the preset a name.")
    settings = {k: v for k, v in bp.get("settings", {}).items() if k != "team_names"}
    cfg = {"rounds": [{"mode": r["mode"], "minutes": r["minutes"]} for r in bp["rounds"]],
           "rubrics": bp.get("rubrics"), "settings": settings}
    pid = db.new_id()
    if db.q1("SELECT COUNT(*) AS n FROM arena_presets WHERE user_id=?", (user["id"],))["n"] >= 50:
        raise HTTPException(400, "You can keep up to 50 presets. Delete one first.")
    db.ex("INSERT INTO arena_presets (id, user_id, name, config_json, created_at) VALUES (?,?,?,?,?)",
          (pid, user["id"], name, db.dumps(cfg), db.now()))
    return {"id": pid, "name": name, "config": cfg}


@router.delete("/api/arena/presets/{pid}")
def delete_preset(pid: str, user=Depends(auth.current_user)):
    db.ex("DELETE FROM arena_presets WHERE id=? AND user_id=?", (pid, user["id"]))
    return {"ok": True}


# ------------------------------------------------------------------------------------------ host console
class ActionIn(BaseModel):
    action: str = Field(max_length=40)
    team_id: str = Field(default="", max_length=40)
    submission_id: str = Field(default="", max_length=40)
    seconds: int = 60
    category: str = Field(default="", max_length=200)
    on: bool = True
    settings: dict = {}
    round_idx: int = -1


LIVE_SETTINGS = ("calm", "leaderboard_to_teams", "share_submissions", "show_excerpts", "anonymous_review",
                 "revisions", "audience_vote", "powerups")


@router.post("/api/arena/sessions/{sid}/action")
def host_action(sid: str, body: ActionIn, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    bp = _bp(s)
    a = body.action
    now = db.now()
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        st = _st(s)
        rnd = _round(s, bp)
        live = s["status"] == "live"

        def need(cond, msg):
            if not cond:
                raise HTTPException(400, msg)

        if a == "start":
            need(s["status"] == "lobby", "Open the lobby first.")
            t.execute("UPDATE arena_sessions SET status='live' WHERE id=?", (sid,))
            _event(t, sid, "start", {})
        elif a == "release":
            need(live, "Start the game first.")
            need(s["round_state"] not in ("open", "paused"), "Lock the current round first.")
            nxt = s["round_idx"] + 1 if body.round_idx < 0 else body.round_idx
            need(0 <= nxt < len(bp["rounds"]), "There are no more rounds.")
            r = bp["rounds"][nxt]
            t.execute("""UPDATE arena_sessions SET round_idx=?, round_state='open', round_started_at=?, deadline_at=?,
                         paused_remaining=NULL, twist_released=? WHERE id=?""",
                      (nxt, now, now + r["minutes"] * 60, 1 if r["mode"] == "plot_twist" else s["twist_released"], sid))
            st.update({"phase": "main", "vote2_open": False, "audience": None, "spotlight": None})
            _event(t, sid, "round_release", {"round": nxt, "mode": r["mode"], "title": r["title"]})
            if r["mode"] == "plot_twist":
                tw = next((x for x in bp.get("twists") or [] if x["id"] == r.get("twist_id")), {})
                _event(t, sid, "twist_reveal", {"round": nxt, "title": tw.get("title"), "description": tw.get("description")})
        elif a == "pause":
            need(s["round_state"] == "open", "No round is running.")
            t.execute("UPDATE arena_sessions SET round_state='paused', paused_remaining=? WHERE id=?",
                      (max(0.0, (s["deadline_at"] or now) - now), sid))
            _event(t, sid, "pause", {"round": s["round_idx"]})
        elif a == "resume":
            need(s["round_state"] == "paused", "The round is not paused.")
            t.execute("UPDATE arena_sessions SET round_state='open', deadline_at=?, paused_remaining=NULL WHERE id=?",
                      (now + (s["paused_remaining"] or 0), sid))
            _event(t, sid, "resume", {"round": s["round_idx"]})
        elif a == "extend":
            need(s["round_state"] in ("open", "paused"), "No round is running.")
            secs = max(10, min(600, body.seconds))
            if s["round_state"] == "paused":
                t.execute("UPDATE arena_sessions SET paused_remaining=paused_remaining+? WHERE id=?", (secs, sid))
            else:
                t.execute("UPDATE arena_sessions SET deadline_at=? WHERE id=?",
                          (max(s["deadline_at"] or now, now) + secs, sid))
            _event(t, sid, "extend", {"round": s["round_idx"], "seconds": secs})
        elif a == "lock":
            need(rnd and s["round_state"] in ("open", "paused"), "No round is running.")
            t.execute("UPDATE arena_sessions SET round_state='locked', deadline_at=? WHERE id=?",
                      (min(s["deadline_at"] or now, now), sid))
            _event(t, sid, "lock", {"round": s["round_idx"], "phase": st.get("phase", "main")})
        elif a == "open_reply":
            need(rnd and rnd["mode"] == "challenge" and s["round_state"] == "locked" and st.get("phase") != "reply",
                 "Lock the challenge phase first.")
            t.execute("UPDATE arena_sessions SET round_state='open', deadline_at=? WHERE id=?",
                      (now + int(rnd.get("reply_minutes") or 4) * 60, sid))
            st["phase"] = "reply"
            _event(t, sid, "reply_open", {"round": s["round_idx"]})
        elif a in ("open_vote2", "close_vote2"):
            need(rnd and rnd["mode"] == "boardroom" and s["round_state"] in ("locked", "revealed"),
                 "Lock the Boardroom Battle round first.")
            st["vote2_open"] = a == "open_vote2"
            st["phase"] = "vote2" if a == "open_vote2" else "main"
            _event(t, sid, a, {"round": s["round_idx"]})
        elif a == "reveal":
            need(rnd and s["round_state"] == "locked", "Lock the round before revealing results.")
            pending = t.q1("""SELECT COUNT(*) AS n FROM arena_scores WHERE session_id=? AND round_idx=? AND
                              status='pending'""", (sid, s["round_idx"]))["n"]
            st["last_board"] = [{"team_id": r["team_id"], "rank": r["rank"]}
                                for r in arena.leaderboard(dict(s, state_json=db.dumps(st)), True)["rows"]]
            st["revealed"] = sorted(set(st.get("revealed") or []) | {s["round_idx"]})
            st["vote2_open"] = False
            t.execute("UPDATE arena_sessions SET round_state='revealed' WHERE id=?", (sid,))
            _event(t, sid, "reveal", {"round": s["round_idx"], "pending_scores": pending})
        elif a in ("hide_board", "show_board"):
            t.execute("UPDATE arena_sessions SET leaderboard_hidden=? WHERE id=?", (1 if a == "hide_board" else 0, sid))
            _event(t, sid, a, {})
        elif a == "audience_open":
            need(live and bp["settings"].get("audience_vote"), "Audience vote is turned off.")
            cat = body.category or "Most persuasive pitch"
            st["audience"] = {"open": True, "round": max(0, s["round_idx"]), "category": cat[:80]}
            _event(t, sid, "audience_open", st["audience"])
        elif a == "audience_close":
            st["audience"] = dict(st.get("audience") or {}, open=False)
            _event(t, sid, "audience_close", {})
        elif a == "spotlight":
            need(db.q1("SELECT 1 FROM arena_teams WHERE id=? AND session_id=?", (body.team_id, sid)), "Choose a team.")
            st["spotlight"] = {"team_id": body.team_id, "until": now + max(10, min(300, body.seconds))}
            _event(t, sid, "spotlight", {"team_id": body.team_id, "seconds": body.seconds})
        elif a == "spotlight_clear":
            st["spotlight"] = None
        elif a == "request_revision":
            need(db.q1("SELECT 1 FROM arena_teams WHERE id=? AND session_id=?", (body.team_id, sid)), "Choose a team.")
            st.setdefault("revision_requests", {})[body.team_id] = s["round_idx"]
            _event(t, sid, "revision_request", {"team_id": body.team_id, "round": s["round_idx"]})
        elif a == "disqualify_team":
            t.execute("UPDATE arena_teams SET disqualified=? WHERE id=? AND session_id=?",
                      (1 if body.on else 0, body.team_id, sid))
            _event(t, sid, "disqualify_team", {"team_id": body.team_id, "on": body.on})
        elif a in ("hide_submission", "approve_excerpt"):
            col = "hidden" if a == "hide_submission" else "excerpt_approved"
            res = t.execute(f"UPDATE arena_submissions SET {col}=? WHERE id=? AND session_id=?",
                            (1 if body.on else 0, body.submission_id, sid))
            need(res.rowcount, "Submission not found.")
            _event(t, sid, a, {"submission_id": body.submission_id, "on": body.on})
        elif a == "settings":
            bp["settings"].update({k: bool(v) for k, v in body.settings.items() if k in LIVE_SETTINGS})
            t.execute("UPDATE arena_sessions SET blueprint_json=? WHERE id=?", (db.dumps(bp), sid))
            _event(t, sid, "settings", {k: v for k, v in body.settings.items() if k in LIVE_SETTINGS})
        elif a == "end":
            need(s["status"] in ("live", "lobby"), "The game is not running.")
            played = list(range(0, s["round_idx"] + 1))
            st["last_board"] = [{"team_id": r["team_id"], "rank": r["rank"]}
                                for r in arena.leaderboard(dict(s, state_json=db.dumps(st)), True)["rows"]]
            st["revealed"] = sorted(set(st.get("revealed") or []) | set(played))
            st["debrief"] = {"status": "running"}
            st["audience"] = dict(st.get("audience") or {}, open=False) if st.get("audience") else None
            t.execute("""UPDATE arena_sessions SET status='ended', round_state=CASE WHEN round_state IN ('open','paused')
                         THEN 'locked' ELSE round_state END, leaderboard_hidden=0 WHERE id=?""", (sid,))
            _event(t, sid, "end", {"rounds_played": len(played)})
        else:
            raise HTTPException(400, "Unknown action.")
        _save_state(t, sid, st)
        _bump(t, sid)
    if a == "end":
        jobs.submit_task(debrief_job, sid)
    return _host_view(_session(sid), request)


@router.post("/api/arena/sessions/{sid}/debrief")
def regenerate_debrief(sid: str, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    if s["status"] != "ended":
        raise HTTPException(400, "End the game first.")
    with db.tx(lock=_lock(sid)) as t:
        st = _st(_fresh(t, sid))
        st["debrief"] = {"status": "running"}
        _save_state(t, sid, st)
        _bump(t, sid)
    jobs.submit_task(debrief_job, sid)
    return {"ok": True}


# scores -------------------------------------------------------------------------------------------
class OverrideIn(BaseModel):
    submission_id: str = Field(max_length=40)
    criteria: dict
    comment: str = Field(default="", max_length=2000)


class ApproveIn(BaseModel):
    comment: str = Field(default="", max_length=2000)
    release_feedback: bool = True


class BonusIn(BaseModel):
    team_id: str = Field(max_length=40)
    points: float
    reason: str = Field(max_length=1000)
    category: str = Field(default="discretionary", max_length=40)


@router.post("/api/arena/sessions/{sid}/scores/{score_id}/approve")
def approve_score(sid: str, score_id: str, body: ApproveIn, user=Depends(auth.current_user)):
    _own_session(sid, user)
    sc = db.q1("SELECT * FROM arena_scores WHERE id=? AND session_id=?", (score_id, sid))
    if not sc or sc["status"] != "ready":
        raise HTTPException(400, "Only a finished score can be approved.")
    with db.tx() as t:
        rj = db.loads(sc["rationale_json"], {}) or {}
        if body.release_feedback:
            rj["hold_feedback"] = False
        t.execute("UPDATE arena_scores SET approved=1, comment=?, rationale_json=? WHERE id=?",
                  (body.comment[:1000] or sc["comment"], db.dumps(rj), score_id))
        _event(t, sid, "score_approved", {"score_id": score_id, "team_id": sc["team_id"], "round": sc["round_idx"],
                                          "quality": sc["quality"], "by": user["id"], "comment": body.comment[:300]})
        _bump(t, sid)
    return {"ok": True}


@router.post("/api/arena/sessions/{sid}/override")
def override_score(sid: str, body: OverrideIn, user=Depends(auth.current_user)):
    """Instructor adjustment: a new score row (the AI score is kept), with the rubric version and comment."""
    s = _own_session(sid, user)
    bp = _bp(s)
    sub = db.q1("SELECT * FROM arena_submissions WHERE id=? AND session_id=?", (body.submission_id, sid))
    if not sub or sub["kind"] == "draft":
        raise HTTPException(404, "Submission not found.")
    rnd = bp["rounds"][sub["round_idx"]]
    if rnd["mode"] == "escape":
        crit_def = [{"key": "puzzles", "label": "Puzzles", "points": 100}]
    else:
        crit_def = arena.rubric_for(bp, rnd)
    before = arena._effective_scores(sid).get((sub["team_id"], sub["round_idx"]))
    prev = {c["key"]: c for c in db.loads(before["criteria_json"], []) or []} if before else {}
    criteria = []
    for c in crit_def:
        raw = body.criteria.get(c["key"], prev.get(c["key"], {}).get("score", 0))
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise HTTPException(400, f"Enter a number for “{c['label']}”.")
        if not 0 <= v <= c["points"]:
            raise HTTPException(400, f"“{c['label']}” must be between 0 and {c['points']}.")
        criteria.append({"key": c["key"], "label": c["label"], "points": c["points"], "score": v,
                         "rationale": prev.get(c["key"], {}).get("rationale", ""),
                         "evidence": prev.get(c["key"], {}).get("evidence", [])})
    quality = round(sum(c["score"] for c in criteria), 1)
    rationale = db.loads(before["rationale_json"], {}) if before else {}
    rationale = dict(rationale or {}, hold_feedback=False, instructor_comment=body.comment[:1000])
    scid = db.new_id()
    with db.tx() as t:
        t.execute("""INSERT INTO arena_scores (id, session_id, submission_id, team_id, round_idx, source, status,
                     rubric_version, criteria_json, quality, rationale_json, confidence, flags_json, approved, comment,
                     created_at) VALUES (?,?,?,?,?,'instructor','ready',?,?,?,?,?,?,1,?,?)""",
                  (scid, sid, sub["id"], sub["team_id"], sub["round_idx"], bp.get("rubric_version", 1),
                   db.dumps(criteria), quality, db.dumps(rationale), "high", "[]", body.comment[:1000], db.now()))
        _event(t, sid, "score_override", {"score_id": scid, "team_id": sub["team_id"], "round": sub["round_idx"],
                                          "before": before["quality"] if before else None, "after": quality,
                                          "before_source": before["source"] if before else None,
                                          "comment": body.comment[:300], "by": user["id"],
                                          "rubric_version": bp.get("rubric_version", 1)})
        _bump(t, sid)
    return {"score_id": scid, "quality": quality}


@router.post("/api/arena/sessions/{sid}/bonus")
def award_bonus(sid: str, body: BonusIn, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    bp = _bp(s)
    team = db.q1("SELECT * FROM arena_teams WHERE id=? AND session_id=?", (body.team_id, sid))
    if not team:
        raise HTTPException(404, "Team not found.")
    if body.category not in ("discretionary", "comeback", "rebuttal", "mission", "penalty"):
        raise HTTPException(400, "Unknown bonus type.")
    if not -10 <= body.points <= 10 or not body.reason.strip():
        raise HTTPException(400, "Give between -10 and 10 points and a reason.")
    if body.category == "comeback":
        cap = bp["settings"].get("comeback_max", 5)
        rows = arena.leaderboard(s, visible_only=True)["rows"]
        lower = {r["team_id"] for r in rows[len(rows) // 2:]}
        used = sum(b["bonus"] for b in db.q("SELECT bonus FROM arena_scores WHERE session_id=? AND team_id=? AND "
                                            "source='bonus' AND comment LIKE 'Comeback%'", (sid, body.team_id)))
        if body.team_id not in lower:
            raise HTTPException(400, "Comeback points are only for teams in the lower half of the leaderboard.")
        if body.points < 0 or used + body.points > cap:
            raise HTTPException(400, f"Comeback points are capped at {cap} per team.")
    src = "penalty" if body.points < 0 else "bonus"
    label = {"comeback": "Comeback", "rebuttal": "Rebuttal", "mission": "Secret mission", "penalty": "Penalty",
             "discretionary": "Instructor bonus"}[body.category]
    with db.tx(lock=_lock(sid)) as t:
        t.execute("""INSERT INTO arena_scores (id, session_id, team_id, round_idx, source, status, bonus, approved,
                     comment, created_at) VALUES (?,?,?,?,?,'ready',?,1,?,?)""",
                  (db.new_id(), sid, body.team_id, s["round_idx"], src, body.points,
                   f"{label}: {body.reason.strip()[:300]}", db.now()))
        _event(t, sid, "bonus", {"team_id": body.team_id, "points": body.points, "category": body.category,
                                 "reason": body.reason[:300], "by": user["id"]})
        _bump(t, sid)
    return {"ok": True}


class ReevalIn(BaseModel):
    submission_id: str = Field(max_length=40)


@router.post("/api/arena/sessions/{sid}/reevaluate")
def reevaluate(sid: str, body: ReevalIn, user=Depends(auth.current_user)):
    _own_session(sid, user)
    sub = db.q1("SELECT * FROM arena_submissions WHERE id=? AND session_id=?", (body.submission_id, sid))
    if not sub or sub["kind"] == "draft":
        raise HTTPException(404, "Submission not found.")
    with db.tx(lock=_lock(sid)) as t:
        scid = _new_score(t, _fresh(t, sid), sub["id"], sub["team_id"], sub["round_idx"], db.now())
        _event(t, sid, "reevaluate", {"submission_id": sub["id"]})
        _bump(t, sid)
    if not scid:
        raise HTTPException(429, "This game has used all its AI scorings. Score the answer by hand.")
    jobs.submit_eval(evaluate_job, scid)
    return {"score_id": scid}


class RebuttalIn(BaseModel):
    accept: bool


@router.post("/api/arena/sessions/{sid}/rebuttals/{eid}")
def decide_rebuttal(sid: str, eid: int, body: RebuttalIn, user=Depends(auth.current_user)):
    _own_session(sid, user)
    ev = db.q1("SELECT * FROM arena_events WHERE id=? AND session_id=? AND type='rebuttal'", (eid, sid))
    if not ev:
        raise HTTPException(404, "Rebuttal not found.")
    with db.tx(lock=_lock(sid)) as t:
        ev = t.q1("SELECT * FROM arena_events WHERE id=?", (eid,))
        p = db.loads(ev["payload_json"], {})
        if p.get("decided"):
            raise HTTPException(400, "Already decided.")
        p["decided"], p["accepted"] = True, body.accept
        t.execute("UPDATE arena_events SET payload_json=? WHERE id=?", (db.dumps(p), eid))
        if body.accept:
            t.execute("""INSERT INTO arena_scores (id, session_id, team_id, round_idx, source, status, bonus, approved,
                         comment, created_at) VALUES (?,?,?,?,'bonus','ready',2,1,?,?)""",
                      (db.new_id(), sid, p["team_id"], p.get("round", -1), "Rebuttal: valid evidence-based challenge",
                       db.now()))
        _event(t, sid, "rebuttal_decided", {"event_id": eid, "accepted": body.accept, "team_id": p["team_id"]})
        _bump(t, sid)
    return {"ok": True}


# exports --------------------------------------------------------------------------------------------
@router.get("/api/arena/sessions/{sid}/qr.svg")
def qr_code(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    return _qr(_join_url(request, s["code"]))


def _qr(url: str) -> Response:
    try:
        import segno
    except ImportError:
        raise HTTPException(501, "QR codes need the 'segno' package. Students can type the code instead.")
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=10, border=2, dark="#0f172a")
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.get("/api/arena/screen/{sid}/qr.svg")
def screen_qr(sid: str, request: Request, k: str = ""):
    s = _session(sid)
    _check_screen(s, k)
    return _qr(_join_url(request, s["code"]))


@router.get("/api/arena/sessions/{sid}/export.csv")
def export_csv(sid: str, kind: str = "results", user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    bp = _bp(s)
    buf = io.StringIO()
    w = csv.writer(buf)
    teams = {t["id"]: t for t in _teams(sid)}
    if kind == "audit":
        w.writerow(["time (UTC)", "team", "round", "source", "status", "rubric version", "quality", "bonus", "confidence",
                    "approved", "comment", "criteria"])
        for r in db.q("SELECT * FROM arena_scores WHERE session_id=? ORDER BY created_at, id", (sid,)):
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(r["created_at"])),
                        _cell(teams.get(r["team_id"], {}).get("name", "")),
                        bp["rounds"][r["round_idx"]]["title"] if 0 <= r["round_idx"] < len(bp["rounds"]) else "",
                        r["source"], r["status"], r["rubric_version"] or "", r["quality"], r["bonus"],
                        r["confidence"] or "", r["approved"], _cell(r["comment"]),
                        "; ".join(f"{c['key']}={c['score']}/{c['points']}" for c in db.loads(r["criteria_json"], []) or [])])
        w.writerow([])
        w.writerow(["time (UTC)", "event", "details"])
        for e in db.q("SELECT * FROM arena_events WHERE session_id=? ORDER BY id", (sid,)):
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(e["ts"])), e["type"], _cell(e["payload_json"])])
    else:
        board = arena.leaderboard(s, visible_only=False)
        hdr = ["rank", "team", "total", "quality", "speed", "bonus"]
        for i, r in enumerate(bp["rounds"]):
            hdr += [f"R{i + 1} {r['title']} quality", f"R{i + 1} speed"]
        hdr += ["awards"]
        w.writerow(hdr)
        aw = arena.awards(s, board) if s["status"] == "ended" else []
        for r in board["rows"]:
            row = [r["rank"], _cell(r["name"] + (" (disqualified)" if r["disqualified"] else "")), r["total"], r["quality"],
                   r["speed"], r["bonus"]]
            for i in range(len(bp["rounds"])):
                x = r["rounds"].get(i) or {}
                row += [x.get("quality", ""), x.get("speed", "")]
            row.append("; ".join(a["title"] for a in aw if a["team_id"] == r["team_id"]))
            w.writerow(row)
        w.writerow([])
        w.writerow([arena.SCORE_DISCLAIMER])
    name = re.sub(r"[^\w-]+", "-", s["title"])[:60] + ("-audit" if kind == "audit" else "-results")
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


# --------------------------------------------------------------------------------------------- views
def _round_public(s: dict, bp: dict, ridx: int) -> dict | None:
    if not 0 <= ridx < len(bp["rounds"]):
        return None
    r = bp["rounds"][ridx]
    out = {k: r.get(k) for k in ("id", "mode", "title", "purpose", "instructions", "minutes", "speed_bonus")}
    out["mode_name"] = MODES[r["mode"]]["name"]
    out["letter"] = MODES[r["mode"]]["letter"]
    out["rubric"] = [{k: c[k] for k in ("key", "label", "points", "description")} for c in arena.rubric_for(bp, r)]
    if r["mode"] == "plot_twist" and s["twist_released"]:
        tw = next((x for x in bp.get("twists") or [] if x["id"] == r.get("twist_id")), None)
        out["twist"] = {"title": tw["title"], "description": tw["description"]} if tw else None
    return out


def _timer(s: dict) -> dict:
    return {"state": s["round_state"], "deadline_at": s["deadline_at"], "remaining": _remaining(s),
            "server_now": db.now()}


def _score_feedback(sc: dict | None, show_feedback: bool) -> dict | None:
    if not sc:
        return None
    out = {"status": sc["status"], "source": sc["source"], "approved": bool(sc["approved"] or sc["source"] == "instructor")}
    if sc["status"] != "ready":
        return out
    rj = db.loads(sc["rationale_json"], {}) or {}
    out.update({"quality": sc["quality"], "criteria": db.loads(sc["criteria_json"], []),
                "rubric_version": sc["rubric_version"], "confidence": sc["confidence"]})
    if show_feedback and not rj.get("hold_feedback"):
        out.update({k: rj.get(k) for k in ("strengths", "gaps", "improvement", "claims", "defensible_alternatives",
                                           "instructor_comment")})
    else:
        out["criteria"] = [{k: c[k] for k in ("key", "label", "points", "score")} for c in out["criteria"] or []]
        out["feedback_held"] = True
    return out


def _host_view(s: dict, request: Request | None) -> dict:
    bp = _bp(s)
    st = _st(s)
    sid = s["id"]
    teams = _teams(sid)
    out = _session_out(s, request)
    out.update({"blueprint": bp, "state": {k: v for k, v in st.items() if k not in ("generated_content", "custom")},
                "timer": _timer(s), "leaderboard_hidden": bool(s["leaderboard_hidden"]),
                "join_url": _join_url(request, s["code"]), "screen_key": arena.screen_key(sid),
                "problems": arena.start_problems(bp) if bp.get("rounds") else [],
                "demo": settings.demo_mode()})
    if s["status"] in ("generating", "failed"):
        return out
    eff = arena._effective_scores(sid)
    ridx = s["round_idx"]
    tlist = []
    for i, t in enumerate(teams):
        members = db.q("SELECT id, display_name, joined_at FROM arena_members WHERE team_id=? ORDER BY joined_at", (t["id"],))
        subs = []
        if ridx >= 0:
            for sub in db.q("""SELECT * FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind IN
                               ('official','reply') ORDER BY server_ts""", (t["id"], ridx)):
                scs = db.q("SELECT * FROM arena_scores WHERE submission_id=? ORDER BY created_at, id", (sub["id"],))
                subs.append({"id": sub["id"], "kind": sub["kind"], "revision": sub["revision"],
                             "server_ts": sub["server_ts"], "complete": bool(sub["complete"]),
                             "hidden": bool(sub["hidden"]), "excerpt_approved": bool(sub["excerpt_approved"]),
                             "content": db.loads(sub["content_json"], {}),
                             "scores": [dict(x, criteria=db.loads(x["criteria_json"], []),
                                             rationale=db.loads(x["rationale_json"], {}),
                                             flags=db.loads(x["flags_json"], [])) for x in scs]})
        e = eff.get((t["id"], ridx))
        pu = db.loads(t["powerups_json"], {}) or {}
        tlist.append({"id": t["id"], "name": t["name"], "emblem": t["emblem"], "color": t["color"], "motto": t["motto"],
                      "pin": arena.team_pin(t["id"]), "disqualified": bool(t["disqualified"]),
                      "members": members, "mission": db.loads(t["mission_json"], None), "powerups": pu,
                      "status": _team_status(s, t, ridx), "submissions": subs,
                      "effective": {"id": e["id"], "source": e["source"], "status": e["status"],
                                    "quality": e["quality"], "approved": bool(e["approved"])} if e else None})
    out["teams_detail"] = tlist
    out["leaderboard"] = arena.leaderboard(s, visible_only=False)
    out["leaderboard_visible"] = arena.leaderboard(s, visible_only=True)
    rnd = _round(s, bp)
    if rnd and rnd["mode"] == "boardroom":
        out["distribution"] = _distribution(s, bp, ridx)
    if rnd and rnd["mode"] == "market_shock":
        out["simulation"] = {t["id"]: arena.simulate(bp, (db.loads(sub["content_json"], {}) or {}).get("allocation"))
                             for t in teams if (sub := _latest(sid, t["id"], ridx))}
    out["audience_results"] = _audience_results(s)
    out["rebuttals"] = [dict(id=e["id"], ts=e["ts"], **db.loads(e["payload_json"], {}))
                        for e in db.q("SELECT * FROM arena_events WHERE session_id=? AND type='rebuttal' ORDER BY id",
                                      (sid,))]
    out["events"] = [dict(id=e["id"], ts=e["ts"], type=e["type"], payload=db.loads(e["payload_json"], {}))
                     for e in db.q("SELECT * FROM arena_events WHERE session_id=? ORDER BY id DESC LIMIT 60", (sid,))]
    if s["status"] == "ended":
        out["awards"] = arena.awards(s, arena.leaderboard(s, visible_only=True))
    reg = evidence.register(*(lambda c: (c, db.loads(c["package_json"], {})))(db.q1("SELECT * FROM cases WHERE id=?",
                                                                                         (s["case_id"],))))
    out["register"] = [{k: e[k] for k in ("id", "label", "text", "origin")} for e in reg]
    return out


def _audience_results(s: dict) -> dict:
    a = _st(s).get("audience")
    if not a:
        return {}
    teams = {t["id"]: t["name"] for t in _teams(s["id"])}
    rows = db.q("""SELECT target, COUNT(*) n FROM arena_votes WHERE session_id=? AND round_idx=? AND kind='audience'
                   GROUP BY target ORDER BY n DESC""", (s["id"], a.get("round", 0)))
    return {"category": a.get("category"), "open": a.get("open"),
            "votes": [{"team": teams.get(r["target"], ""), "team_id": r["target"], "votes": r["n"]} for r in rows]}


def _feed(s: dict, bp: dict) -> list[dict]:
    """Projector activity feed: team names and approved excerpts only."""
    teams = {t["id"]: t for t in _teams(s["id"])}
    out = []
    for e in db.q("""SELECT * FROM arena_events WHERE session_id=? AND type IN ('submit','round_release','twist_reveal',
                     'reveal','bonus','rebuttal_decided','join') ORDER BY id DESC LIMIT 12""", (s["id"],)):
        p = db.loads(e["payload_json"], {}) or {}
        t = teams.get(p.get("team_id"))
        item = {"ts": e["ts"], "type": e["type"], "team": t["name"] if t else "", "emblem": t["emblem"] if t else ""}
        if e["type"] == "submit":
            item["text"] = "submitted" + (" a revision" if p.get("revision", 1) > 1 else "") + \
                           (" their reply" if p.get("kind") == "reply" else "")
            sub = db.q1("SELECT * FROM arena_submissions WHERE id=?", (p.get("submission_id"),))
            if sub and sub["excerpt_approved"] and not sub["hidden"] and bp["settings"].get("show_excerpts"):
                item["excerpt"] = _excerpt(db.loads(sub["content_json"], {}) or {})
        elif e["type"] == "round_release":
            item["text"] = f"Round {p.get('round', 0) + 1} released: {p.get('title', '')}"
        elif e["type"] == "twist_reveal":
            item["text"] = f"Plot twist: {p.get('title', '')}"
        elif e["type"] == "reveal":
            item["text"] = f"Results revealed for round {p.get('round', 0) + 1}"
        elif e["type"] == "bonus":
            item["text"] = f"{'+' if p.get('points', 0) >= 0 else ''}{p.get('points')} ({p.get('category')})"
        elif e["type"] == "rebuttal_decided":
            item["text"] = "won a rebuttal" if p.get("accepted") else "rebuttal not upheld"
        elif e["type"] == "join":
            item["text"] = "joined the arena"
        out.append(item)
    return out


def _board_public(s: dict) -> dict | None:
    if s["leaderboard_hidden"]:
        return None
    b = arena.leaderboard(s, visible_only=True)
    rows = [{k: r[k] for k in ("team_id", "name", "emblem", "color", "total", "quality", "speed", "bonus", "rank",
                               "movement", "disqualified")} for r in b["rows"]]
    return {"rows": rows, "highlights": b["highlights"], "counted_rounds": b["counted_rounds"]}


def _screen_view(s: dict, request: Request | None) -> dict:
    bp = _bp(s)
    st = _st(s)
    ridx = s["round_idx"]
    case = db.q1("SELECT title FROM cases WHERE id=?", (s["case_id"],)) or {}
    teams = _teams(s["id"])
    out = {"id": s["id"], "title": s["title"], "case_title": case.get("title", ""), "code": s["code"],
           "status": s["status"], "rev": s["rev"], "round_idx": ridx, "rounds": len(bp.get("rounds") or []),
           "round": _round_public(s, bp, ridx), "timer": _timer(s), "phase": st.get("phase", "main"),
           "calm": bool(bp.get("settings", {}).get("calm")), "join_url": _join_url(request, s["code"]),
           "teams": [{"id": t["id"], "name": t["name"], "emblem": t["emblem"], "color": t["color"],
                      "disqualified": bool(t["disqualified"]), "status": _team_status(s, t, ridx),
                      "members": db.q1("SELECT COUNT(*) n FROM arena_members WHERE team_id=?", (t["id"],))["n"]}
                     for t in teams],
           "leaderboard": _board_public(s), "leaderboard_hidden": bool(s["leaderboard_hidden"]),
           "feed": _feed(s, bp), "audience": _audience_results(s) if st.get("audience") else None,
           "revealed": st.get("revealed") or []}
    sp = st.get("spotlight")
    if sp and sp.get("until", 0) > db.now():
        t = next((x for x in teams if x["id"] == sp["team_id"]), None)
        out["spotlight"] = {"team": t["name"] if t else "", "emblem": t["emblem"] if t else "", "until": sp["until"]}
    rnd = _round(s, bp)
    if rnd and rnd["mode"] == "boardroom" and (s["round_state"] in ("locked", "revealed") or st.get("vote2_open")):
        out["distribution"] = _distribution(s, bp, ridx)
    if rnd and rnd["mode"] == "market_shock" and s["round_state"] == "revealed":
        out["simulation"] = [{"team": t["name"], "emblem": t["emblem"],
                              **arena.simulate(bp, (db.loads(sub["content_json"], {}) or {}).get("allocation"))}
                             for t in teams if (sub := _latest(s["id"], t["id"], ridx))]
        out["metric_labels"] = arena.METRIC_LABELS
    if s["status"] == "ended":
        b = arena.leaderboard(s, visible_only=True)
        out["awards"] = [{k: a[k] for k in ("title", "team", "team_id", "why", "kind")} for a in arena.awards(s, b)]
        out["disclaimer"] = arena.SCORE_DISCLAIMER
        out["reflection_prompt"] = arena.REFLECTION_PROMPT
    return out


@router.get("/api/arena/screen/{sid}")
def screen_view(sid: str, request: Request, k: str = ""):
    s = _session(sid)
    _check_screen(s, k)
    return _screen_view(s, request)


# --------------------------------------------------------------------------------------------- teams
@router.get("/api/arena/lookup/{code}")
def lookup(code: str, request: Request):
    # Generous: a whole lecture hall may share one address.
    security.rate_limit("arena-lookup:" + security.ip_key(request), 600, 600)
    s = db.q1("SELECT * FROM arena_sessions WHERE code=?", (code.strip().upper(),))
    if not s or s["status"] not in ("lobby", "live"):
        raise HTTPException(404, "No live Case Arena with that code. Check the code on the classroom screen.")
    if s["expires_at"] < db.now():
        raise HTTPException(410, "This Case Arena session has expired.")
    bp = _bp(s)
    teams = _teams(s["id"])
    taken = {t["name"] for t in teams}
    stt = bp["settings"]
    if stt.get("play_mode") == "individual":
        teams = []   # never list classmates' names on the join screen
    case = db.q1("SELECT title FROM cases WHERE id=?", (s["case_id"],)) or {}
    return {"title": s["title"], "case_title": case.get("title", ""), "status": s["status"],
            "teams": [{"name": t["name"], "emblem": t["emblem"], "color": t["color"]} for t in teams],
            "available_names": [n for n in stt.get("team_names") or [] if n not in taken][:max(0, stt["teams"] - len(teams))],
            "allow_custom_names": stt.get("allow_custom_names", True), "multi_device": stt.get("multi_device", True),
            "full": len(teams) >= stt["teams"] or _players(s["id"]) >= stt["max_players"],
            "play_mode": stt.get("play_mode", "teams"), "players": _players(s["id"]),
            "max_players": stt["max_players"], "emblems": arena.EMBLEMS, "colors": arena.COLORS,
            "privacy": "Only the team name and the names you type are stored, with this game. Your instructor can delete the game and everything in it."}


class JoinIn(BaseModel):
    code: str = Field(max_length=20)
    team_name: str = Field(max_length=200)
    member_name: str = Field(default="", max_length=200)
    pin: str = Field(default="", max_length=20)
    emblem: str = Field(default="", max_length=20)
    color: str = Field(default="", max_length=20)
    motto: str = Field(default="", max_length=200)


@router.post("/api/arena/join")
def join(body: JoinIn, request: Request):
    security.rate_limit("arena-join:" + security.ip_key(request), 300, 600)
    code = body.code.strip().upper()
    name = re.sub(r"\s+", " ", body.team_name).strip()[:40]
    member = re.sub(r"\s+", " ", body.member_name).strip()[:40]
    first = db.q1("SELECT id FROM arena_sessions WHERE code=?", (code,))
    if not first:
        raise HTTPException(404, "No live Case Arena with that code.")
    with db.tx(lock=_lock(first["id"])) as t:
        s = _fresh(t, first["id"])
        if s["status"] not in ("lobby", "live"):
            raise HTTPException(404, "No live Case Arena with that code.")
        if s["expires_at"] < db.now():
            raise HTTPException(410, "This Case Arena session has expired.")
        bp = _bp(s)
        stt = bp["settings"]
        solo = stt.get("play_mode") == "individual"
        if solo:
            name = name or member
            member = name
        if not name:
            raise HTTPException(400, "Type your name." if solo else "Choose a team name.")
        team = t.q1("SELECT * FROM arena_teams WHERE session_id=? AND lower(name)=lower(?)", (s["id"], name))
        if team:
            fails = t.q1("SELECT COUNT(*) AS n FROM arena_events WHERE session_id=? AND type='pin_fail' AND ts>?",
                         (s["id"], db.now() - 300))["n"]
            if fails >= 30:
                raise HTTPException(429, "Too many wrong PINs. Wait a few minutes, or ask your instructor.")
            if not stt.get("multi_device", True):
                raise HTTPException(400, "This team name is taken, and each team plays on one device.")
            if not hmac.compare_digest(body.pin.strip(), arena.team_pin(team["id"])):
                # Recorded outside the transaction that is about to be rolled back by the error.
                db.ex("INSERT INTO arena_events (session_id, ts, type, payload_json) VALUES (?,?,?,?)",
                      (s["id"], db.now(), "pin_fail", "{}"))
                if solo:
                    raise HTTPException(403, "Someone has already joined with that name. If it is you on another "
                                             "device, enter the 4-digit PIN from your first screen; otherwise add "
                                             "your surname or initial.")
                raise HTTPException(403, "That team already exists. Enter its 4-digit team PIN (shown on your "
                                         "teammate's screen) to join it.")
            created = False
            if solo:
                member = ""   # the same student on another device: not a new player
        else:
            n = t.q1("SELECT COUNT(*) AS n FROM arena_teams WHERE session_id=?", (s["id"],))["n"]
            if n >= stt["teams"]:
                raise HTTPException(400, f"The game is full ({stt['teams']} players)." if solo else
                                    "All team places are taken. Join an existing team with its PIN.")
            if not solo and name not in (stt.get("team_names") or []) and not stt.get("allow_custom_names", True):
                raise HTTPException(400, "Choose one of the team names offered.")
            tid = _team_id()
            emblem, color = arena.pick_identity(set(), n)
            emblem = body.emblem if body.emblem in arena.EMBLEMS else emblem
            color = body.color if re.fullmatch(r"#[0-9a-fA-F]{6}", body.color or "") else color
            missions = bp.get("missions") or []
            mission = missions[n % len(missions)] if stt.get("missions") and missions else None
            t.execute("""INSERT INTO arena_teams (id, session_id, name, emblem, color, motto, token_hash, powerups_json,
                         mission_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                      (tid, s["id"], name, emblem, color, body.motto.strip()[:60],
                       arena.token_hash(arena.team_token(tid)), "{}", db.dumps(mission), db.now()))
            team = t.q1("SELECT * FROM arena_teams WHERE id=?", (tid,))
            created = True
            _event(t, s["id"], "join", {"team_id": tid})
        mid = None
        if member:
            mid = db.new_id()
            t.execute("INSERT INTO arena_members (id, team_id, display_name, joined_at) VALUES (?,?,?,?)",
                      (mid, team["id"], member, db.now()))
        if _players(s["id"], t) > stt["max_players"]:   # checked after the insert; the transaction rolls back
            raise HTTPException(400, f"This game is full: it allows {stt['max_players']} students. Ask your "
                                     "instructor, or share a teammate's phone.")
        _bump(t, s["id"])
    return {"token": arena.team_token(team["id"]), "team": {"id": team["id"], "name": team["name"]},
            "pin": arena.team_pin(team["id"]), "created": created, "member_id": mid, "code": code}


class IdentityIn(BaseModel):
    emblem: str = Field(default="", max_length=20)
    color: str = Field(default="", max_length=20)
    motto: str = Field(default="", max_length=200)


@router.put("/api/arena/play/identity")
def set_identity(body: IdentityIn, ta=Depends(team_auth)):
    team, s = ta
    emblem = body.emblem if body.emblem in arena.EMBLEMS else team["emblem"]
    color = body.color if re.fullmatch(r"#[0-9a-fA-F]{6}", body.color or "") else team["color"]
    with db.tx() as t:
        t.execute("UPDATE arena_teams SET emblem=?, color=?, motto=? WHERE id=?",
                  (emblem, color, body.motto.strip()[:60], team["id"]))
        _bump(t, s["id"])
    return {"ok": True}


@router.get("/api/arena/play/state")
def team_view(ta=Depends(team_auth)):
    team, s = ta
    return _team_view(s, team)


def _team_view(s: dict, team: dict) -> dict:
    bp = _bp(s)
    st = _st(s)
    sid, ridx = s["id"], s["round_idx"]
    teams = _teams(sid)
    team = next((t for t in teams if t["id"] == team["id"]), team)
    case = db.q1("SELECT * FROM cases WHERE id=?", (s["case_id"],))
    pkg = db.loads(case["package_json"], {})
    reg = {e["id"]: e for e in evidence.register(case, pkg)}
    pu = db.loads(team["powerups_json"], {}) or {}
    members = db.q("SELECT id, display_name FROM arena_members WHERE team_id=? ORDER BY joined_at", (team["id"],))
    out = {"session": {"id": sid, "title": s["title"], "case_title": case["title"], "status": s["status"],
                       "rev": s["rev"], "rounds": len(bp["rounds"]), "code": s["code"]},
           "team": {"id": team["id"], "name": team["name"], "emblem": team["emblem"], "color": team["color"],
                    "motto": team["motto"], "pin": arena.team_pin(team["id"]),
                    "disqualified": bool(team["disqualified"]), "members": [m["display_name"] for m in members]},
           "round_idx": ridx, "round": _round_public(s, bp, ridx), "timer": _timer(s),
           "phase": st.get("phase", "main"), "settings": {k: bp["settings"].get(k) for k in
                                                          ("revisions", "powerups", "audience_vote", "calm")},
           "mission": db.loads(team["mission_json"], None) if bp["settings"].get("missions") else None,
           "powerups": [{"key": k, **v, "used": k in pu} for k, v in arena.POWERUPS.items()]
           if bp["settings"].get("powerups") else [],
           "roles": arena.team_roles(members, ridx) if bp["settings"].get("roles_rotation") else [],
           "role_names": list(arena.TEAM_ROLES)}
    if ridx >= 0 and s["status"] in ("live", "ended"):
        rnd = bp["rounds"][ridx]
        stage = "reply" if st.get("phase") == "reply" else "main"
        out["stage"] = stage
        out["form"] = arena.form_for(rnd, stage)
        out["options"] = _option_names(bp)
        out["evidence"] = [{k: reg[e][k] for k in ("id", "label", "text")} for e in rnd.get("evidence") or [] if e in reg]
        out["status"] = _team_status(s, team, ridx)
        d = _draft(sid, team["id"], ridx, stage)
        out["draft"] = db.loads(d["content_json"], {}) if d else {}
        out["draft_saved_at"] = d["server_ts"] if d else None
        mine = db.q("""SELECT id, kind, revision, server_ts, complete, hidden, content_json FROM arena_submissions WHERE
                       team_id=? AND round_idx=? AND kind IN ('official','reply') ORDER BY server_ts""", (team["id"], ridx))
        out["submissions"] = [{"id": m["id"], "kind": m["kind"], "revision": m["revision"], "server_ts": m["server_ts"],
                               "complete": bool(m["complete"]), "content": db.loads(m["content_json"], {})} for m in mine]
        allowed_rev = (rnd.get("revisions") if rnd.get("revisions") is not None else bp["settings"].get("revisions"))
        req = (st.get("revision_requests") or {}).get(team["id"]) == ridx
        out["can_revise"] = bool(allowed_rev or req)
        out["revision_requested"] = req
        if "clue" in pu and pu["clue"].get("round") == ridx:
            out["clue"] = rnd.get("clue") or "Re-read the evidence listed for this round."
        if pu.get("extra_time", {}).get("round") == ridx:
            out["extra_seconds"] = 30
        if rnd["mode"] == "plot_twist":
            prev = next((i for i in range(ridx - 1, -1, -1) if bp["rounds"][i]["mode"] in ("boardroom", "first_mover")), None)
            if prev is not None:
                sub = _latest(sid, team["id"], prev)
                out["previous_decision"] = db.loads(sub["content_json"], {}) if sub else None
        if rnd["mode"] == "challenge":
            anon = bp["settings"].get("anonymous_review", True)
            rival, rsub = _rival(s, bp, teams, team["id"], ridx)
            out["rival"] = {"name": "Rival team" if anon else rival["name"],
                            "content": db.loads(rsub["content_json"], {})} if rival else None
            if stage == "reply":
                out["challenges_received"] = [{"from": "A rival team" if anon else t["name"],
                                               "content": db.loads(c["content_json"], {})}
                                              for t, c in _challengers(s, bp, teams, team["id"], ridx)]
        if rnd["mode"] == "negotiation":
            role, partner = _role_for(bp, teams, team["id"])
            prole, _ = _role_for(bp, teams, partner["id"]) if partner else (None, None)
            out["role"] = role
            out["partner"] = {"name": partner["name"], "stakeholder": prole["stakeholder"] if prole else ""} if partner else None
        if rnd["mode"] == "market_shock":
            m = bp.get("market") or {}
            out["levers"] = [{k: lv[k] for k in ("id", "name", "description")} for lv in m.get("levers") or []]
            out["model"] = {"levers": m.get("levers"), "assumptions": m.get("assumptions"),
                            "metric_labels": arena.METRIC_LABELS}
            if ridx in (st.get("revealed") or []):
                sub = _latest(sid, team["id"], ridx)
                if sub:
                    out["consequence"] = arena.simulate(bp, (db.loads(sub["content_json"], {}) or {}).get("allocation"))
                    out["shock"] = {k: m["shock"][k] for k in ("title", "description")} if m.get("shock") else None
        if rnd["mode"] == "wildcard":
            out["wildcard"] = (_wildcard_for(bp, team, rnd, ridx) or {}).get("text")
        if rnd["mode"] == "escape":
            out["escape"] = _escape_state(s, bp, team, ridx)
        if rnd["mode"] == "boardroom" and st.get("vote2_open"):
            v = db.q1("SELECT target FROM arena_votes WHERE session_id=? AND round_idx=? AND voter=? AND kind='decision2'",
                      (sid, ridx, team["id"]))
            out["vote2"] = {"open": True, "distribution": _distribution(s, bp, ridx), "my_vote": v["target"] if v else None}
    aud = st.get("audience")
    if aud and aud.get("open"):
        v = db.q1("SELECT target FROM arena_votes WHERE session_id=? AND round_idx=? AND voter=? AND kind='audience'",
                  (sid, aud.get("round", 0), team["id"]))
        out["audience"] = {"category": aud.get("category"), "my_vote": v["target"] if v else None,
                           "teams": [{"id": t["id"], "name": t["name"], "emblem": t["emblem"]} for t in teams
                                     if t["id"] != team["id"] and not t["disqualified"]]}
    # results of revealed rounds (own team only), leaderboard if allowed
    eff = arena._effective_scores(sid)
    results = []
    for i in sorted(st.get("revealed") or []):
        sc = eff.get((team["id"], i))
        results.append({"round_idx": i, "title": bp["rounds"][i]["title"], "score": _score_feedback(sc, True)})
    out["results"] = results
    if bp["settings"].get("leaderboard_to_teams", True) or s["status"] == "ended":
        out["leaderboard"] = _board_public(s)
    if bp["settings"].get("share_submissions") and ridx in (st.get("revealed") or []):
        out["shared_submissions"] = [{"team": t["name"], "content": db.loads(sub["content_json"], {})}
                                     for t in teams if t["id"] != team["id"]
                                     and (sub := _latest(sid, t["id"], ridx)) and not sub["hidden"]]
    if s["status"] == "ended":
        b = arena.leaderboard(s, visible_only=True)
        out["awards"] = [{k: a[k] for k in ("title", "team", "team_id", "why", "kind")} for a in arena.awards(s, b)]
        out["reflection_prompt"] = arena.REFLECTION_PROMPT
        out["disclaimer"] = arena.SCORE_DISCLAIMER
        out["mission_reveal"] = True
    return out


def _escape_state(s: dict, bp: dict, team: dict, ridx: int) -> dict:
    d = _draft(s["id"], team["id"], ridx)
    prog = ((db.loads(d["content_json"], {}) or {}).get("progress") if d else None) or {}
    puzzles = bp.get("puzzles") or []
    cur = next((i for i in range(len(puzzles)) if not (prog.get(str(i)) or {}).get("done")), len(puzzles))
    items = []
    for i, p in enumerate(puzzles):
        stt = prog.get(str(i)) or {}
        it = {"idx": i, "kind": p["kind"], "locked": i > cur, "solved": bool(stt.get("solved")),
              "done": bool(stt.get("done")), "attempts": stt.get("attempts", 0), "inference": p.get("inference", False)}
        if i <= cur:
            it.update({"prompt": p["prompt"], "options": p["options"]})
            if stt.get("hint"):
                it["hint"] = p.get("hint", "")
        if stt.get("done"):
            it.update({"explanation": p.get("explanation", ""), "evidence": p.get("evidence", []),
                       "answer": p["options"][p["answer_index"]]})
        items.append(it)
    return {"puzzles": items, "current": cur, "finished": bool(_latest(s["id"], team["id"], ridx))}


def _accepting(s: dict, team: dict, rnd: dict, stage: str) -> None:
    st = _st(s)
    req = (st.get("revision_requests") or {}).get(team["id"]) == s["round_idx"]
    if team["disqualified"]:
        raise HTTPException(403, "Your team has been paused by the instructor.")
    if s["status"] != "live":
        raise HTTPException(400, "The game is not running.")
    if (st.get("phase") == "reply") != (stage == "reply"):
        raise HTTPException(400, "This part of the round is closed.")
    if req and stage == "main":
        return
    if s["round_state"] == "paused":
        raise HTTPException(400, "The round is paused. Your draft is saved; submit when it resumes.")
    if s["round_state"] != "open":
        raise HTTPException(400, "Submissions for this round are closed.")
    pu = db.loads(team["powerups_json"], {}) or {}
    extra = 30 if (pu.get("extra_time") or {}).get("round") == s["round_idx"] else 0
    if s["deadline_at"] and db.now() > s["deadline_at"] + extra + GRACE:
        raise HTTPException(400, "Time is up for this round. Your draft is saved.")


class DraftIn(BaseModel):
    round_idx: int
    content: dict
    stage: str = Field(default="main", max_length=10)


@router.put("/api/arena/play/draft")
def save_draft(body: DraftIn, ta=Depends(team_auth)):
    """Autosave. Drafts are private to the team: never shown on the projector or to other teams."""
    team, s = ta
    if body.round_idx != s["round_idx"] or s["status"] != "live":
        raise HTTPException(400, "This round is not active.")
    bp = _bp(s)
    if bp["rounds"][body.round_idx]["mode"] == "escape":
        raise HTTPException(400, "Escape answers are saved as you go.")
    raw = db.dumps(body.content)
    if len(raw) > 30000:
        raise HTTPException(413, "Your draft is too long.")
    rev = 0 if body.stage != "reply" else -1
    now = db.now()
    with db.tx(lock=_lock(s["id"])) as t:
        had = t.q1("""SELECT id FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind='draft'
                      AND revision=?""", (team["id"], body.round_idx, rev))
        if had:
            t.execute("UPDATE arena_submissions SET content_json=?, server_ts=? WHERE id=?", (raw, now, had["id"]))
        else:
            t.execute("""INSERT INTO arena_submissions (id, session_id, team_id, round_idx, kind, revision, content_json,
                         server_ts) VALUES (?,?,?,?,'draft',?,?,?)""",
                      (db.new_id(), s["id"], team["id"], body.round_idx, rev, raw, now))
            _bump(t, s["id"])  # status changes to "drafting"
    return {"saved_at": now}


class SubmitIn(BaseModel):
    round_idx: int
    content: dict
    client_key: str = Field(max_length=100)
    stage: str = Field(default="main", max_length=10)


def _receipt(sub: dict, duplicate: bool = False, missing: list | None = None) -> dict:
    return {"submission_id": sub["id"], "revision": sub["revision"], "server_ts": sub["server_ts"],
            "complete": bool(sub["complete"]), "duplicate": duplicate, "missing": missing or [], "kind": sub["kind"]}


@router.post("/api/arena/play/submit")
def submit(body: SubmitIn, ta=Depends(team_auth)):
    """Official team answer. Idempotent on client_key (safe to retry after a dropped connection); the server's
    clock is the only timestamp that counts."""
    team, s = ta
    if not re.fullmatch(r"[\w-]{8,64}", body.client_key or ""):
        raise HTTPException(400, "Missing submission key. Reload the page and try again.")
    dup = db.q1("SELECT * FROM arena_submissions WHERE session_id=? AND client_key=?", (s["id"], body.client_key))
    if dup:
        if dup["team_id"] != team["id"]:
            raise HTTPException(409, "Submission key already used.")
        return _receipt(dup, duplicate=True)
    bp = _bp(s)
    if body.round_idx != s["round_idx"] or not 0 <= body.round_idx < len(bp["rounds"]):
        raise HTTPException(400, "This round is not active.")
    rnd = bp["rounds"][body.round_idx]
    if rnd["mode"] == "escape":
        raise HTTPException(400, "Answer the puzzles one at a time.")
    stage = "reply" if body.stage == "reply" else "main"
    if stage == "reply" and rnd["mode"] != "challenge":
        raise HTTPException(400, "This round has no reply stage.")
    try:
        content, complete, missing = arena.clean_content(rnd, body.content, stage, bp)
    except ArenaError as e:
        _bad(e)
    kind = "reply" if stage == "reply" else "official"
    with db.tx(lock=_lock(s["id"])) as t:
        s = _fresh(t, s["id"])
        team = t.q1("SELECT * FROM arena_teams WHERE id=?", (team["id"],))
        dup = t.q1("SELECT * FROM arena_submissions WHERE session_id=? AND client_key=?", (s["id"], body.client_key))
        if dup:
            return _receipt(dup, duplicate=True)
        _accepting(s, team, rnd, stage)
        st = _st(s)
        last = t.q1("""SELECT * FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind=?
                       ORDER BY revision DESC LIMIT 1""", (team["id"], body.round_idx, kind))
        if last and last["revision"] >= config.ARENA_MAX_ANSWERS_PER_ROUND:
            raise HTTPException(409, "Your team has used all its answers for this round.")
        allowed = rnd.get("revisions") if rnd.get("revisions") is not None else bp["settings"].get("revisions")
        requested = (st.get("revision_requests") or {}).get(team["id"]) == body.round_idx
        if last and not allowed and not requested:
            raise HTTPException(409, "Your team has already submitted for this round. Revisions are turned off.")
        revision = (last["revision"] + 1) if last else 1
        sub_id, now = db.new_id(), db.now()
        t.execute("""INSERT INTO arena_submissions (id, session_id, team_id, round_idx, kind, revision, content_json,
                     client_key, server_ts, complete) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                  (sub_id, s["id"], team["id"], body.round_idx, kind, revision, db.dumps(content), body.client_key,
                   now, 1 if complete else 0))
        if requested:
            st["revision_requests"].pop(team["id"], None)
            _save_state(t, s["id"], st)
        score_id = _new_score(t, s, sub_id, team["id"], body.round_idx, now)
        _event(t, s["id"], "submit", {"team_id": team["id"], "submission_id": sub_id, "round": body.round_idx,
                                      "revision": revision, "kind": kind, "complete": complete, "server_ts": now})
        _bump(t, s["id"])
        sub = t.q1("SELECT * FROM arena_submissions WHERE id=?", (sub_id,))
    if score_id:
        jobs.submit_eval(evaluate_job, score_id)
    return _receipt(sub, missing=missing)


class PuzzleIn(BaseModel):
    round_idx: int
    puzzle_idx: int
    answer: int


@router.post("/api/arena/play/puzzle")
def answer_puzzle(body: PuzzleIn, ta=Depends(team_auth)):
    """Evidence Escape: puzzles unlock one at a time. After three wrong attempts a puzzle can be skipped (0 points)."""
    team, s = ta
    bp = _bp(s)
    if body.round_idx != s["round_idx"] or bp["rounds"][body.round_idx]["mode"] != "escape":
        raise HTTPException(400, "This round is not an Evidence Escape.")
    rnd = bp["rounds"][body.round_idx]
    puzzles = bp.get("puzzles") or []
    with db.tx(lock=_lock(s["id"])) as t:
        s = _fresh(t, s["id"])
        team = t.q1("SELECT * FROM arena_teams WHERE id=?", (team["id"],))
        _accepting(s, team, rnd, "main")
        if t.q1("SELECT 1 AS x FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind='official'",
                (team["id"], body.round_idx)):
            raise HTTPException(400, "Your team has already finished this escape.")
        d = t.q1("""SELECT * FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind='draft'
                    AND revision=0""", (team["id"], body.round_idx))
        prog = ((db.loads(d["content_json"], {}) or {}).get("progress") if d else None) or {}
        cur = next((i for i in range(len(puzzles)) if not (prog.get(str(i)) or {}).get("done")), len(puzzles))
        if body.puzzle_idx != cur:
            raise HTTPException(400, "Solve the puzzles in order.")
        p = puzzles[cur]
        stt = prog.setdefault(str(cur), {"attempts": 0})
        skip = body.answer == -1
        if skip and stt.get("attempts", 0) < 3:
            raise HTTPException(400, "You can skip a puzzle after three attempts.")
        correct = False
        if not skip:
            if not 0 <= body.answer < len(p["options"]):
                raise HTTPException(400, "Choose one of the options.")
            stt["attempts"] = stt.get("attempts", 0) + 1
            correct = body.answer == p["answer_index"]
        if correct:
            stt["solved"] = True
        if correct or skip:
            stt["done"] = True
        now = db.now()
        content = {"progress": prog}
        if d:
            t.execute("UPDATE arena_submissions SET content_json=?, server_ts=? WHERE id=?", (db.dumps(content), now, d["id"]))
        else:
            t.execute("""INSERT INTO arena_submissions (id, session_id, team_id, round_idx, kind, revision, content_json,
                         server_ts) VALUES (?,?,?,?,'draft',0,?,?)""",
                      (db.new_id(), s["id"], team["id"], body.round_idx, db.dumps(content), now))
        finished = all((prog.get(str(i)) or {}).get("done") for i in range(len(puzzles)))
        receipt = None
        if finished:
            receipt = _finish_escape(t, s, bp, team, body.round_idx, prog)
        _bump(t, s["id"])
    return {"correct": correct, "skipped": skip, "attempts": stt.get("attempts", 0), "finished": finished,
            "receipt": receipt,
            "explanation": p.get("explanation") if (correct or skip) else None}


def _finish_escape(t, s: dict, bp: dict, team: dict, ridx: int, prog: dict) -> dict:
    ev = arena.score_escape(bp, prog)
    solved = sum(1 for v in prog.values() if v.get("solved"))
    sub_id, now = db.new_id(), db.now()
    content = {"progress": prog, "solved": solved, "of": len(bp.get("puzzles") or [])}
    t.execute("""INSERT INTO arena_submissions (id, session_id, team_id, round_idx, kind, revision, content_json,
                 client_key, server_ts, complete) VALUES (?,?,?,?,'official',1,?,?,?,?)""",
              (sub_id, s["id"], team["id"], ridx, db.dumps(content), "escape-" + sub_id, now,
               1 if solved == content["of"] else 0))
    t.execute("""INSERT INTO arena_scores (id, session_id, submission_id, team_id, round_idx, source, status,
                 rubric_version, criteria_json, quality, rationale_json, confidence, flags_json, created_at)
                 VALUES (?,?,?,?,?,'auto','ready',?,?,?,?,?,?,?)""",
              (db.new_id(), s["id"], sub_id, team["id"], ridx, bp.get("rubric_version", 1), db.dumps(ev["criteria"]),
               ev["quality"], db.dumps({"strengths": [f"Solved {solved} of {content['of']} puzzles."], "gaps": [],
                                        "improvement": "", "claims": []}), "high", "[]", now))
    _event(t, s["id"], "submit", {"team_id": team["id"], "submission_id": sub_id, "round": ridx, "revision": 1,
                                  "kind": "official", "complete": solved == content["of"], "server_ts": now})
    return {"submission_id": sub_id, "server_ts": now, "solved": solved, "of": content["of"], "quality": ev["quality"]}


@router.post("/api/arena/play/finish-escape")
def finish_escape(ta=Depends(team_auth)):
    team, s = ta
    bp = _bp(s)
    rnd = _round(s, bp)
    if not rnd or rnd["mode"] != "escape":
        raise HTTPException(400, "This round is not an Evidence Escape.")
    with db.tx(lock=_lock(s["id"])) as t:
        s = _fresh(t, s["id"])
        team = t.q1("SELECT * FROM arena_teams WHERE id=?", (team["id"],))
        _accepting(s, team, rnd, "main")
        if t.q1("SELECT 1 AS x FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind='official'",
                (team["id"], s["round_idx"])):
            raise HTTPException(400, "Already finished.")
        d = t.q1("""SELECT * FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind='draft'
                    AND revision=0""", (team["id"], s["round_idx"]))
        prog = ((db.loads(d["content_json"], {}) or {}).get("progress") if d else None) or {}
        receipt = _finish_escape(t, s, bp, team, s["round_idx"], prog)
        _bump(t, s["id"])
    return receipt


class PowerupIn(BaseModel):
    kind: str = Field(max_length=40)
    target_team: str = Field(default="", max_length=40)
    claim: str = Field(default="", max_length=2000)
    evidence: str = Field(default="", max_length=1000)


@router.post("/api/arena/play/powerup")
def use_powerup(body: PowerupIn, ta=Depends(team_auth)):
    """One-time power-ups with transparent costs (see arena.POWERUPS)."""
    team, s = ta
    bp = _bp(s)
    if not bp["settings"].get("powerups") or body.kind not in arena.POWERUPS:
        raise HTTPException(400, "Power-ups are turned off.")
    rnd = _round(s, bp)
    with db.tx(lock=_lock(s["id"])) as t:
        s = _fresh(t, s["id"])
        team = t.q1("SELECT * FROM arena_teams WHERE id=?", (team["id"],))
        pu = db.loads(team["powerups_json"], {}) or {}
        if body.kind in pu:
            raise HTTPException(400, "Your team has already used this power-up.")
        ridx = s["round_idx"]
        if s["status"] != "live" or not rnd:
            raise HTTPException(400, "Wait for a round to start.")
        result: dict = {}
        if body.kind in ("clue", "extra_time", "evidence_reveal", "swap"):
            if s["round_state"] != "open":
                raise HTTPException(400, "Use this while the round is open.")
        if body.kind == "clue":
            result["clue"] = rnd.get("clue") or "Re-read the evidence listed for this round."
            t.execute("""INSERT INTO arena_scores (id, session_id, team_id, round_idx, source, status, bonus, approved,
                         comment, created_at) VALUES (?,?,?,?,'penalty','ready',-3,0,?,?)""",
                      (db.new_id(), s["id"], team["id"], ridx, "Power-up cost: Ask for a Clue", db.now()))
        elif body.kind == "extra_time":
            if not s["deadline_at"]:
                raise HTTPException(400, "This round has no timer.")
            result["extra_seconds"] = 30
        elif body.kind == "evidence_reveal":
            if rnd["mode"] != "escape":
                raise HTTPException(400, "Evidence Reveal works in the Evidence Escape round.")
            d = t.q1("""SELECT * FROM arena_submissions WHERE team_id=? AND round_idx=? AND kind='draft'
                        AND revision=0""", (team["id"], ridx))
            prog = ((db.loads(d["content_json"], {}) or {}).get("progress") if d else None) or {}
            puzzles = bp.get("puzzles") or []
            cur = next((i for i in range(len(puzzles)) if not (prog.get(str(i)) or {}).get("done")), None)
            if cur is None:
                raise HTTPException(400, "All puzzles are finished.")
            prog.setdefault(str(cur), {"attempts": 0})["hint"] = True
            if d:
                t.execute("UPDATE arena_submissions SET content_json=? WHERE id=?", (db.dumps({"progress": prog}), d["id"]))
            else:
                t.execute("""INSERT INTO arena_submissions (id, session_id, team_id, round_idx, kind, revision,
                             content_json, server_ts) VALUES (?,?,?,?,'draft',0,?,?)""",
                          (db.new_id(), s["id"], team["id"], ridx, db.dumps({"progress": prog}), db.now()))
            result["hint"] = puzzles[cur].get("hint", "")
        elif body.kind == "swap":
            if rnd["mode"] != "wildcard":
                raise HTTPException(400, "Swap a Constraint works in the Wildcard round.")
            if _latest(s["id"], team["id"], ridx):
                raise HTTPException(400, "Swap before you submit.")
            wcs = bp.get("wildcards") or []
            cur = _wildcard_for(bp, team, rnd, ridx)
            choices = [w for w in wcs if not cur or w["id"] != cur["id"]]
            if not choices:
                raise HTTPException(400, "There is no other wildcard to draw.")
            new = choices[(len(team["id"]) + ridx) % len(choices)]
            result["wildcard"] = new["text"]
            pu["swap"] = {"round": ridx, "wildcard_id": new["id"]}
        elif body.kind == "rebuttal":
            target = db.q1("SELECT * FROM arena_teams WHERE id=? AND session_id=?", (body.target_team, s["id"]))
            if not target or target["id"] == team["id"]:
                raise HTTPException(400, "Choose another team's claim to challenge.")
            if len(body.claim.strip()) < 10 or len(body.evidence.strip()) < 2:
                raise HTTPException(400, "State the claim and the evidence that contradicts it.")
            _event(t, s["id"], "rebuttal", {"team_id": team["id"], "target_team": target["id"],
                                            "target_name": target["name"], "team_name": team["name"],
                                            "claim": body.claim.strip()[:500], "evidence": body.evidence.strip()[:300],
                                            "round": ridx, "decided": False})
            result["pending"] = True
        if body.kind != "swap":
            pu[body.kind] = {"round": ridx, "at": db.now()}
        t.execute("UPDATE arena_teams SET powerups_json=? WHERE id=?", (db.dumps(pu), team["id"]))
        _event(t, s["id"], "powerup", {"team_id": team["id"], "kind": body.kind, "round": ridx})
        _bump(t, s["id"])
    return result


class VoteIn(BaseModel):
    kind: str = Field(max_length=20)
    target: str = Field(max_length=200)
    rationale: str = Field(default="", max_length=2000)


@router.post("/api/arena/play/vote")
def vote(body: VoteIn, ta=Depends(team_auth)):
    team, s = ta
    bp = _bp(s)
    st = _st(s)
    if body.kind == "decision2":
        rnd = _round(s, bp)
        if not (rnd and rnd["mode"] == "boardroom" and st.get("vote2_open")):
            raise HTTPException(400, "The second vote is not open.")
        if body.target not in _option_names(bp) + ["Our own option"]:
            raise HTTPException(400, "Choose one of the options.")
        ridx = s["round_idx"]
    elif body.kind == "audience":
        aud = st.get("audience") or {}
        if not aud.get("open"):
            raise HTTPException(400, "The audience vote is not open.")
        tgt = db.q1("SELECT * FROM arena_teams WHERE id=? AND session_id=?", (body.target, s["id"]))
        if not tgt or tgt["id"] == team["id"]:
            raise HTTPException(400, "Vote for another team.")
        ridx = aud.get("round", 0)
    else:
        raise HTTPException(400, "Unknown vote.")
    with db.tx(lock=_lock(s["id"])) as t:
        t.execute("DELETE FROM arena_votes WHERE session_id=? AND round_idx=? AND voter=? AND kind=?",
                  (s["id"], ridx, team["id"], body.kind))
        t.execute("""INSERT INTO arena_votes (id, session_id, round_idx, voter, kind, target, created_at)
                     VALUES (?,?,?,?,?,?,?)""",
                  (db.new_id(), s["id"], ridx, team["id"], body.kind, body.target, db.now()))
        _event(t, s["id"], "vote", {"team_id": team["id"], "kind": body.kind, "target": body.target,
                                    "rationale": body.rationale.strip()[:500], "round": ridx})
        _bump(t, s["id"])
    return {"ok": True}


# ---------------------------------------------------------------------------------------- WebSocket
@router.websocket("/ws/arena/{sid}")
async def arena_socket(ws: WebSocket, sid: str):
    """Change notifications only: {"rev": n, "now": server time}. Each client then fetches its own view."""
    k, tok = ws.query_params.get("k"), ws.query_params.get("t")
    try:
        s = await asyncio.to_thread(_session, sid)
        if tok:
            team = await asyncio.to_thread(_team_from_token, tok)
            ok = team["session_id"] == sid
        elif k:
            ok = hmac.compare_digest(arena.screen_key(sid), k)
        else:
            # Browsers do not apply the Origin check to sockets, so do it here before trusting the cookie.
            if not security._origin_allowed(Headers(scope=ws.scope)):
                raise HTTPException(403, "")
            u = await asyncio.to_thread(auth.session_for, ws.cookies.get("cw_session"))
            ok = bool(u) and u["id"] == s["user_id"]
    except HTTPException:
        ok = False
    if not ok:
        await ws.close(code=4403)
        return
    await ws.accept()
    w = _watch.get(sid)
    if not w:
        w = _watch[sid] = {"rev": s["rev"], "ev": asyncio.Event(), "n": 0}
        w["n"] = 1
        w["task"] = asyncio.create_task(_watcher(sid, w))
    else:
        w["n"] += 1
    if w["n"] > 400:   # far more than a class of 100 with its phones, console and projector
        w["n"] -= 1
        await ws.close(code=4429)
        return
    try:
        while True:
            if w["rev"] is None:
                await ws.close(code=4404)
                return
            ev = w["ev"]
            await ws.send_text(json.dumps({"rev": w["rev"], "now": time.time()}))
            try:
                await asyncio.wait_for(ev.wait(), timeout=15)   # a change, or a heartbeat every 15 s
            except asyncio.TimeoutError:
                pass
    except Exception:   # the phone went away (closed tab, lost network): nothing to clean up but the count
        return
    finally:
        w["n"] -= 1


# One database watcher per game, shared by every connected phone, projector and console: a class of 100 costs
# the same few queries a second as a class of 10. Each change wakes all sockets of that game at once.
_watch: dict[str, dict] = {}


async def _watcher(sid: str, w: dict) -> None:
    try:
        while w["n"] > 0:
            row = await asyncio.to_thread(db.q1, "SELECT rev FROM arena_sessions WHERE id=?", (sid,))
            rev = row["rev"] if row else None
            if rev != w["rev"]:
                w["rev"] = rev
                old, w["ev"] = w["ev"], asyncio.Event()
                old.set()
            if rev is None:
                break
            await asyncio.sleep(0.5)
    finally:
        if _watch.get(sid) is w:
            _watch.pop(sid, None)
        w["ev"].set()
