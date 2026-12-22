"""What the instructor does with a Case Arena game. routes/arena.py is the HTTP side."""
from __future__ import annotations

import csv
import io
import re
import time
from .arena import ArenaError
from fastapi import HTTPException
from .arena_session import (
    LIVE_SETTINGS,
    _bp,
    _bump,
    _fun_left,
    _event,
    _fresh,
    _host_view,
    _insert_session,
    _lock,
    _new_score,
    _round,
    _save_state,
    _session_out,
    _st,
    _teams,
    blueprint_job,
    debrief_job,
    evaluate_job,
)
from fastapi.responses import Response
from ..routes.access import own_case as _own_case
from . import arena, fun, workers, session as live
from .. import config
from ..core import db
from ..web import security
from .arena_play import _bad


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


def rankings(sid, user):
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


def create_session(cid, body, user):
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
    workers.submit_task(blueprint_job, sid, body.preset)
    return _session_out(_session(sid))


def save_blueprint(sid, body, user):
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


def apply_preset(sid, body, user):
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


def regenerate_blueprint(sid, body, user):
    s = _own_session(sid, user)
    if s["status"] not in ("setup", "failed", "lobby"):
        raise HTTPException(400, "The game has already started.")
    with security.quota("arena", user["id"]):
        db.ex("UPDATE arena_sessions SET status='generating', rev=rev+1 WHERE id=?", (sid,))
    workers.submit_task(blueprint_job, sid, body.preset)
    return _session_out(_session(sid))


def open_lobby(sid, request, user):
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


def host_action(sid, body, request, user):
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
                      (nxt, now, now + r["minutes"] * 60 * float(bp["settings"].get("time_factor") or 1), 1 if r["mode"] == "plot_twist" else s["twist_released"], sid))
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
            st["ended_at"] = db.now()
            st["audience"] = dict(st.get("audience") or {}, open=False) if st.get("audience") else None
            t.execute("""UPDATE arena_sessions SET status='ended', round_state=CASE WHEN round_state IN ('open','paused')
                         THEN 'locked' ELSE round_state END, leaderboard_hidden=0 WHERE id=?""", (sid,))
            _event(t, sid, "end", {"rounds_played": len(played)})
        else:
            raise HTTPException(400, "Unknown action.")
        _save_state(t, sid, st)
        _bump(t, sid)
    if a == "end":
        workers.submit_task(debrief_job, sid)
    return _host_view(_session(sid), request)


def approve_score(sid, score_id, body, user):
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


def override_score(sid, body, user):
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


def set_gallery(sid, on, user):
    """Show or hide the gallery wall of marked teams on the projector."""
    _own_session(sid, user)
    with db.tx() as t:
        s = t.q1("SELECT * FROM arena_sessions WHERE id=?", (sid,))
        if on and _fun_left(s) == 0:
            raise HTTPException(409, "Fun mode closes 10 minutes after the game ends.")
        st = db.loads(s.get("state_json"), {}) or {}
        st["gallery"] = bool(on)
        t.execute("UPDATE arena_sessions SET state_json=? WHERE id=?", (db.dumps(st), sid))
        _bump(t, sid)
    return {"ok": True, "on": bool(on)}


def set_fun(sid, team_id, body, user):
    """A playful mark on a team: a stamp, a funny stand-in name on the big screen, a one-off meme card. Scores are untouched."""
    _own_session(sid, user)
    with db.tx() as t:
        team = t.q1("SELECT id, name, fun_json FROM arena_teams WHERE id=? AND session_id=?", (team_id, sid))
        if not team:
            raise HTTPException(404, "Team not found.")
        if not body.clear and _fun_left(t.q1("SELECT * FROM arena_sessions WHERE id=?", (sid,))) == 0:
            raise HTTPException(409, "Fun mode closes 10 minutes after the game ends.")
        taken = {r["name"] for r in t.q("SELECT name FROM arena_teams WHERE session_id=?", (sid,))}
        new = fun.change(fun.parse(team["fun_json"]), team_id, db.now(), stamp=body.stamp, rename=body.rename,
                         card_now=body.card, clear=body.clear, taken=taken)
        t.execute("UPDATE arena_teams SET fun_json=? WHERE id=?", (db.dumps(new) if new else None, team_id))
        _bump(t, sid)
    return {"ok": True, "fun": fun.public(team["name"], new), "shown": fun.shown(team["name"], new)}


def award_bonus(sid, body, user):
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


def reevaluate(sid, body, user):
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
    workers.submit_eval(evaluate_job, scid)
    return {"score_id": scid}


def decide_rebuttal(sid, eid, body, user):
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


def export_csv(sid, kind, user):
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
                        live.csv_cell(teams.get(r["team_id"], {}).get("name", "")),
                        bp["rounds"][r["round_idx"]]["title"] if 0 <= r["round_idx"] < len(bp["rounds"]) else "",
                        r["source"], r["status"], r["rubric_version"] or "", r["quality"], r["bonus"],
                        r["confidence"] or "", r["approved"], live.csv_cell(r["comment"]),
                        "; ".join(f"{c['key']}={c['score']}/{c['points']}" for c in db.loads(r["criteria_json"], []) or [])])
        w.writerow([])
        w.writerow(["time (UTC)", "event", "details"])
        for e in db.q("SELECT * FROM arena_events WHERE session_id=? ORDER BY id", (sid,)):
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(e["ts"])), e["type"], live.csv_cell(e["payload_json"])])
    else:
        board = arena.leaderboard(s, visible_only=False)
        hdr = ["rank", "team", "total", "quality", "speed", "bonus"]
        for i, r in enumerate(bp["rounds"]):
            hdr += [f"R{i + 1} {r['title']} quality", f"R{i + 1} speed"]
        hdr += ["awards"]
        w.writerow(hdr)
        aw = arena.awards(s, board) if s["status"] == "ended" else []
        for r in board["rows"]:
            row = [r["rank"], live.csv_cell(r["name"] + (" (disqualified)" if r["disqualified"] else "")), r["total"], r["quality"],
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
