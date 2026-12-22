"""Playful marks on players and teams: the host decides, scores and real names never change, screens show the
stand-in name, a meme card is new only for a few seconds, and nobody else can set a mark."""
from conftest import wait_for
from test_quiz import _act, _anon, _game, _host, prof  # noqa: F401

from backend.core import db
from backend.live import fun


def test_unusual_names_are_suggested_but_ordinary_ones_are_not():
    assert fun.suggest("12345") and fun.suggest("Mario") and fun.suggest("xXgamerXx") and fun.suggest("aaaa")
    assert not fun.suggest("Priya") and not fun.suggest("Sam 2") and not fun.suggest("")


def test_a_mark_changes_only_what_is_shown(prof):
    c, cid = prof
    sid, h, (a, b) = _game(c, cid, names=("Goku99", "Meera"))
    pid = a.player["id"]
    r = c.post(f"/api/quiz/sessions/{sid}/players/{pid}/fun", json={"stamp": "wanted", "rename": True, "card": True})
    assert r.status_code == 200, r.text
    shown = r.json()["shown"]
    assert shown != "Goku99" and shown.endswith("(ex-Goku99)") and r.json()["fun"]["stamp"] == "wanted"   # who the new name is for
    host = _host(c, sid)
    mine = next(p for p in host["players_list"] if p["id"] == pid)
    assert mine["name"] == "Goku99" and mine["shown"] == shown and mine["suggest"] is True   # the host still sees the real name
    screen = _anon().get(f"/api/quiz/screen/{sid}", params={"k": host["screen_key"]}).json()
    assert shown in screen["names"] and "Goku99" not in screen["names"]
    assert screen["card"]["name"] == shown and screen["card"]["caption"] and screen["card"]["kind"] == "wanted"
    assert a.get("/api/quiz/play").json()["player"]["name"] == shown
    # the card is only new for a few seconds
    db.ex("UPDATE quiz_players SET fun_json=? WHERE id=?", (db.dumps({"stamp": "wanted", "card_at": db.now() - 60}), pid))
    assert "card" not in _anon().get(f"/api/quiz/screen/{sid}", params={"k": host["screen_key"]}).json()


def test_clear_and_bad_input(prof):
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Zed",))
    url = f"/api/quiz/sessions/{sid}/players/{a.player['id']}/fun"
    assert c.post(url, json={"stamp": "fir"}).json()["fun"]["stamp"] == "fir"
    assert c.post(url, json={"stamp": "not-a-stamp"}).json()["fun"]["stamp"] == "fir"      # unknown stamps are ignored
    assert c.post(url, json={"clear": True}).json() == {"ok": True, "fun": None, "shown": "Zed"}
    assert c.post(f"/api/quiz/sessions/{sid}/players/nope/fun", json={"stamp": "fir"}).status_code == 404
    assert _anon().post(url, json={"stamp": "fir"}).status_code in (401, 403)             # only the owner of the quiz can mark


def test_a_team_mark_shows_on_the_arena_screen(app_client):
    from test_arena import _approve_all, _join, _launch, _team_client
    c, cid = app_client
    h = _launch(c, cid, "quick")
    sid = h["id"]
    _approve_all(c, h)
    assert c.post(f"/api/arena/sessions/{sid}/open").status_code == 200
    name = _team_client().get(f"/api/arena/lookup/{h['code'].lower()}").json()["available_names"][0]
    tc, j = _join(h["code"], name, member="Kid")
    tid = j["team"]["id"]
    url = f"/api/arena/sessions/{sid}/teams/{tid}/fun"
    r = c.post(url, json={"stamp": "breaking", "rename": True, "card": True})
    assert r.status_code == 200, r.text
    shown = r.json()["shown"]
    key = c.get(f"/api/arena/sessions/{sid}").json()["screen_key"]
    sv = _team_client().get(f"/api/arena/screen/{sid}", params={"k": key}).json()
    row = next(t for t in sv["teams"] if t["id"] == tid)
    assert row["name"] == shown and row["fun"]["stamp"] == "breaking" and sv["card"]["name"] == shown
    detail = next(t for t in c.get(f"/api/arena/sessions/{sid}").json()["teams_detail"] if t["id"] == tid)
    assert detail["name"] == name and detail["shown"] == shown                       # the host still sees the real name
    assert tc.get("/api/arena/play/state").json()["team"]["name"] == shown
    assert _team_client().post(url, json={"stamp": "fir"}).status_code in (401, 403)
    assert c.post(f"/api/arena/sessions/{sid}/gallery", json={"on": True}).json()["on"] is True
    wall = _team_client().get(f"/api/arena/screen/{sid}", params={"k": key}).json()["gallery"]
    assert [w["name"] for w in wall] == [shown] and wall[0]["kind"] == "breaking"
    assert c.get(f"/api/arena/sessions/{sid}").json()["fun_gallery"] == {"on": True, "count": 1, "left": None}
    c.post(f"/api/arena/sessions/{sid}/gallery", json={"on": False})
    assert c.post(url, json={"clear": True}).json()["fun"] is None


def test_stamp_list_and_the_hosts_own_memes(prof, tmp_path):
    import json
    c, cid = prof
    ids = [s["id"] for s in c.get("/api/fun/stamps").json()]
    assert "wanted" in ids and "keep" not in ids
    assert _anon().get("/api/fun/stamps").status_code in (401, 403)
    # a meme the host dropped into the custom folder joins the list; bad entries, clashes and missing files are ignored
    (tmp_path / "stamps.json").write_text(json.dumps([
        {"id": "mymeme", "file": "m.png", "label": "My meme", "caption": "{name}, bhai?"},
        {"id": "../x", "file": "m.png"}, {"id": "gone", "file": "none.png"}, {"id": "wanted", "file": "m.png"},
        {"id": "evil", "file": "../../secret.png"}, "junk"]))
    (tmp_path / "m.png").write_bytes(b"\x89PNG")
    found = fun.custom(tmp_path)
    assert list(found) == ["mymeme"] and found["mymeme"]["img"] == "custom/m.png"
    assert fun.custom(tmp_path / "nothing") == {}


def test_the_gallery_wall_lists_every_marked_player_until_the_host_hides_it(prof):
    c, cid = prof
    sid, h, (a, b, d) = _game(c, cid, names=("Goku99", "Meera", "12345"))
    key = _host(c, sid)["screen_key"]
    screen = lambda: _anon().get(f"/api/quiz/screen/{sid}", params={"k": key}).json()
    c.post(f"/api/quiz/sessions/{sid}/players/{a.player['id']}/fun", json={"stamp": "wanted"})
    c.post(f"/api/quiz/sessions/{sid}/players/{d.player['id']}/fun", json={"rename": True})
    assert "gallery" not in screen()                                             # off until the host shows it
    assert _host(c, sid)["fun_gallery"] == {"on": False, "count": 2, "left": None}
    assert c.post(f"/api/quiz/sessions/{sid}/gallery", json={"on": True}).json()["on"] is True
    wall = screen()["gallery"]
    assert [w["kind"] for w in wall] == ["wanted", "idcard"] and all("Meera" not in w["name"] for w in wall)
    assert _anon().post(f"/api/quiz/sessions/{sid}/gallery", json={"on": True}).status_code in (401, 403)
    c.post(f"/api/quiz/sessions/{sid}/gallery", json={"on": False})
    assert "gallery" not in screen() and _host(c, sid)["fun_gallery"]["on"] is False


def test_fun_options_close_ten_minutes_after_the_game_ends(prof):
    c, cid = prof
    sid, h, (a, b) = _game(c, cid, names=("Goku99", "Meera"))
    _act(c, sid, "start")
    key = _host(c, sid)["screen_key"]
    assert _host(c, sid)["fun_gallery"]["left"] is None                      # still running: no countdown
    _act(c, sid, "end")
    left = _host(c, sid)["fun_gallery"]["left"]
    assert 590 <= left <= 600                                                 # just ended: about ten minutes left
    url = f"/api/quiz/sessions/{sid}/players/{a.player['id']}/fun"
    assert c.post(url, json={"stamp": "wanted"}).status_code == 200
    assert c.post(f"/api/quiz/sessions/{sid}/gallery", json={"on": True}).status_code == 200
    scr = _anon().get(f"/api/quiz/screen/{sid}", params={"k": key}).json()
    assert scr["gallery"] and 0 < scr["gallery_left"] <= 600
    # eleven minutes later everything is closed, but a mark can still be taken off
    row = db.q1("SELECT state_json FROM quiz_sessions WHERE id=?", (sid,))
    st = db.loads(row["state_json"], {})
    st["ended_at"] = db.now() - 660
    db.ex("UPDATE quiz_sessions SET state_json=? WHERE id=?", (db.dumps(st), sid))
    assert _host(c, sid)["fun_gallery"]["left"] == 0
    assert c.post(url, json={"stamp": "fir"}).status_code == 409
    assert c.post(f"/api/quiz/sessions/{sid}/gallery", json={"on": True}).status_code == 409
    assert "gallery" not in _anon().get(f"/api/quiz/screen/{sid}", params={"k": key}).json()   # the wall comes down by itself
    assert c.post(url, json={"clear": True}).status_code == 200
