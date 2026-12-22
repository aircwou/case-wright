"""Live quiz HTTP and WebSocket routes (thin: the rules live in backend/quiz.py).

Three audiences, each with its own check:
  * the teacher (signed-in owner of the case): writing, editing, hosting, results;
  * players (no account): a signed player token issued at join time, stored hashed, sent as X-Quiz-Player;
  * the classroom projector: a per-quiz screen key, so the classroom PC needn't be signed in.
Players and the projector never receive the correct option, an explanation or anyone's answer before the reveal.

Live updates: clients hold a WebSocket that only announces "something changed" (the quiz revision) and then fetch their
own filtered view over HTTP. If the socket drops they poll.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import re
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.datastructures import Headers

from ..accounts import auth
from .. import config
from ..core import db
from ..live import fun, workers, session as live, quiz
from ..web import limits, security
from .access import own_case as _own_case

router = APIRouter()


# ------------------------------------------------------------------------------------------- helpers
def _load(sid: str) -> dict:
    """A quiz, after moving a question that has finished on to its reveal."""
    s = quiz.tick(sid)
    if not s:
        raise HTTPException(404, "Quiz not found.")
    return s


def _own_session(sid: str, user: dict) -> dict:
    s = db.q1("SELECT * FROM quiz_sessions WHERE id=? AND user_id=?", (sid, user["id"]))
    if not s:
        raise HTTPException(404, "Quiz not found.")
    return _load(sid)


def _own_ready_case(cid: str, user: dict) -> dict:
    c = _own_case(cid, user)
    if c["status"] != "ready" or not c["package_json"]:
        raise HTTPException(400, "The case is not finished yet.")
    return c


def _check_screen(sid: str, k: str) -> dict:
    s = db.q1("SELECT * FROM quiz_sessions WHERE id=?", (sid,))
    if not s or not k or not hmac.compare_digest(quiz.screen_key(sid), k):
        raise HTTPException(403, "This projector link is not valid. Open it again from the host console.")
    return _load(sid)


def player_auth(x_quiz_player: str | None = Header(default=None)) -> tuple[dict, dict]:
    p, s = quiz.player_from_token(x_quiz_player)
    # Polling is steady and a class shares one address, so the limit is per player.
    security.rate_limit("quiz-play:" + p["id"], 400, 60)
    return p, s


# ------------------------------------------------------------------------------------------- teacher
class CreateIn(BaseModel):
    count: int = 10
    time_limit: int = 20
    title: str = Field(default="", max_length=200)


@router.post("/api/cases/{cid}/quiz")
def create_quiz(cid: str, body: CreateIn, user=Depends(auth.current_user)):
    """Start writing a live quiz from a finished case. The questions appear for the teacher to edit."""
    case = _own_ready_case(cid, user)
    if body.count not in quiz.COUNTS:
        raise HTTPException(400, f"Choose {', '.join(map(str, quiz.COUNTS))} questions.")
    if body.time_limit not in quiz.TIMES:
        raise HTTPException(400, f"Choose {', '.join(map(str, quiz.TIMES))} seconds per question.")
    with security.quota("quiz", user["id"]):
        sid = quiz.create(case, user["id"], body.count, body.time_limit, body.title.strip())
    workers.submit_task(quiz.generate_job, sid)
    return quiz.session_out(_load(sid))


@router.get("/api/cases/{cid}/quiz")
def case_quizzes(cid: str, user=Depends(auth.current_user)):
    _own_case(cid, user)
    return [quiz.session_out(s) for s in db.q("SELECT * FROM quiz_sessions WHERE case_id=? AND user_id=? "
                                              "ORDER BY created_at DESC", (cid, user["id"]))]


@router.get("/api/quiz/sessions")
def list_sessions(user=Depends(auth.current_user)):
    """Every live quiz of this teacher, newest first."""
    return [quiz.session_out(s) for s in db.q("SELECT * FROM quiz_sessions WHERE user_id=? ORDER BY created_at DESC LIMIT 200",
                                              (user["id"],))]


@router.get("/api/quiz/meta")
def meta(user=Depends(auth.current_user)):
    return {"counts": quiz.COUNTS, "times": quiz.TIMES, "max_questions": quiz.MAX_QUESTIONS,
            "max_players": config.QUIZ_MAX_PLAYERS, "types": quiz.TYPES}


@router.get("/api/quiz/sessions/{sid}")
def host_view(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    return quiz.host_view(s, live.join_url(request, f'quiz-play/{s["code"]}'))


class QuestionsIn(BaseModel):
    questions: list[dict] = Field(max_length=quiz.MAX_QUESTIONS)
    rev: int


@router.put("/api/quiz/sessions/{sid}/questions")
def save_questions(sid: str, body: QuestionsIn, user=Depends(auth.current_user)):
    _own_session(sid, user)
    qs = quiz.save_questions(sid, body.questions, body.rev)
    return {"questions": qs, "rev": db.q1("SELECT rev FROM quiz_sessions WHERE id=?", (sid,))["rev"]}


@router.post("/api/quiz/sessions/{sid}/questions/{index}/regenerate")
def regenerate_question(sid: str, index: int, user=Depends(auth.current_user)):
    """Replace one question with a new one (the teacher waits for it)."""
    s = _own_session(sid, user)
    if s["status"] not in ("setup", "lobby"):
        raise HTTPException(400, "The questions can't be changed once the quiz has started.")
    case = db.q1("SELECT * FROM cases WHERE id=?", (s["case_id"],))
    if not case or not case["package_json"]:
        raise HTTPException(400, "The case is not available.")
    with security.quota("quiz", user["id"]):
        pass
    q = quiz.regenerate_one(case, s, index)
    return {"question": q, "rev": db.q1("SELECT rev FROM quiz_sessions WHERE id=?", (sid,))["rev"]}


@router.post("/api/quiz/sessions/{sid}/regenerate")
def regenerate_all(sid: str, user=Depends(auth.current_user)):
    """Write the whole quiz again (after a failure, or to start over)."""
    _own_session(sid, user)
    with security.quota("quiz", user["id"]):
        quiz.regenerate_all(sid)
    return quiz.session_out(_load(sid))


@router.post("/api/quiz/sessions/{sid}/open")
def open_lobby(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    quiz.open_lobby(sid)
    s = _load(sid)
    return quiz.host_view(s, live.join_url(request, f'quiz-play/{s["code"]}'))


class ActionIn(BaseModel):
    action: str = Field(max_length=20)
    rev: int | None = None


@router.post("/api/quiz/sessions/{sid}/action")
def host_action(sid: str, body: ActionIn, request: Request, user=Depends(auth.current_user)):
    _own_session(sid, user)
    quiz.act(sid, body.action, body.rev)
    s = _load(sid)
    return quiz.host_view(s, live.join_url(request, f'quiz-play/{s["code"]}'))


@router.delete("/api/quiz/sessions/{sid}")
def delete_session(sid: str, user=Depends(auth.current_user)):
    _own_session(sid, user)
    with db.tx(lock=quiz._lock(sid)) as t:
        quiz.purge(t, sid)
    return {"ok": True}


@router.delete("/api/quiz/sessions/{sid}/players/{pid}")
def remove_player(sid: str, pid: str, user=Depends(auth.current_user)):
    """Remove a player, for example one with an unsuitable nickname. They can join again with another."""
    _own_session(sid, user)
    quiz.remove_player(sid, pid)
    return {"ok": True}


@router.get("/api/fun/stamps")
def fun_stamps(user=Depends(auth.current_user)):
    """The stamps the host can choose from: the built-in ones and any the host added under frontend/shared/fun/custom."""
    return fun.listing()


@router.post("/api/quiz/sessions/{sid}/gallery")
def show_gallery(sid: str, body: limits.GalleryIn, user=Depends(auth.current_user)):
    """Put the gallery wall of marked players on the projector, or take it down."""
    _own_session(sid, user)
    return quiz.set_gallery(sid, body.on)


@router.post("/api/quiz/sessions/{sid}/players/{pid}/fun")
def player_fun(sid: str, pid: str, body: limits.FunIn, user=Depends(auth.current_user)):
    """A playful mark on a player: a stamp, a funny stand-in name on the big screen, or a one-off meme card."""
    _own_session(sid, user)
    return quiz.set_fun(sid, pid, stamp=body.stamp, rename=body.rename, card=body.card, clear=body.clear)


@router.get("/api/quiz/sessions/{sid}/qr.svg")
def qr_code(sid: str, request: Request, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    return live.qr(live.join_url(request, f'quiz-play/{s["code"]}'))


@router.get("/api/quiz/sessions/{sid}/export.csv")
def export_csv(sid: str, user=Depends(auth.current_user)):
    s = _own_session(sid, user)
    name = re.sub(r"[^\w-]+", "-", s["title"])[:60] or "quiz"
    return Response(quiz.export_csv(s), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}-results.csv"'})


# ------------------------------------------------------------------------------------------- projector
@router.get("/api/quiz/screen/{sid}")
def screen_view(sid: str, request: Request, k: str = ""):
    s = _check_screen(sid, k)
    return quiz.screen_view(s, live.join_url(request, f'quiz-play/{s["code"]}'))


@router.get("/api/quiz/screen/{sid}/qr.svg")
def screen_qr(sid: str, request: Request, k: str = ""):
    s = _check_screen(sid, k)
    return live.qr(live.join_url(request, f'quiz-play/{s["code"]}'))


# --------------------------------------------------------------------------------------------- players
@router.get("/api/quiz/lookup/{code}")
def lookup(code: str, request: Request):
    # Generous: a whole lecture hall may share one address.
    security.rate_limit("quiz-lookup:" + security.ip_key(request), 600, 600)
    return quiz.lookup(code)


class JoinIn(BaseModel):
    code: str = Field(max_length=20)
    name: str = Field(max_length=200)


@router.post("/api/quiz/join")
def join(body: JoinIn, request: Request):
    security.rate_limit("quiz-join:" + security.ip_key(request), 300, 600)
    p, token, s = quiz.join(body.code, body.name)
    return {"token": token, "player": p, "code": s["code"], "session_id": s["id"]}


@router.get("/api/quiz/play")
def play_view(pa=Depends(player_auth)):
    p, s = pa
    s = _load(s["id"])
    return quiz.player_view(s, p)


class AnswerIn(BaseModel):
    q_index: int = Field(ge=0, le=1000)
    choice: int = Field(ge=0, le=10)


@router.post("/api/quiz/answer")
def answer(body: AnswerIn, request: Request, pa=Depends(player_auth)):
    p, s = pa
    security.rate_limit("quiz-answer:" + p["id"], 30, 60)
    quiz.answer(p, s["id"], body.q_index, body.choice)
    return {"locked": True}     # never says whether it was right


# ---------------------------------------------------------------------------------------- WebSocket
@router.websocket("/ws/quiz/{sid}")
async def quiz_socket(ws: WebSocket, sid: str):
    """Change notifications only: {"rev": n, "now": server time}. Each client then fetches its own view."""
    k, tok = ws.query_params.get("k"), ws.query_params.get("t")
    try:
        s = await asyncio.to_thread(db.q1, "SELECT * FROM quiz_sessions WHERE id=?", (sid,))
        if not s:
            ok = False
        elif tok:
            p, _ = await asyncio.to_thread(quiz.player_from_token, tok)
            ok = p["session_id"] == sid
        elif k:
            ok = hmac.compare_digest(quiz.screen_key(sid), k)
        else:
            # Browsers do not apply the Origin check to sockets, so do it here before trusting the cookie.
            if not security._origin_allowed(Headers(scope=ws.scope)):
                raise HTTPException(403, "")
            u = await asyncio.to_thread(auth.session_for, ws.cookies.get("cw_session"))
            ok = bool(u) and u["id"] == s["user_id"]
    except (HTTPException, quiz.QuizError):
        ok = False
    if not ok:
        await ws.close(code=4403)
        return
    await ws.accept()
    await live.serve(ws, "quiz_sessions", sid, s["rev"])