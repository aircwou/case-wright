"""Case Arena for a whole class: a game drafted automatically with every new case, individual play where each
student registers by name, the 100-student cap, instructor rankings, and a 100-player game end to end."""
import threading
import time

from conftest import wait_for
from test_arena import _act, _approve_all, _ids, _join, _scores_ready, _submit, _team_client, good_answer

from backend.live import arena
from backend import config
from backend.core import db


def _auto_game(c, cid):
    games = [g for g in c.get(f"/api/cases/{cid}/arena").json() if g["auto"]]
    assert len(games) == 1, "every new case gets exactly one drafted game"
    wait_for(lambda: c.get(f"/api/arena/sessions/{games[0]['id']}").json()["status"] == "setup")
    return c.get(f"/api/arena/sessions/{games[0]['id']}").json()


def _new_game(c, cid, **settings):
    """A fresh game with all twists approved and the given settings, ready to open: (sid, code, saved)."""
    h = c.post(f"/api/cases/{cid}/arena", json={"preset": "quick"}).json()
    sid, code = h["id"], h["code"]
    wait_for(lambda: c.get(f"/api/arena/sessions/{sid}").json()["status"] == "setup")
    h = _approve_all(c, dict(c.get(f"/api/arena/sessions/{sid}").json(), id=sid))
    bp = h["blueprint"]
    bp["settings"].update(settings)
    r = c.put(f"/api/arena/sessions/{sid}/blueprint", json={"blueprint": bp, "rev": h["rev"]})
    assert r.status_code == 200, r.text
    return sid, code, r.json()


def test_game_is_drafted_with_every_new_case(app_client):
    c, cid = app_client
    h = _auto_game(c, cid)
    st = h["blueprint"]["settings"]
    assert st["play_mode"] == "individual" and st["max_players"] == 100 and st["teams"] == 100
    assert not st["roles_rotation"] and h["status"] == "setup"
    # drafting a game never runs twice for the same case
    from backend.live import arena_session
    assert arena_session.auto_draft(cid) is None
    # it is listed in the portal, waiting for review
    mine = c.get("/api/arena/sessions").json()
    assert any(g["id"] == h["id"] and g["status"] == "setup" and g["auto"] for g in mine)
    # the join window starts when the instructor opens the game, not when it was drafted
    db.ex("UPDATE arena_sessions SET expires_at=? WHERE id=?", (db.now() - 10, h["id"]))
    _approve_all(c, dict(c.get(f"/api/arena/sessions/{h['id']}").json(), id=h["id"]))
    assert c.post(f"/api/arena/sessions/{h['id']}/open").status_code == 200
    s = db.q1("SELECT expires_at FROM arena_sessions WHERE id=?", (h["id"],))
    assert s["expires_at"] > db.now() + config.ARENA_SESSION_HOURS * 3600 - 60
    assert _team_client().get(f"/api/arena/lookup/{h['code']}").status_code == 200


def test_individual_play_and_class_size_cap(app_client):
    c, cid = app_client
    sid, code, h = _new_game(c, cid, play_mode="individual", max_players=3)
    assert h["blueprint"]["settings"]["teams"] == 3
    c.post(f"/api/arena/sessions/{sid}/open")
    look = _team_client().get(f"/api/arena/lookup/{code}").json()
    assert look["play_mode"] == "individual" and look["teams"] == [] and look["max_players"] == 3
    # a name is required; each student registers with their own name
    assert _team_client().post("/api/arena/join", json={"code": code, "team_name": "", "member_name": ""}).status_code == 400
    priya, jp = _join(code, "Priya S.", member="Priya S.")
    _join(code, "Arjun K.", member="Arjun K.")
    # the same name without the PIN is refused (two students called Priya must tell themselves apart)
    r = _team_client().post("/api/arena/join", json={"code": code, "team_name": "priya s.", "member_name": "priya s."})
    assert r.status_code == 403 and "PIN" in r.json()["detail"]
    # the same student on a second phone, with the PIN: not a new player
    _, again = _join(code, "Priya S.", member="Priya S.", pin=jp["pin"])
    assert again["team"]["id"] == jp["team"]["id"] and not again["created"]
    assert _team_client().get(f"/api/arena/lookup/{code}").json()["players"] == 2
    _join(code, "Meera R.", member="Meera R.")
    # class full: the fourth student is refused and nothing is left behind
    r = _team_client().post("/api/arena/join", json={"code": code, "team_name": "Late L.", "member_name": "Late L."})
    assert r.status_code == 400 and "full" in r.json()["detail"]
    assert not db.q1("SELECT 1 FROM arena_teams WHERE session_id=? AND name='Late L.'", (sid,))
    assert _team_client().get(f"/api/arena/lookup/{code}").json()["full"]
    # the cap can never be raised above the server limit
    h2 = c.get(f"/api/arena/sessions/{sid}").json()
    bp = h2["blueprint"]
    bp["settings"]["max_players"] = 5000
    r = c.put(f"/api/arena/sessions/{sid}/blueprint", json={"blueprint": bp, "rev": h2["rev"]})
    assert r.json()["blueprint"]["settings"]["max_players"] == config.ARENA_MAX_PLAYERS


def test_team_mode_counts_students_not_teams(app_client):
    c, cid = app_client
    sid, code, _ = _new_game(c, cid, play_mode="teams", max_players=4, teams=2)
    c.post(f"/api/arena/sessions/{sid}/open")
    _, a = _join(code, "Alpha", member="A1")
    _join(code, "Alpha", member="A2", pin=a["pin"])
    _, b = _join(code, "Beta", member="B1")
    _join(code, "Beta", member="B2", pin=b["pin"])
    r = _team_client().post("/api/arena/join", json={"code": code, "team_name": "Alpha", "member_name": "A3",
                                                      "pin": a["pin"]})
    assert r.status_code == 400 and "4 students" in r.json()["detail"]


def test_hundred_students_play_and_instructor_sees_rankings(app_client):
    """100 students join at once, see the same round, submit at the same moment and are all scored; the
    instructor's rankings list every student with unique ranks."""
    c, cid = app_client
    sid, code, _ = _new_game(c, cid, play_mode="individual", max_players=100)
    c.post(f"/api/arena/sessions/{sid}/open")
    players, errors = [None] * 100, []

    def join(i):
        try:
            players[i] = _join(code, f"Student {i:03d}", member=f"Student {i:03d}")
        except AssertionError as e:
            errors.append(str(e))
    threads = [threading.Thread(target=join, args=(i,)) for i in range(100)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert not errors and len({p[1]["team"]["id"] for p in players}) == 100
    r = _team_client().post("/api/arena/join", json={"code": code, "team_name": "One Too Many", "member_name": "X"})
    assert r.status_code == 400

    _act(c, sid, "start")
    _act(c, sid, "release")
    views = [p[0].get("/api/arena/play/state").json() for p in players[:100:9]]
    assert len({(v["round"]["instructions"], v["timer"]["deadline_at"]) for v in views}) == 1
    form, ev, opts = views[0]["form"], _ids(c, cid), views[0]["options"]
    codes = []

    def submit(i):
        r = _submit(players[i][0], 0, good_answer(form, ev, opts))
        codes.append(r.status_code)
    threads = [threading.Thread(target=submit, args=(i,)) for i in range(100)]
    t0 = time.time()
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert codes.count(200) == 100, codes
    wait_for(lambda: _scores_ready(c, sid), timeout=120)
    assert time.time() - t0 < 120
    assert db.q1("SELECT COUNT(*) n FROM arena_submissions WHERE session_id=? AND kind='official'", (sid,))["n"] == 100

    rk = c.get(f"/api/arena/sessions/{sid}/rankings").json()
    assert rk["play_mode"] == "individual" and rk["players"] == 100 and rk["played"] == 1
    ranks = [r["rank"] for r in rk["rows"]]
    assert sorted(ranks) == list(range(1, 101))
    assert all(r["rounds"]["0"] is not None for r in rk["rows"])
    assert sum(r["speed"] for r in rk["rows"]) <= 15
    # the board seen by students is the same as the instructor's once revealed
    _act(c, sid, "lock")
    _act(c, sid, "reveal")
    pub = players[0][0].get("/api/arena/play/state").json()["leaderboard"]["rows"]
    assert [(r["team_id"], r["total"]) for r in pub] == [(r["team_id"], r["total"]) for r in rk["rows"]]
    # the portal list shows the leader
    g = next(g for g in c.get("/api/arena/sessions").json() if g["id"] == sid)
    assert g["players"] == 100 and g["leader"]["name"] == rk["rows"][0]["name"]


def test_rankings_are_private_to_the_instructor(app_client, other_client):
    c, cid = app_client
    sid = c.get("/api/arena/sessions").json()[0]["id"]
    assert other_client.get(f"/api/arena/sessions/{sid}/rankings").status_code == 404
    assert _team_client().get(f"/api/arena/sessions/{sid}/rankings").status_code == 401


def test_leaderboard_cache_never_serves_a_stale_score(app_client):
    """The board is cached per game revision; a new score bumps the revision, so it shows at once."""
    c, cid = app_client
    s = db.q1("SELECT * FROM arena_sessions WHERE round_idx>=0 ORDER BY created_at DESC LIMIT 1")
    before = arena.leaderboard(s, visible_only=False)
    row = before["rows"][-1]
    r = c.post(f"/api/arena/sessions/{s['id']}/bonus", json={"team_id": row["team_id"], "points": 3,
                                                              "category": "participation", "reason": "test"})
    s2 = db.q1("SELECT * FROM arena_sessions WHERE id=?", (s["id"],))
    after = arena.leaderboard(s2, visible_only=False)
    if r.status_code == 200:
        assert s2["rev"] > s["rev"]
        assert next(x for x in after["rows"] if x["team_id"] == row["team_id"])["bonus"] == row["bonus"] + 3
    # a caller changing its copy never changes what the next caller sees
    after["rows"][0]["total"] = -999
    assert arena.leaderboard(s2, visible_only=False)["rows"][0]["total"] != -999
