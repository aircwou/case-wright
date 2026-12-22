"""Live quiz: a Kahoot-style class game made from a finished case.

Pure rules (scoring, ranking, names, question checking), the question-writing job, a game's state and its three read
models (host, projector screen, player). The HTTP and WebSocket adapters live in routes/quiz.py and call this module;
backend/jobs.py calls it too, so the job runner does not depend on the web layer.

Rules that keep the game fair and the answers secret:
  * Every time is the server's. A question opens at `question_started_at`; an answer is accepted until the time limit
    plus a small network grace, and is scored on how long the server says it took.
  * A player's score changes only when a question is revealed, never when an answer arrives, so no view can show
    "right or wrong" early. Players and the projector never receive the correct option before the reveal.
  * The question is revealed by `tick()`: when its time (plus grace) is over, or when everyone has answered. Every
    read calls it, so the game moves on without anyone pressing a button.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import re
import secrets
import threading
import unicodedata

from . import arena, workers, fun, session as live
from .. import config
from ..core import db, settings
from ..cases import demo
from ..ai_services import llm

log = logging.getLogger("casewright.quiz")

GRACE = 2.0                       # seconds of network grace after a question's time is over
COUNTS = (5, 10, 15, 20)          # questions to write
TIMES = (10, 20, 30, 60)          # seconds per question offered in the editor
MIN_TIME, MAX_TIME = 5, 120
MAX_QUESTIONS = 30
NAME_MAX = 24
TYPES = ("multiple_choice", "true_false")
LEVELS = ("easy", "medium", "hard")
JOINABLE = ("lobby", "question", "reveal", "board")
LIVE = ("lobby", "question", "reveal", "board")
BASE_POINTS = 1000
STREAK_STEP, STREAK_CAP = 50, 250


class QuizError(Exception):
    """A refusal with a message that is safe to show. `status` is the HTTP status the route uses."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Unavailable(QuizError):
    def __init__(self, message: str):
        super().__init__(message, 503)


# ------------------------------------------------------------------------------------------- pure rules
def speed_points(elapsed_ms: float, limit_s: float) -> int:
    """A correct answer scores between 500 (at the last moment) and 1000 (instantly)."""
    limit_ms = max(1.0, float(limit_s) * 1000)
    e = min(max(float(elapsed_ms), 0.0), limit_ms)
    return int(BASE_POINTS * (1 - (e / limit_ms) / 2) + 0.5)


def streak_bonus(previous_streak: int) -> int:
    """+50 for each correct answer in a row before this one, at most +250: the first correct answer has no bonus."""
    return min(STREAK_CAP, STREAK_STEP * max(0, int(previous_streak)))


def clean_name(raw) -> str:
    """A player name: spaces collapsed and trimmed, control and invisible characters removed."""
    s = re.sub(r"\s+", " ", str(raw or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co", "Cn"))
    return re.sub(r" +", " ", s).strip()


def unique_name(name: str, taken_lower: set[str]) -> str:
    """The name, or the name with the first free number after it (Sam, Sam 2, Sam 3)."""
    if name.lower() not in taken_lower:
        return name
    n = 2
    while True:
        suffix = f" {n}"
        cand = name[:NAME_MAX - len(suffix)].rstrip() + suffix
        if cand.lower() not in taken_lower:
            return cand
        n += 1


def rank_rows(rows: list[dict]) -> list[dict]:
    """Rows already sorted by score, best first. Equal scores share a rank (1, 2, 2, 4)."""
    out, rank, prev = [], 0, None
    for i, r in enumerate(rows):
        if prev is None or r["score"] != prev:
            rank, prev = i + 1, r["score"]
        out.append(dict(r, rank=rank))
    return out


def _pub(r: dict, keys: tuple) -> dict:
    """One row for a screen or a phone: the host's stand-in name if there is one, and the stamp beside it."""
    f = fun.parse(r.get("fun_json"))
    out = {k: r[k] for k in keys}
    if "name" in out:
        out["name"] = fun.shown(r["name"], f)
        st = fun.public(r["name"], f)
        if st:
            out["fun"] = st
    return out


def _tidy(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:n]


def _time(v, default: int) -> int:
    try:
        return max(MIN_TIME, min(MAX_TIME, int(v)))
    except (TypeError, ValueError):
        return default


def clean_question(raw: dict, default_time: int = 20, *, strict_four: bool = False) -> dict | None:
    """One question in the stored shape, or None if it can't be repaired.

    {id, type, text, options, correct, explanation, difficulty, time}: exactly one correct option, no duplicate
    options, lengths capped. `strict_four` (for AI output) wants four options on a multiple-choice question."""
    if not isinstance(raw, dict):
        return None
    text = _tidy(raw.get("text", raw.get("question")), 300)
    if not text:
        return None
    kind = raw.get("type") if raw.get("type") in TYPES else "multiple_choice"
    opts_in = [_tidy(o, 120) for o in (raw.get("options") or []) if isinstance(o, (str, int, float))]
    try:
        ci = int(raw.get("correct", raw.get("correct_index", -1)))
    except (TypeError, ValueError):
        return None
    if kind == "true_false" or {o.lower() for o in opts_in if o} == {"true", "false"}:
        kind, options = "true_false", ["True", "False"]
        if len(opts_in) == 2 and {o.lower() for o in opts_in} == {"true", "false"} and 0 <= ci < 2:
            correct = 0 if opts_in[ci].lower() == "true" else 1
        elif ci in (0, 1):
            correct = ci
        else:
            return None
    else:
        if not 0 <= ci < len(opts_in) or not opts_in[ci]:
            return None
        answer = opts_in[ci]
        options, seen = [], set()
        for o in opts_in:
            if o and o.lower() not in seen:
                seen.add(o.lower())
                options.append(o)
        if len(options) > 4:      # keep the correct answer and the first three others
            others = [o for o in options if o.lower() != answer.lower()][:3]
            options = [o for o in options if o.lower() == answer.lower() or o in others]
        if len(options) < (4 if strict_four else 2):
            return None
        correct = next(i for i, o in enumerate(options) if o.lower() == answer.lower())
    level = raw.get("difficulty") if raw.get("difficulty") in LEVELS else "medium"
    qid = raw.get("id") if isinstance(raw.get("id"), str) and re.fullmatch(r"[0-9a-f]{8,16}", raw.get("id")) else db.new_id()[:8]
    return {"id": qid, "type": kind, "text": text, "options": options, "correct": correct,
            "explanation": _tidy(raw.get("explanation"), 400), "difficulty": level,
            "time": _time(raw.get("time"), default_time)}


def validate_edit(raw: list, default_time: int = 20) -> list[dict]:
    """The teacher's edited question list: strict, with a message that says which question to fix."""
    if not isinstance(raw, list) or not raw:
        raise QuizError("Add at least one question.")
    if len(raw) > MAX_QUESTIONS:
        raise QuizError(f"A quiz can have up to {MAX_QUESTIONS} questions.")
    out = []
    for i, r in enumerate(raw, 1):
        r = dict(r) if isinstance(r, dict) else {}
        opts = [_tidy(o, 120) for o in r.get("options") or []]
        if not _tidy(r.get("text"), 300):
            raise QuizError(f"Question {i}: write the question.")
        if r.get("type") != "true_false":
            if len([o for o in opts if o]) < 2:
                raise QuizError(f"Question {i}: give at least two answer options.")
            if any(not o for o in opts):
                raise QuizError(f"Question {i}: fill in every answer option, or remove the empty one.")
            if len({o.lower() for o in opts}) < len(opts):
                raise QuizError(f"Question {i}: two answer options are the same.")
            if len(opts) > 4:
                raise QuizError(f"Question {i}: use at most four answer options.")
        try:
            ci = int(r.get("correct", -1))
        except (TypeError, ValueError):
            ci = -1
        if not 0 <= ci < (2 if r.get("type") == "true_false" else len(opts)):
            raise QuizError(f"Question {i}: mark the correct answer.")
        q = clean_question(r, default_time)
        if not q:
            raise QuizError(f"Question {i} isn't complete. Check the text and the answer options.")
        out.append(q)
    return out


# ------------------------------------------------------------------------------------------ AI writing
def _s(**props):
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


QUESTIONS_SCHEMA = _s(questions={"type": "array", "items": _s(
    type={"type": "string", "enum": list(TYPES)}, text={"type": "string"},
    options={"type": "array", "items": {"type": "string"}}, correct={"type": "integer"},
    explanation={"type": "string"}, difficulty={"type": "string", "enum": list(LEVELS)})})

QUIZ_SYSTEM = """You write questions for a LIVE CLASSROOM QUIZ played on phones, made from one business teaching case. \
Every question must be answerable from the case text, its exhibits or its stakeholder views alone: facts, figures, \
people, roles, options, constraints and timing. Never invent facts. Do not ask for an opinion, a recommendation or \
which option is best: the case is open-ended and the class debates that. Each question has exactly one clearly \
correct answer and plausible wrong ones taken from the same case. Keep questions short (a phone screen), options \
short, and give a one-sentence explanation of why the answer is right that quotes or points to the case. \
Plain English."""


def _prompt(pkg: dict, n: int, avoid: list[str]) -> str:
    mine = ("\n\nAlready written; do not repeat or rephrase any of these:\n- " + "\n- ".join(a[:140] for a in avoid[:40])) if avoid else ""
    return f"""CASE (student-facing material):
{json.dumps(arena.student_material(pkg), ensure_ascii=False)[:60000]}

Write {n} quiz questions about this case. About three quarters are multiple choice with EXACTLY 4 options, the rest \
are true/false (options exactly "True" and "False"). Spread them across the whole case and across easy, medium and \
hard. "correct" is the 0-based index of the one correct option. Put the correct option in a varied position.{mine}"""


def _leaks(pkg: dict, q: dict) -> bool:
    return arena.leaks_teaching_note(pkg, " ".join([q["text"], q["explanation"], *q["options"]]))


def generate_questions(case: dict, pkg: dict, count: int, time_limit: int, avoid=()) -> list[dict]:
    """`count` cleaned questions for a case, written by AI (or sample questions in demo mode)."""
    avoid = [str(a) for a in avoid]
    if settings.demo_mode():
        raw = demo.quiz_questions(case, pkg, count, time_limit, avoid)
        got = [q for q in (clean_question(r, time_limit) for r in raw) if q]
        if not got:
            raise QuizError("This case doesn't have enough material for sample questions.")
        return got
    got: list[dict] = []
    seen = {a.strip().lower() for a in avoid}
    for attempt in range(2):
        need = count - len(got)
        if need <= 0:
            break
        try:
            data = llm.call_json(QUIZ_SYSTEM, _prompt(pkg, need + (2 if attempt else 0), avoid + [q["text"] for q in got]),
                                 QUESTIONS_SCHEMA, job="arena", effort="medium", max_tokens=12000,
                                 check=lambda d: [] if d.get("questions") else ["questions is empty"])
        except llm.AIError:
            if got:      # a second try failed: keep what is usable
                break
            raise
        for r in data.get("questions") or []:
            q = clean_question(r, time_limit, strict_four=True)
            if q and q["text"].lower() not in seen and not _leaks(pkg, q):
                seen.add(q["text"].lower())
                got.append(q)
    if len(got) < min(3, count):
        raise QuizError("The AI did not write enough usable questions. Please try again.")
    return got[:count]


# ----------------------------------------------------------------------------------------- tokens, codes
def _mac(msg: str) -> str:
    return hmac.new(config.SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()


def player_token(player_id: str) -> str:
    return "q." + player_id + "." + _mac("quiz-player:" + player_id)[:32]


def screen_key(sid: str) -> str:
    return _mac("quiz-screen:" + sid)[:24]


token_hash = arena.token_hash


def new_code() -> str:
    """Six digits that start with 1 to 9: easy to read out and to type on a phone. Distinct from Arena's letter codes."""
    while True:
        code = str(secrets.randbelow(900000) + 100000)
        if not db.q1("SELECT 1 FROM quiz_sessions WHERE code=?", (code,)):
            return code


# ------------------------------------------------------------------------------------------ state helpers
def _qs(s: dict) -> list[dict]:
    return db.loads(s["questions_json"], []) or []


def _st(s: dict) -> dict:
    return db.loads(s.get("state_json"), {}) or {}


def _cfg(s: dict) -> dict:
    return db.loads(s.get("settings_json"), {}) or {}


def _lock(sid: str) -> str:
    return f"quiz:{sid}"


def _fresh(t, sid: str) -> dict | None:
    return t.q1("SELECT * FROM quiz_sessions WHERE id=?", (sid,))


def _bump(t, sid: str) -> None:
    t.execute("UPDATE quiz_sessions SET rev=rev+1, updated_at=? WHERE id=?", (db.now(), sid))


def _save_state(t, sid: str, st: dict) -> None:
    t.execute("UPDATE quiz_sessions SET state_json=? WHERE id=?", (db.dumps(st), sid))


def current_question(s: dict) -> dict | None:
    qs = _qs(s)
    return qs[s["q_idx"]] if 0 <= s["q_idx"] < len(qs) else None


def deadline(s: dict) -> float | None:
    q = current_question(s)
    if not q or s["status"] != "question" or s["question_started_at"] is None:
        return None
    return s["question_started_at"] + q["time"]


def purge_case(t, cid: str) -> None:
    """Delete every quiz of a case, inside the caller's transaction."""
    for r in t.q("SELECT id FROM quiz_sessions WHERE case_id=?", (cid,)):
        purge(t, r["id"])


def purge(t, sid: str) -> None:
    for tbl in ("quiz_answers", "quiz_players"):
        t.execute(f"DELETE FROM {tbl} WHERE session_id=?", (sid,))
    t.execute("DELETE FROM quiz_sessions WHERE id=?", (sid,))


# ------------------------------------------------------------------------------------------ the game
def _count_players(sid: str, t=None) -> int:
    return int((t or db).q1("SELECT COUNT(*) AS n FROM quiz_players WHERE session_id=?", (sid,))["n"])


def _count_answers(sid: str, q: int, t=None) -> int:
    return int((t or db).q1("SELECT COUNT(*) AS n FROM quiz_answers WHERE session_id=? AND q_index=?", (sid, q))["n"])


def _score_question(t, s: dict, st: dict) -> None:
    """Apply the current question's answers to the players: points, streaks. Done once per question."""
    q = s["q_idx"]
    done = st.setdefault("scored", [])
    if q in done:
        return
    answers = {a["player_id"]: a for a in t.q("SELECT * FROM quiz_answers WHERE session_id=? AND q_index=?", (s["id"], q))}
    for p in t.q("SELECT id, score, streak FROM quiz_players WHERE session_id=?", (s["id"],)):
        a = answers.get(p["id"])
        if a and a["correct"]:
            total = a["points"] + streak_bonus(p["streak"])
            t.execute("UPDATE quiz_answers SET points=? WHERE session_id=? AND player_id=? AND q_index=?",
                      (total, s["id"], p["id"], q))
            t.execute("UPDATE quiz_players SET score=score+?, streak=streak+1 WHERE id=?", (total, p["id"]))
        else:
            t.execute("UPDATE quiz_players SET streak=0 WHERE id=?", (p["id"],))
    done.append(q)
    st["last_scored"] = q


def _to_reveal(t, s: dict) -> None:
    st = _st(s)
    _score_question(t, s, st)
    _save_state(t, s["id"], st)
    t.execute("UPDATE quiz_sessions SET status='reveal' WHERE id=?", (s["id"],))
    _bump(t, s["id"])


def _open_question(t, s: dict, i: int) -> None:
    t.execute("UPDATE quiz_sessions SET status='question', q_idx=?, question_started_at=? WHERE id=?",
              (i, db.now(), s["id"]))
    _bump(t, s["id"])


def _finish(t, s: dict) -> None:
    t.execute("UPDATE quiz_sessions SET status='finished' WHERE id=?", (s["id"],))
    _save_state(t, s["id"], dict(_st(s), ended_at=db.now()))
    _bump(t, s["id"])


def _fun_left(s: dict) -> int | None:
    """How long the fun options stay open after the quiz ends (None while it is running)."""
    return fun.left_after_end(s["status"] == "finished", _st(s).get("ended_at") or s.get("updated_at"), db.now())


def _due(s: dict, t=None) -> bool:
    d = deadline(s)
    if d is None:
        return False
    if db.now() >= d + GRACE:
        return True
    r = (t or db).q1("""SELECT (SELECT COUNT(*) FROM quiz_players WHERE session_id=?) AS players,
                               (SELECT COUNT(*) FROM quiz_answers WHERE session_id=? AND q_index=?) AS answers""",
                     (s["id"], s["id"], s["q_idx"]))
    return int(r["players"]) > 0 and int(r["answers"]) >= int(r["players"])


def tick(sid: str) -> dict | None:
    """The session as it is now, after moving a finished question on to its reveal. Every read goes through here."""
    s = db.q1("SELECT * FROM quiz_sessions WHERE id=?", (sid,))
    if s and s["status"] == "question" and _due(s):
        with db.tx(lock=_lock(sid)) as t:
            cur = _fresh(t, sid)
            if cur and cur["status"] == "question" and cur["q_idx"] == s["q_idx"] and _due(cur, t):
                _to_reveal(t, cur)
        s = db.q1("SELECT * FROM quiz_sessions WHERE id=?", (sid,))
    return s


def act(sid: str, action: str, rev: int | None = None) -> None:
    """A host action. `rev` is the revision the host was looking at: a second press of the same button, or a press
    from another window, is refused instead of skipping a question."""
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        if not s:
            raise QuizError("Quiz not found.", 404)
        if rev is not None and s["rev"] != rev:
            raise QuizError("The quiz has already moved on. Look at the screen and try again.", 409)
        qs, status, i = _qs(s), s["status"], s["q_idx"]

        def need(ok, msg):
            if not ok:
                raise QuizError(msg)

        if action == "start":
            need(status == "lobby", "Open the lobby first.")
            need(_count_players(sid, t) >= 1, "Wait for at least one player to join.")
            need(qs, "Add a question first.")
            _open_question(t, s, 0)
        elif action == "reveal":
            need(status == "question", "There is no question to close.")
            _to_reveal(t, s)
        elif action == "skip":
            need(status == "question", "Only a question that is running can be skipped.")
            t.execute("DELETE FROM quiz_answers WHERE session_id=? AND q_index=?", (sid, i))   # nobody scores on it
            if i + 1 < len(qs):
                _open_question(t, s, i + 1)
            else:
                _finish(t, s)
        elif action == "leaderboard":
            need(status == "reveal", "Show the answer first.")
            t.execute("UPDATE quiz_sessions SET status='board' WHERE id=?", (sid,))
            _bump(t, sid)
        elif action == "next":
            need(status in ("reveal", "board"), "Show the answer first.")
            if i + 1 < len(qs):
                _open_question(t, s, i + 1)
            else:
                _finish(t, s)
        elif action == "end":
            need(status in LIVE, "This quiz is not running.")
            if status == "question":
                _to_reveal(t, s)     # answers already given still count
                s = _fresh(t, sid)
            _finish(t, s)
        else:
            raise QuizError("Unknown action.")


def open_lobby(sid: str) -> None:
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        if not s:
            raise QuizError("Quiz not found.", 404)
        if s["status"] != "setup":
            raise QuizError("This quiz is not in set-up.")
        if not _qs(s):
            raise QuizError("Add at least one question first.")
        t.execute("UPDATE quiz_sessions SET status='lobby', expires_at=? WHERE id=?",
                  (db.now() + config.QUIZ_SESSION_HOURS * 3600, sid))
        _bump(t, sid)


def save_questions(sid: str, raw: list, rev: int) -> list[dict]:
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        if not s:
            raise QuizError("Quiz not found.", 404)
        if s["status"] not in ("setup", "lobby"):
            raise QuizError("The questions can't be changed once the quiz has started.")
        if s["rev"] != rev:
            raise QuizError("This quiz was changed in another window. Reload to see the latest version.", 409)
        qs = validate_edit(raw, _cfg(s).get("time_limit", 20))
        st = _st(s)
        st.pop("error", None)
        t.execute("UPDATE quiz_sessions SET questions_json=?, state_json=?, rev=rev+1, updated_at=? WHERE id=?",
                  (db.dumps(qs), db.dumps(st), db.now(), sid))
        return qs


def join(code: str, raw_name: str) -> tuple[dict, str, dict]:
    """Add a player to a quiz that is open. Returns (player, token, session)."""
    name = clean_name(raw_name)
    if not name:
        raise QuizError("Type a nickname to join.")
    if len(name) > NAME_MAX:
        raise QuizError(f"Use {NAME_MAX} characters or fewer for your nickname.")
    first = db.q1("SELECT id FROM quiz_sessions WHERE code=?", (str(code or "").strip(),))
    if not first:
        raise QuizError("No live quiz with that code. Check the code on the classroom screen.", 404)
    sid = first["id"]
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        if not s or s["status"] not in JOINABLE:
            raise QuizError("No live quiz with that code. Check the code on the classroom screen.", 404)
        if s["expires_at"] < db.now():
            raise QuizError("This quiz has expired.", 410)
        n = _count_players(sid, t)
        if n >= config.QUIZ_MAX_PLAYERS:
            raise QuizError(f"This quiz is full: it allows {config.QUIZ_MAX_PLAYERS} players. Ask your teacher.")
        taken = {r["name"].lower() for r in t.q("SELECT name FROM quiz_players WHERE session_id=?", (sid,))}
        name = unique_name(name, taken)
        pid = db.new_id()
        token = player_token(pid)
        t.execute("INSERT INTO quiz_players (id, session_id, name, token_hash, joined_at) VALUES (?,?,?,?,?)",
                  (pid, sid, name, token_hash(token), db.now()))
    return {"id": pid, "name": name}, token, s


def player_from_token(token: str | None) -> tuple[dict, dict]:
    """(player, session) for a player token, or QuizError 401 / 410."""
    msg = "Join the quiz again with its code."
    if not token or not token.startswith("q.") or token.count(".") != 2:
        raise QuizError(msg, 401)
    pid = token.split(".")[1]
    if not hmac.compare_digest(player_token(pid), token):
        raise QuizError(msg, 401)
    p = db.q1("SELECT * FROM quiz_players WHERE id=?", (pid,))
    if not p or not hmac.compare_digest(p["token_hash"], token_hash(token)):
        raise QuizError(msg, 401)
    s = db.q1("SELECT * FROM quiz_sessions WHERE id=?", (p["session_id"],))
    if not s:
        raise QuizError(msg, 401)
    if s["expires_at"] < db.now():
        raise QuizError("This quiz has expired.", 410)
    return p, s


def answer(player: dict, session_id: str, q_index: int, choice: int) -> None:
    """Record a player's one answer to the question that is open. Says nothing about right or wrong.

    A whole class answers within a second or two, so this must not queue: it takes the quiz lock *shared* (answers
    run side by side; only the reveal, which scores the answers, takes it exclusively), makes one write, and times the
    answer from when it arrived, not from when it got its turn."""
    received = db.now()
    sid = session_id
    with db.tx(lock=_lock(sid), shared=True) as t:
        s = _fresh(t, sid)
        if not s or s["status"] != "question" or s["question_started_at"] is None:
            raise QuizError("This question is closed.", 409)
        if q_index != s["q_idx"]:
            raise QuizError("That question is over.", 409)
        q = current_question(s)
        elapsed = received - s["question_started_at"]
        if elapsed > q["time"] + GRACE:
            raise QuizError("Time is up.", 409)
        if not 0 <= choice < len(q["options"]):
            raise QuizError("Choose one of the answers.")
        ms = int(max(0.0, elapsed) * 1000)
        ok = choice == q["correct"]
        # The primary key (quiz, player, question) keeps it to one answer each, however many taps or retries arrive.
        res = t.execute("""INSERT OR IGNORE INTO quiz_answers (session_id, player_id, q_index, choice, elapsed_ms, correct, points)
                           VALUES (?,?,?,?,?,?,?)""",
                        (sid, player["id"], q_index, choice, ms, 1 if ok else 0, speed_points(ms, q["time"]) if ok else 0))
        if not res.rowcount:
            raise QuizError("You have already answered this question.", 409)
    tick(sid)      # the last answer closes the question at once


def remove_player(sid: str, pid: str) -> None:
    with db.tx(lock=_lock(sid)) as t:
        if not t.q1("SELECT 1 AS x FROM quiz_players WHERE id=? AND session_id=?", (pid, sid)):
            raise QuizError("Player not found.", 404)
        t.execute("DELETE FROM quiz_answers WHERE session_id=? AND player_id=?", (sid, pid))
        t.execute("DELETE FROM quiz_players WHERE id=?", (pid,))
        _bump(t, sid)


def set_gallery(sid: str, on: bool) -> dict:
    """Show or hide the gallery wall of marked players on the projector."""
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        if not s:
            raise QuizError("Quiz not found.", 404)
        if on and _fun_left(s) == 0:
            raise QuizError("Fun mode closes 10 minutes after the quiz ends.", 409)
        st = _st(s)
        st["gallery"] = bool(on)
        _save_state(t, sid, st)
        _bump(t, sid)
    return {"ok": True, "on": bool(on)}


def _gallery_rows(sid: str) -> list[tuple[str, dict]]:
    return [(r["name"], fun.parse(r["fun_json"])) for r in
            db.q("SELECT name, fun_json FROM quiz_players WHERE session_id=? AND fun_json IS NOT NULL", (sid,))]


def set_fun(sid: str, pid: str, *, stamp, rename: bool, card: bool, clear: bool) -> dict:
    """The host's playful mark on one player. Only what is shown changes: never the real name, score or answers."""
    with db.tx(lock=_lock(sid)) as t:
        p = t.q1("SELECT id, name, fun_json FROM quiz_players WHERE id=? AND session_id=?", (pid, sid))
        if not p:
            raise QuizError("Player not found.", 404)
        if not clear and _fun_left(_fresh(t, sid)) == 0:
            raise QuizError("Fun mode closes 10 minutes after the quiz ends.", 409)
        taken = {r["name"] for r in t.q("SELECT name FROM quiz_players WHERE session_id=?", (sid,))}
        new = fun.change(fun.parse(p["fun_json"]), pid, db.now(), stamp=stamp, rename=rename, card_now=card, clear=clear, taken=taken)
        t.execute("UPDATE quiz_players SET fun_json=? WHERE id=?", (db.dumps(new) if new else None, pid))
        _bump(t, sid)
    return {"ok": True, "fun": fun.public(p["name"], new), "shown": fun.shown(p["name"], new)}


# -------------------------------------------------------------------------------------------- read models
def standings(sid: str, last: int | None = None) -> list[dict]:
    """Every player, best first, with a rank (ties share it), the points the last scored question gave, and how
    many places they moved since before it."""
    rows = db.q("""SELECT p.id, p.name, p.fun_json, p.score, p.streak, p.joined_at, COALESCE(a.points, 0) AS gain
                   FROM quiz_players p LEFT JOIN quiz_answers a
                     ON a.session_id=p.session_id AND a.player_id=p.id AND a.q_index=?
                   WHERE p.session_id=? ORDER BY p.score DESC, p.joined_at, p.id""", (-1 if last is None else last, sid))
    now = rank_rows(rows)
    if last is not None:
        before = {r["id"]: r["rank"] for r in rank_rows(sorted(
            ({"id": r["id"], "score": r["score"] - r["gain"], "joined_at": r["joined_at"]} for r in rows),
            key=lambda r: (-r["score"], r["joined_at"], r["id"])))}
        for r in now:
            r["moved"] = before[r["id"]] - r["rank"]
    else:
        for r in now:
            r["moved"] = 0
    return now


def _last(s: dict) -> int | None:
    return _st(s).get("last_scored") if s["status"] in ("reveal", "board") else None


def _timer(s: dict) -> dict | None:
    d = deadline(s)
    if d is None:
        return None
    return {"started_at": s["question_started_at"], "deadline_at": d, "limit": current_question(s)["time"],
            "server_now": db.now(), "grace": GRACE}


def _public_question(s: dict, q: dict, with_answer: bool) -> dict:
    out = {"index": s["q_idx"], "total": len(_qs(s)), "text": q["text"], "type": q["type"], "options": q["options"],
           "time": q["time"]}
    if with_answer:
        out.update({"correct": q["correct"], "explanation": q["explanation"]})
    return out


def _distribution(sid: str, q: dict, idx: int) -> list[int]:
    counts = [0] * len(q["options"])
    for r in db.q("SELECT choice, COUNT(*) AS n FROM quiz_answers WHERE session_id=? AND q_index=? GROUP BY choice", (sid, idx)):
        if 0 <= r["choice"] < len(counts):
            counts[r["choice"]] = r["n"]
    return counts


def session_out(s: dict) -> dict:
    case = db.q1("SELECT title FROM cases WHERE id=?", (s["case_id"],)) or {}
    st = _st(s)
    return {"id": s["id"], "case_id": s["case_id"], "case_title": case.get("title", ""), "code": s["code"],
            "title": s["title"], "status": s["status"], "questions": len(_qs(s)), "q_idx": s["q_idx"], "rev": s["rev"],
            "players": _count_players(s["id"]), "expires_at": s["expires_at"], "created_at": s["created_at"],
            "settings": _cfg(s), "error": st.get("error"), "notice": st.get("notice")}


def host_view(s: dict, url: str) -> dict:
    out = session_out(s)
    sid, st = s["id"], _st(s)
    out.update({"join_url": url, "screen_key": screen_key(sid), "timer": _timer(s), "server_now": db.now(),
                "max_players": config.QUIZ_MAX_PLAYERS, "demo": settings.demo_mode(), "question_list": _qs(s)})
    if s["status"] in ("generating", "setup"):
        return out
    q = current_question(s)
    answered = {r["player_id"] for r in db.q("SELECT player_id FROM quiz_answers WHERE session_id=? AND q_index=?",
                                              (sid, s["q_idx"]))} if q else set()
    board = standings(sid, _last(s))
    out["players_list"] = [{"id": r["id"], "name": r["name"], "score": r["score"], "streak": r["streak"], "rank": r["rank"],
                           "moved": r["moved"], "gain": r["gain"], "answered": r["id"] in answered,
                           "fun": fun.public(r["name"], fun.parse(r["fun_json"])), "shown": fun.shown(r["name"], fun.parse(r["fun_json"])),
                           "suggest": fun.suggest(r["name"])} for r in board]
    out["answered"] = len(answered)
    out["fun_gallery"] = {"on": bool(st.get("gallery")), "count": len(fun.gallery(_gallery_rows(sid))), "left": _fun_left(s)}
    if q:
        out["question"] = _public_question(s, q, True)
        if s["status"] in ("reveal", "board", "finished"):
            out["distribution"] = _distribution(sid, q, s["q_idx"])
    out["leaderboard"] = [dict(_pub(r, ("name", "score", "rank", "moved", "gain")), id=r["id"]) for r in board]
    out["scored"] = st.get("scored", [])
    return out


def screen_view(s: dict, url: str) -> dict:
    """What the classroom projector may show: never the correct option or an explanation before the reveal."""
    sid, status = s["id"], s["status"]
    q = current_question(s)
    out = {"id": sid, "title": s["title"], "status": status, "rev": s["rev"], "code": s["code"], "join_url": url,
           "total": len(_qs(s)), "q_idx": s["q_idx"], "timer": _timer(s), "server_now": db.now(),
           "players": _count_players(sid), "max_players": config.QUIZ_MAX_PLAYERS}
    if status == "lobby":
        rows = db.q("SELECT name, fun_json FROM quiz_players WHERE session_id=? ORDER BY joined_at DESC LIMIT 60", (sid,))
        out["names"] = [fun.shown(r["name"], fun.parse(r["fun_json"])) for r in rows]
        out["marks"] = {fun.shown(r["name"], f): m for r in rows if (f := fun.parse(r["fun_json"])) and (m := fun.public(r["name"], f))}
    if q and status in ("question", "reveal", "board"):
        out["question"] = _public_question(s, q, status in ("reveal", "board"))
        out["answered"] = _count_answers(sid, s["q_idx"])
        if status in ("reveal", "board"):
            out["distribution"] = _distribution(sid, q, s["q_idx"])
    if status in ("board", "finished"):
        board = standings(sid, _last(s))
        out["leaderboard"] = [_pub(r, ("name", "score", "rank", "moved", "gain")) for r in board[:10]]
        if status == "finished":
            out["podium"] = [_pub(r, ("name", "score", "rank")) for r in board if r["rank"] <= 3][:6]
    rows = _gallery_rows(sid)
    c = fun.newest_card(rows, db.now())
    if c:
        out["card"] = c
    left = _fun_left(s)
    if _st(s).get("gallery") and left != 0:
        out["gallery"] = fun.gallery(rows)
        out["gallery_left"] = left
    return out


def player_view(s: dict, p: dict) -> dict:
    """One player's view. The correct option appears only once the question is revealed."""
    sid, status = s["id"], s["status"]
    q = current_question(s)
    ranked = status not in ("lobby", "question")      # nobody sees a rank while a question runs, so skip the ranking query then
    board = standings(sid, _last(s)) if ranked else []
    me = next((r for r in board if r["id"] == p["id"]), None) or {"rank": None, "score": p["score"], "streak": p["streak"],
                                                                 "moved": 0, "gain": 0}
    out = {"session": {"id": sid, "title": s["title"], "status": status, "rev": s["rev"], "code": s["code"],
                       "total": len(_qs(s)), "q_idx": s["q_idx"]},
           "player": {"id": p["id"], "name": fun.shown(p["name"], fun.parse(p.get("fun_json"))),
                      "fun": fun.public(p["name"], fun.parse(p.get("fun_json"))), "score": me["score"], "streak": me.get("streak", p["streak"]),
                      "rank": me["rank"]},
           "players": len(board) if ranked else _count_players(sid), "timer": _timer(s), "server_now": db.now()}
    mine = db.q1("SELECT * FROM quiz_answers WHERE session_id=? AND player_id=? AND q_index=?", (sid, p["id"], s["q_idx"])) if q else None
    if q and status == "question":
        out["question"] = _public_question(s, q, False)
        out["my_choice"] = mine["choice"] if mine else None
    elif q and status in ("reveal", "board"):
        out["question"] = _public_question(s, q, True)
        out["result"] = {"answered": bool(mine), "choice": mine["choice"] if mine else None,
                         "correct": bool(mine and mine["correct"]), "points": mine["points"] if mine else 0,
                         "streak": me.get("streak", 0), "moved": me["moved"]}
        out["distribution"] = _distribution(sid, q, s["q_idx"])
        if status == "board":
            out["leaderboard"] = [_pub(r, ("name", "score", "rank")) for r in board[:5]]
    elif status == "finished":
        right = db.q1("SELECT COUNT(*) AS n FROM quiz_answers WHERE session_id=? AND player_id=? AND correct=1", (sid, p["id"]))["n"]
        out["final"] = {"correct": right, "of": len(_qs(s)), "podium": [_pub(r, ("name", "score", "rank"))
                                                                        for r in board if r["rank"] <= 3][:6]}
    return out


def lookup(code: str) -> dict:
    s = db.q1("SELECT * FROM quiz_sessions WHERE code=?", (str(code or "").strip(),))
    if not s or s["status"] not in JOINABLE:
        raise QuizError("No live quiz with that code. Check the code on the classroom screen.", 404)
    if s["expires_at"] < db.now():
        raise QuizError("This quiz has expired.", 410)
    return {"title": s["title"], "status": s["status"], "players": _count_players(s["id"]),
            "max_players": config.QUIZ_MAX_PLAYERS, "full": _count_players(s["id"]) >= config.QUIZ_MAX_PLAYERS,
            "privacy": "Only the nickname you type is stored, with this quiz. Your teacher can delete the quiz and everything in it."}


def export_csv(s: dict) -> str:
    qs = _qs(s)
    sid = s["id"]
    buf = io.StringIO()
    w = csv.writer(buf)
    hdr = ["rank", "player", "score", "correct answers", "answered"]
    for i in range(len(qs)):
        hdr += [f"Q{i + 1} result", f"Q{i + 1} points"]
    w.writerow(hdr)
    answers: dict[str, dict[int, dict]] = {}
    for a in db.q("SELECT * FROM quiz_answers WHERE session_id=?", (sid,)):
        answers.setdefault(a["player_id"], {})[a["q_index"]] = a
    scored = set(_st(s).get("scored", []))
    for r in standings(sid):
        mine = answers.get(r["id"], {})
        row = [r["rank"], live.csv_cell(r["name"]), r["score"], sum(1 for a in mine.values() if a["correct"]), len(mine)]
        for i in range(len(qs)):
            a = mine.get(i)
            row += [("correct" if a["correct"] else "wrong") if a else ("no answer" if i in scored else ""),
                    a["points"] if a and i in scored else ""]
        w.writerow(row)
    w.writerow([])
    w.writerow(["question", "correct answer", "answers", "correct", "% correct"])
    for i, q in enumerate(qs):
        n = _count_answers(sid, i)
        c = db.q1("SELECT COUNT(*) AS n FROM quiz_answers WHERE session_id=? AND q_index=? AND correct=1", (sid, i))["n"]
        w.writerow([live.csv_cell(f"{i + 1}. {q['text']}"), live.csv_cell(q["options"][q["correct"]]), n, c,
                    f"{round(100 * c / n)}%" if n else ""])
    return buf.getvalue()


# ------------------------------------------------------------------------------------- creating and writing
def create(case: dict, user_id: str, count: int, time_limit: int, title: str = "") -> str:
    sid, t0 = db.new_id(), db.now()
    st = {"settings": {"count": count, "time_limit": time_limit}}
    for _ in range(5):
        try:
            with db.tx() as t:
                t.execute("""INSERT INTO quiz_sessions (id, case_id, user_id, code, title, status, questions_json,
                             settings_json, state_json, rev, expires_at, created_at, updated_at)
                             VALUES (?,?,?,?,?,'generating','[]',?,'{}',1,?,?,?)""",
                          (sid, case["id"], user_id, new_code(), (title or f"Live quiz: {case['title']}")[:200],
                           db.dumps(st["settings"]), t0 + config.QUIZ_SESSION_HOURS * 3600, t0, t0))
            return sid
        except db.IntegrityError:     # two quizzes drew the same code at once
            continue
    raise Unavailable("Couldn't create the quiz. Please try again.")


RETRIES = 3     # times writing waits for an AI service that is at its limit, before the teacher is told


def generate_job(sid: str, tries: int = 0, only: int | None = None) -> None:
    """Write the questions for a quiz in 'generating'. With `only`, rewrite just that one question."""
    s = db.q1("SELECT * FROM quiz_sessions WHERE id=?", (sid,))
    case = s and db.q1("SELECT * FROM cases WHERE id=?", (s["case_id"],))
    if not (s and case) or s["status"] != "generating":
        return

    def done(questions: list[dict] | None, error: str = "", notice: str = "") -> None:
        with db.tx(lock=_lock(sid)) as t:
            cur = _fresh(t, sid)
            if not cur:
                return
            st = _st(cur)
            st.pop("error", None)
            st.pop("notice", None)
            if error:
                st["error"] = error
            if notice:
                st["notice"] = notice
            if questions is not None:
                t.execute("UPDATE quiz_sessions SET questions_json=? WHERE id=?", (db.dumps(questions), sid))
            if not notice:
                t.execute("UPDATE quiz_sessions SET status='setup' WHERE id=?", (sid,))
            _save_state(t, sid, st)
            _bump(t, sid)

    try:
        if live.instructor_disabled(s["user_id"]):
            raise QuizError("This was stopped because the account was disabled.")
        cfg = _cfg(s)
        pkg = db.loads(case["package_json"], {})
        with llm.attribution(user_id=s["user_id"], case_id=s["case_id"]):
            qs = generate_questions(case, pkg, cfg.get("count", 10), cfg.get("time_limit", 20))
        done(qs)
    except llm.AIError as e:
        if e.kind in ("rate_limit", "unavailable") and tries < RETRIES:
            delay = min(120, max(e.retry_after or 0, 20 * (tries + 1)))
            done(None, notice=f"The AI service is busy. Trying again in about {int(delay)} seconds.")
            timer = threading.Timer(delay, workers.submit_task, (generate_job, sid, tries + 1))
            timer.daemon = True
            timer.start()
            return
        done([], error=str(e))
    except QuizError as e:
        done([], error=str(e))
    except Exception as e:
        log.warning("Quiz writing for %s failed: %s", sid, e.__class__.__name__)
        done([], error="Couldn't write the questions. Please try again.")


def regenerate_one(case: dict, s: dict, index: int) -> dict:
    """A replacement for one question of a quiz in set-up (written now, for the teacher who is waiting)."""
    qs = _qs(s)
    if not 0 <= index < len(qs):
        raise QuizError("Question not found.", 404)
    pkg = db.loads(case["package_json"], {})
    cfg = _cfg(s)
    with llm.attribution(user_id=s["user_id"], case_id=s["case_id"]):
        new = generate_questions(case, pkg, 1, qs[index]["time"], avoid=[q["text"] for q in qs])
    q = dict(new[0], id=qs[index]["id"], time=qs[index]["time"])
    with db.tx(lock=_lock(s["id"])) as t:
        cur = _fresh(t, s["id"])
        if not cur or cur["status"] not in ("setup", "lobby"):
            raise QuizError("The questions can't be changed once the quiz has started.")
        qs = _qs(cur)
        if index >= len(qs) or qs[index]["id"] != q["id"]:
            raise QuizError("The questions changed in another window. Reload and try again.", 409)
        qs[index] = q
        t.execute("UPDATE quiz_sessions SET questions_json=?, rev=rev+1, updated_at=? WHERE id=?", (db.dumps(qs), db.now(), s["id"]))
    return q


def regenerate_all(sid: str) -> None:
    with db.tx(lock=_lock(sid)) as t:
        s = _fresh(t, sid)
        if not s or s["status"] != "setup":
            raise QuizError("The quiz has already started.")
        st = _st(s)
        st.pop("error", None)
        t.execute("UPDATE quiz_sessions SET status='generating', questions_json='[]' WHERE id=?", (sid,))
        _save_state(t, sid, st)
        _bump(t, sid)
    workers.submit_task(generate_job, sid)


def resume_interrupted() -> None:
    """Restart quizzes whose questions were being written when the server stopped."""
    for g in db.q("SELECT id FROM quiz_sessions WHERE status='generating'"):
        workers.submit_task(generate_job, g["id"])
