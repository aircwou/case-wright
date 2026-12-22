"""Case Arena session module: everything about a game that is not HTTP.

Session state and its three read models (host, projector screen, team), the scoring and blueprint jobs, game
drafting for new cases and cleanup. The HTTP and WebSocket adapters live in routes/arena.py and call this module;
backend/jobs.py calls it too, so the job runner no longer depends on the web layer. Pure rules and data live in
arena.py. This module raises Unavailable when it cannot create a game; app.py turns that into a 503.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import threading
import time

from . import arena, fun, workers, session as live
from .. import config
from ..core import db, settings
from ..cases import evidence
from ..ai_services import llm
from .arena import ArenaError, MODES


class Unavailable(Exception):
    """The game could not be created right now; the caller may retry."""


log = logging.getLogger("casewright.arena")


GRACE = 2.0  # seconds of network grace after a deadline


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


def _event(t, sid: str, typ: str, payload: dict | None = None) -> int | None:
    return t.insert("INSERT INTO arena_events (session_id, ts, type, payload_json) VALUES (?,?,?,?)",
                    (sid, db.now(), typ, db.dumps(payload or {})))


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
        if live.instructor_disabled(s["user_id"]):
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
            workers.submit_eval_later(evaluate_job, score_id, min(120, max(e.retry_after or 0, 20 * n)))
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
        if live.instructor_disabled(s["user_id"]):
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


def _session_out(s: dict, request: object | None = None) -> dict:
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
    raise Unavailable("Couldn't create the game. Please try again.")


AUTO_SETTINGS = {"play_mode": "individual", "max_players": 100}


def auto_draft(case_id: str) -> str | None:
    """Every newly written case gets a Case Arena game plan, drafted in the background: individual play for a
    class of up to 100. The instructor still reviews and approves it before students can join."""
    if not config.ARENA_AUTO_DRAFT:
        return None
    case = db.q1("SELECT id, user_id, title, status FROM cases WHERE id=?", (case_id,))
    if not case or case["status"] != "ready" or not case["user_id"] or live.instructor_disabled(case["user_id"]):
        return None
    if db.q1("SELECT 1 AS x FROM arena_sessions WHERE case_id=?", (case_id,)):
        return None
    sid, t0 = db.new_id(), db.now()
    _insert_session(sid, case_id, case["user_id"], f"Case Arena: {case['title']}", t0,
                    {"auto": True, "settings": dict(AUTO_SETTINGS, max_players=min(
                        config.ARENA_MAX_PLAYERS, AUTO_SETTINGS["max_players"]))}, auto=True)
    workers.submit_task(blueprint_job, sid, None)
    return sid


LIVE_SETTINGS = ("calm", "leaderboard_to_teams", "share_submissions", "show_excerpts", "anonymous_review",
                 "revisions", "audience_vote", "powerups")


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


def _host_view(s: dict, request: object | None) -> dict:
    bp = _bp(s)
    st = _st(s)
    sid = s["id"]
    teams = _teams(sid)
    out = _session_out(s, request)
    out.update({"blueprint": bp, "state": {k: v for k, v in st.items() if k not in ("generated_content", "custom")},
                "timer": _timer(s), "leaderboard_hidden": bool(s["leaderboard_hidden"]),
                "join_url": live.join_url(request, f'play/{s["code"]}'), "screen_key": arena.screen_key(sid),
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
                      "fun": fun.public(t["name"], fun.parse(t.get("fun_json"))),
                      "shown": fun.shown(t["name"], fun.parse(t.get("fun_json"))), "suggest": fun.suggest(t["name"]),
                      "pin": arena.team_pin(t["id"]), "disqualified": bool(t["disqualified"]),
                      "members": members, "mission": db.loads(t["mission_json"], None), "powerups": pu,
                      "status": _team_status(s, t, ridx), "submissions": subs,
                      "effective": {"id": e["id"], "source": e["source"], "status": e["status"],
                                    "quality": e["quality"], "approved": bool(e["approved"])} if e else None})
    out["teams_detail"] = tlist
    out["fun_gallery"] = {"on": bool(_st(s).get("gallery")), "left": _fun_left(s),
                          "count": len(fun.gallery([(t["name"], fun.parse(t.get("fun_json"))) for t in teams]))}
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


def _fun_left(s: dict) -> int | None:
    """How long the fun options stay open after the game ends (None while it is running)."""
    return fun.left_after_end(s["status"] == "ended", _st(s).get("ended_at") or s.get("updated_at"), db.now())


def _skin_screen(out: dict, teams: list[dict]) -> None:
    """Apply the host's playful marks to the projector: stand-in names everywhere a team name is shown, a stamp beside
    it, and the newest meme card."""
    marks = {t["id"]: fun.parse(t.get("fun_json")) for t in teams}
    marks = {k: v for k, v in marks.items() if v}
    if not marks:
        return
    by_name = {t["name"]: t["id"] for t in teams if t["id"] in marks}
    now = db.now()
    for row in out["teams"]:
        f = marks.get(row["id"])
        if f:
            row["fun"] = fun.public(row["name"], f)
            row["name"] = fun.shown(row["name"], f)
    for row in ((out.get("leaderboard") or {}).get("rows") or []):
        f = marks.get(row["team_id"])
        if f:
            row["fun"] = fun.public(row["name"], f)
            row["name"] = fun.shown(row["name"], f)
    swap = {n: fun.shown(n, marks[i]) for n, i in by_name.items()}
    for item in out.get("feed") or []:
        item["team"] = swap.get(item["team"], item["team"])
    for item in out.get("simulation") or []:
        item["team"] = swap.get(item["team"], item["team"])
    for item in out.get("awards") or []:
        item["team"] = swap.get(item["team"], item["team"])
    if out.get("spotlight"):
        out["spotlight"]["team"] = swap.get(out["spotlight"]["team"], out["spotlight"]["team"])
    c = fun.newest_card([(t["name"], marks[t["id"]]) for t in teams if t["id"] in marks], now)
    if c:
        out["card"] = c


def _screen_view(s: dict, request: object | None) -> dict:
    bp = _bp(s)
    st = _st(s)
    ridx = s["round_idx"]
    case = db.q1("SELECT title FROM cases WHERE id=?", (s["case_id"],)) or {}
    teams = _teams(s["id"])
    out = {"id": s["id"], "title": s["title"], "case_title": case.get("title", ""), "code": s["code"],
           "status": s["status"], "rev": s["rev"], "round_idx": ridx, "rounds": len(bp.get("rounds") or []),
           "round": _round_public(s, bp, ridx), "timer": _timer(s), "phase": st.get("phase", "main"),
           "calm": bool(bp.get("settings", {}).get("calm")), "join_url": live.join_url(request, f'play/{s["code"]}'),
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
    _skin_screen(out, teams)
    left = _fun_left(s)
    if st.get("gallery") and left != 0:
        out["gallery"] = fun.gallery([(t["name"], fun.parse(t.get("fun_json"))) for t in teams])
        out["gallery_left"] = left
    return out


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
           "team": {"id": team["id"], "name": fun.shown(team["name"], fun.parse(team.get("fun_json"))),
                    "fun": fun.public(team["name"], fun.parse(team.get("fun_json"))),
                    "emblem": team["emblem"], "color": team["color"], "motto": team["motto"], "pin": arena.team_pin(team["id"]),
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


def _receipt(sub: dict, duplicate: bool = False, missing: list | None = None) -> dict:
    return {"submission_id": sub["id"], "revision": sub["revision"], "server_ts": sub["server_ts"],
            "complete": bool(sub["complete"]), "duplicate": duplicate, "missing": missing or [], "kind": sub["kind"]}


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
