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
import hmac
from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from ..live import arena, workers, session as live, arena_host, arena_play
from ..accounts import auth
from .. import config
from ..core import db, settings
from ..cases import evidence
from ..web import limits, security
from ..live.arena import MODES
from .access import own_case as _own_case
from ..live.arena_session import (
    _bp,
    _bump,
    _fresh,
    _host_view,
    _leader,
    _lock,
    _purge,
    _save_state,
    _screen_view,
    _session_out,
    _st,
    _team_view,
    debrief_job,
)
from ..live.arena_host import _own_session, _session

router = APIRouter()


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
    return arena_host.rankings(sid, user)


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
    return arena_host.create_session(cid, body, user)


@router.get("/api/arena/sessions/{sid}")
def host_view(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    return _host_view(s, request)


class BlueprintIn(BaseModel):
    blueprint: dict
    rev: int


@router.put("/api/arena/sessions/{sid}/blueprint")
def save_blueprint(sid: str, body: BlueprintIn, user=Depends(auth.current_user)):
    return arena_host.save_blueprint(sid, body, user)


class PresetApplyIn(BaseModel):
    preset: str


@router.post("/api/arena/sessions/{sid}/apply-preset")
def apply_preset(sid: str, body: PresetApplyIn, user=Depends(auth.current_user)):
    return arena_host.apply_preset(sid, body, user)


@router.post("/api/arena/sessions/{sid}/regenerate")
def regenerate_blueprint(sid: str, body: CreateIn, user=Depends(auth.current_user)):
    return arena_host.regenerate_blueprint(sid, body, user)


@router.post("/api/arena/sessions/{sid}/open")
def open_lobby(sid: str, request: Request, user=Depends(auth.current_user)):
    return arena_host.open_lobby(sid, request, user)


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
    return arena_host.host_action(sid, body, request, user)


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
    workers.submit_task(debrief_job, sid)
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
    return arena_host.approve_score(sid, score_id, body, user)


@router.post("/api/arena/sessions/{sid}/override")
def override_score(sid: str, body: OverrideIn, user=Depends(auth.current_user)):
    return arena_host.override_score(sid, body, user)


@router.post("/api/arena/sessions/{sid}/gallery")
def team_gallery(sid: str, body: limits.GalleryIn, user=Depends(auth.current_user)):
    return arena_host.set_gallery(sid, body.on, user)


@router.post("/api/arena/sessions/{sid}/teams/{tid}/fun")
def team_fun(sid: str, tid: str, body: limits.FunIn, user=Depends(auth.current_user)):
    return arena_host.set_fun(sid, tid, body, user)


@router.post("/api/arena/sessions/{sid}/bonus")
def award_bonus(sid: str, body: BonusIn, user=Depends(auth.current_user)):
    return arena_host.award_bonus(sid, body, user)


class ReevalIn(BaseModel):
    submission_id: str = Field(max_length=40)


@router.post("/api/arena/sessions/{sid}/reevaluate")
def reevaluate(sid: str, body: ReevalIn, user=Depends(auth.current_user)):
    return arena_host.reevaluate(sid, body, user)


class RebuttalIn(BaseModel):
    accept: bool


@router.post("/api/arena/sessions/{sid}/rebuttals/{eid}")
def decide_rebuttal(sid: str, eid: int, body: RebuttalIn, user=Depends(auth.current_user)):
    return arena_host.decide_rebuttal(sid, eid, body, user)


# exports --------------------------------------------------------------------------------------------
@router.get("/api/arena/sessions/{sid}/qr.svg")
def qr_code(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    return live.qr(live.join_url(request, f'play/{s["code"]}'))


@router.get("/api/arena/screen/{sid}/qr.svg")
def screen_qr(sid: str, request: Request, k: str = ""):
    s = _session(sid)
    _check_screen(s, k)
    return live.qr(live.join_url(request, f'play/{s["code"]}'))


@router.get("/api/arena/sessions/{sid}/export.csv")
def export_csv(sid: str, kind: str = "results", user=Depends(auth.current_user)):
    return arena_host.export_csv(sid, kind, user)


@router.get("/api/arena/screen/{sid}")
def screen_view(sid: str, request: Request, k: str = ""):
    s = _session(sid)
    _check_screen(s, k)
    return _screen_view(s, request)


# --------------------------------------------------------------------------------------------- teams
@router.get("/api/arena/lookup/{code}")
def lookup(code: str, request: Request):
    # Generous: a whole lecture hall may share one address.
    return arena_play.lookup(code, request)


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
    return arena_play.join(body, request)


class IdentityIn(BaseModel):
    emblem: str = Field(default="", max_length=20)
    color: str = Field(default="", max_length=20)
    motto: str = Field(default="", max_length=200)


@router.put("/api/arena/play/identity")
def set_identity(body: IdentityIn, ta=Depends(team_auth)):
    return arena_play.set_identity(body, ta)


@router.get("/api/arena/play/state")
def team_view(ta=Depends(team_auth)):
    team, s = ta
    return _team_view(s, team)


class DraftIn(BaseModel):
    round_idx: int
    content: dict
    stage: str = Field(default="main", max_length=10)


@router.put("/api/arena/play/draft")
def save_draft(body: DraftIn, ta=Depends(team_auth)):
    return arena_play.save_draft(body, ta)


class SubmitIn(BaseModel):
    round_idx: int
    content: dict
    client_key: str = Field(max_length=100)
    stage: str = Field(default="main", max_length=10)


@router.post("/api/arena/play/submit")
def submit(body: SubmitIn, ta=Depends(team_auth)):
    return arena_play.submit(body, ta)


class PuzzleIn(BaseModel):
    round_idx: int
    puzzle_idx: int
    answer: int


@router.post("/api/arena/play/puzzle")
def answer_puzzle(body: PuzzleIn, ta=Depends(team_auth)):
    return arena_play.answer_puzzle(body, ta)


@router.post("/api/arena/play/finish-escape")
def finish_escape(ta=Depends(team_auth)):
    return arena_play.finish_escape(ta)


class PowerupIn(BaseModel):
    kind: str = Field(max_length=40)
    target_team: str = Field(default="", max_length=40)
    claim: str = Field(default="", max_length=2000)
    evidence: str = Field(default="", max_length=1000)


@router.post("/api/arena/play/powerup")
def use_powerup(body: PowerupIn, ta=Depends(team_auth)):
    return arena_play.use_powerup(body, ta)


class VoteIn(BaseModel):
    kind: str = Field(max_length=20)
    target: str = Field(max_length=200)
    rationale: str = Field(default="", max_length=2000)


@router.post("/api/arena/play/vote")
def vote(body: VoteIn, ta=Depends(team_auth)):
    return arena_play.vote(body, ta)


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
    await live.serve(ws, "arena_sessions", sid, s["rev"])
