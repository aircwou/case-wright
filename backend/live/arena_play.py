"""What students do in a Case Arena game. routes/arena.py is the HTTP side."""
from __future__ import annotations

import hmac
import re
from .arena import ArenaError
from .arena_session import (
    GRACE,
    _bp,
    _bump,
    _event,
    _finish_escape,
    _fresh,
    _latest,
    _lock,
    _new_score,
    _option_names,
    _players,
    _receipt,
    _round,
    _save_state,
    _st,
    _team_id,
    _teams,
    _wildcard_for,
    evaluate_job,
)
from fastapi import HTTPException
from . import arena, workers
from .. import config
from ..core import db
from ..web import security


# ------------------------------------------------------------------------------------------- helpers
def _bad(e: ArenaError):
    raise HTTPException(400, str(e))


def lookup(code, request):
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


def join(body, request):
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


def set_identity(body, ta):
    team, s = ta
    emblem = body.emblem if body.emblem in arena.EMBLEMS else team["emblem"]
    color = body.color if re.fullmatch(r"#[0-9a-fA-F]{6}", body.color or "") else team["color"]
    with db.tx() as t:
        t.execute("UPDATE arena_teams SET emblem=?, color=?, motto=? WHERE id=?",
                  (emblem, color, body.motto.strip()[:60], team["id"]))
        _bump(t, s["id"])
    return {"ok": True}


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


def save_draft(body, ta):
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


def submit(body, ta):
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
        workers.submit_eval(evaluate_job, score_id)
    return _receipt(sub, missing=missing)


def answer_puzzle(body, ta):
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


def finish_escape(ta):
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


def use_powerup(body, ta):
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


def vote(body, ta):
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
