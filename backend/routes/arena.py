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
import re
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.datastructures import Headers

from .. import arena, auth, config, db, evidence, jobs, security, settings
from ..arena import ArenaError, MODES
from .access import own_case as _own_case
from ..arena_session import (
    GRACE,
    LIVE_SETTINGS,
    _bp,
    _bump,
    _cell,
    _event,
    _finish_escape,
    _fresh,
    _host_view,
    _insert_session,
    _join_url,
    _latest,
    _leader,
    _lock,
    _new_score,
    _option_names,
    _players,
    _purge,
    _receipt,
    _round,
    _save_state,
    _screen_view,
    _session_out,
    _st,
    _team_id,
    _team_view,
    _teams,
    _watcher,
    _wildcard_for,
    blueprint_job,
    debrief_job,
    evaluate_job,
)

router = APIRouter()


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


def _own_ready_case(cid: str, user: dict) -> tuple[dict, dict]:
    c = _own_case(cid, user)
    if c["status"] != "ready" or not c["package_json"]:
        raise HTTPException(400, "The case is not finished yet.")
    return c, db.loads(c["package_json"], {})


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


_eval_tries: dict[str, int] = {}


# ------------------------------------------------------------------------------------- instructor setup
class CreateIn(BaseModel):
    preset: str | None = Field(default=None, max_length=40)
    preset_id: str | None = Field(default=None, max_length=40)
    title: str = Field(default="", max_length=200)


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


