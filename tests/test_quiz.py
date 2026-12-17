"""Live quiz: scoring and ranking rules, the answer window, secrecy of the correct answer, joining, access control,
demo-mode writing, validation of AI output, expiry and cleanup when a case is deleted."""
import asyncio
import json
import time

import pytest
from conftest import ARENA_SOURCE, assert_strict_schema, wait_for

from backend.live import session as live
from backend import config  # noqa: E402
from backend.core import db
from backend.ai_services import llm
from backend.live import quiz


# ------------------------------------------------------------------------------------------- helpers
def _anon():
    from fastapi.testclient import TestClient
    from backend import app as appmod
    return TestClient(appmod.app)


def _make(c, cid, count=5, seconds=20):
    r = c.post(f"/api/cases/{cid}/quiz", json={"count": count, "time_limit": seconds})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    wait_for(lambda: c.get(f"/api/quiz/sessions/{sid}").json()["status"] == "setup")
    return sid


def _host(c, sid):
    return c.get(f"/api/quiz/sessions/{sid}").json()


def _act(c, sid, action, ok=True, **kw):
    r = c.post(f"/api/quiz/sessions/{sid}/action", json={"action": action, **kw})
    if ok:
        assert r.status_code == 200, (action, r.text)
    return r


def _lobby(c, sid):
    r = c.post(f"/api/quiz/sessions/{sid}/open")
    assert r.status_code == 200, r.text
    return r.json()


def _join(code, name):
    pc = _anon()
    r = pc.post("/api/quiz/join", json={"code": code, "name": name})
    assert r.status_code == 200, r.text
    pc.headers.update({"X-Quiz-Player": r.json()["token"]})
    pc.player = r.json()["player"]
    return pc


def _answer(pc, q_index, choice):
    return pc.post("/api/quiz/answer", json={"q_index": q_index, "choice": choice})


def _started_ago(sid, seconds):
    db.ex("UPDATE quiz_sessions SET question_started_at=? WHERE id=?", (db.now() - seconds, sid))


def _game(c, cid, names=("Asha", "Ben", "Chen"), count=5, seconds=20):
    sid = _make(c, cid, count, seconds)
    h = _lobby(c, sid)
    players = [_join(h["code"], n) for n in names]
    return sid, h, players


@pytest.fixture(scope="module")
def prof(app_client):
    return app_client


# ------------------------------------------------------------------------------------------- the rules
def test_scoring_is_500_to_1000_by_speed_and_streak_bonus_is_capped():
    assert quiz.speed_points(0, 20) == 1000
    assert quiz.speed_points(10_000, 20) == 750
    assert quiz.speed_points(20_000, 20) == 500
    assert quiz.speed_points(45_000, 20) == 500      # clamped: a late answer in the grace window is still 500
    assert quiz.speed_points(-5, 20) == 1000
    assert [quiz.streak_bonus(n) for n in range(0, 9)] == [0, 50, 100, 150, 200, 250, 250, 250, 250]


def test_ranks_share_a_place_on_ties():
    rows = quiz.rank_rows([{"score": 900}, {"score": 900}, {"score": 500}, {"score": 500}, {"score": 0}])
    assert [r["rank"] for r in rows] == [1, 1, 3, 3, 5]


def test_player_names_are_cleaned_and_made_unique():
    assert quiz.clean_name("  Sam \t\n  Lee\x00 ") == "Sam Lee"
    assert quiz.clean_name("A‮B​C") == "ABC"
    assert quiz.unique_name("Sam", {"sam"}) == "Sam 2"
    assert quiz.unique_name("Sam", {"sam", "sam 2"}) == "Sam 3"
    long = "x" * 24
    assert len(quiz.unique_name(long, {long})) <= 24


def test_ai_questions_are_repaired_and_checked():
    q = quiz.clean_question({"text": " What  is it? ", "options": ["A", "a", "B", "C", "D", "E"], "correct": 2,
                             "explanation": "Because.", "difficulty": "odd"}, 30)
    assert q["options"] == ["A", "B", "C", "D"] and q["options"][q["correct"]] == "B"
    assert q["difficulty"] == "medium" and q["time"] == 30 and q["text"] == "What is it?"
    assert quiz.clean_question({"text": "t", "options": ["A", "B", "C"], "correct": 1}, 20, strict_four=True) is None
    assert quiz.clean_question({"text": "t", "options": ["A", "B", "C", "D"], "correct": 9}, 20) is None
    assert quiz.clean_question({"text": "", "options": ["A", "B"], "correct": 0}, 20) is None
    tf = quiz.clean_question({"text": "t", "type": "true_false", "options": ["True", "False"], "correct": 1}, 20)
    assert tf["options"] == ["True", "False"] and tf["correct"] == 1
    assert quiz.clean_question({"text": "x" * 900, "options": ["a" * 500, "b"], "correct": 0}, 20)["text"].__len__() == 300
    assert_strict_schema(quiz.QUESTIONS_SCHEMA)


# ---------------------------------------------------------------------------------- writing the questions
def test_demo_mode_writes_the_same_sample_questions_every_time(prof):
    c, cid = prof
    a = _host(c, _make(c, cid, 10))["question_list"]
    b = _host(c, _make(c, cid, 10))["question_list"]
    assert len(a) == 10 and [q["text"] for q in a] == [q["text"] for q in b]
    assert {q["type"] for q in a} <= {"multiple_choice", "true_false"}
    for q in a:
        assert q["time"] == 20 and 0 <= q["correct"] < len(q["options"]) and q["explanation"]
        assert len({o.lower() for o in q["options"]}) == len(q["options"])
        if q["type"] == "multiple_choice":
            assert len(q["options"]) == 4


def test_only_four_question_counts_and_four_times_are_accepted(prof):
    c, cid = prof
    assert c.post(f"/api/cases/{cid}/quiz", json={"count": 7, "time_limit": 20}).status_code == 400
    assert c.post(f"/api/cases/{cid}/quiz", json={"count": 10, "time_limit": 17}).status_code == 400


def test_ai_output_is_used_only_after_checks_and_never_leaks_the_teaching_note(prof, monkeypatch):
    c, cid = prof
    from backend.core import settings
    monkeypatch.setattr(settings, "demo_mode", lambda: False)
    case = db.q1("SELECT * FROM cases WHERE id=?", (cid,))
    pkg = db.loads(case["package_json"], {})
    secret = ("The model answer is that the retailer should quietly abandon every discount programme within eighteen "
              "months and rebuild its loyalty scheme around a paid membership tier for existing customers only")
    pkg["teaching_note"] = {"analysis": [{"model_answer": secret}], "epilogue": "", "quantitative_walkthrough": "",
                            "board_plan": ""}
    seen = {}

    def fake(system, user, schema, **kw):
        seen["user"] = user
        seen["job"] = kw.get("job")
        return {"questions": [
            {"type": "multiple_choice", "text": "Good one?", "options": ["a", "b", "c", "d"], "correct": 1, "explanation": "e",
             "difficulty": "easy"},
            {"type": "multiple_choice", "text": "Duplicate options?", "options": ["a", "A", "c", "d"], "correct": 0,
             "explanation": "e", "difficulty": "easy"},
            {"type": "multiple_choice", "text": "Two only?", "options": ["a", "b"], "correct": 0, "explanation": "e",
             "difficulty": "easy"},
            {"type": "true_false", "text": "A true one?", "options": ["True", "False"], "correct": 0, "explanation": "e",
             "difficulty": "hard"},
            {"type": "multiple_choice", "text": "Leaky?", "options": ["x", "y", "z", "w"], "correct": 0,
             "explanation": secret, "difficulty": "easy"},
            {"type": "multiple_choice", "text": "Third fine one?", "options": ["a", "b", "c", "d"], "correct": 3, "explanation": "",
             "difficulty": "medium"},
            {"type": "multiple_choice", "text": "Fourth fine one?", "options": ["a", "b", "c", "d"], "correct": 2, "explanation": "",
             "difficulty": "medium"},
        ]}

    monkeypatch.setattr(llm, "call_json", fake)
    qs = quiz.generate_questions({"id": cid}, pkg, 4, 20)
    assert [q["text"] for q in qs] == ["Good one?", "A true one?", "Third fine one?", "Fourth fine one?"]
    assert "Duplicate options?" not in [q["text"] for q in qs] and "Two only?" not in [q["text"] for q in qs]
    assert "Leaky?" not in [q["text"] for q in qs] and seen["job"] == "arena"
    assert "quietly abandon every discount" not in seen["user"]       # the prompt holds student-facing material only


# ------------------------------------------------------------------------------------------ editing
def test_the_teacher_can_edit_reorder_add_and_delete_questions(prof):
    c, cid = prof
    sid = _make(c, cid, 5)
    h = _host(c, sid)
    qs = h["question_list"]
    qs.reverse()
    qs[0]["text"] = "Edited first?"
    qs[0]["time"] = 30
    qs.append({"type": "multiple_choice", "text": "Brand new?", "options": ["One", "Two", "Three", "Four"], "correct": 3,
               "explanation": "Because four.", "difficulty": "hard", "time": 10})
    del qs[1]
    r = c.put(f"/api/quiz/sessions/{sid}/questions", json={"questions": qs, "rev": h["rev"]})
    assert r.status_code == 200, r.text
    got = _host(c, sid)["question_list"]
    assert got[0]["text"] == "Edited first?" and got[0]["time"] == 30 and got[-1]["text"] == "Brand new?" and len(got) == 5
    # a stale window is refused rather than overwriting
    assert c.put(f"/api/quiz/sessions/{sid}/questions", json={"questions": qs, "rev": h["rev"]}).status_code == 409
    rev = _host(c, sid)["rev"]
    for bad, msg in (({"text": "No answer", "options": ["a", "b"], "correct": -1}, "correct"),
                     ({"text": "Dupes", "options": ["a", "A"], "correct": 0}, "same"),
                     ({"text": "", "options": ["a", "b"], "correct": 0}, "write the question")):
        r = c.put(f"/api/quiz/sessions/{sid}/questions", json={"questions": [bad], "rev": rev})
        assert r.status_code == 400 and msg in r.json()["detail"], r.text
    assert c.put(f"/api/quiz/sessions/{sid}/questions", json={"questions": [], "rev": rev}).status_code == 400
    # one question can be rewritten
    r = c.post(f"/api/quiz/sessions/{sid}/questions/1/regenerate")
    assert r.status_code == 200 and r.json()["question"]["text"] != got[1]["text"]


def test_questions_cannot_be_edited_once_the_quiz_has_started(prof):
    c, cid = prof
    sid, h, _ = _game(c, cid, names=("Solo",))
    _act(c, sid, "start")
    h = _host(c, sid)
    r = c.put(f"/api/quiz/sessions/{sid}/questions", json={"questions": h["question_list"], "rev": h["rev"]})
    assert r.status_code == 400


# ------------------------------------------------------------------------------------- a whole game
def test_a_full_game_scores_streaks_and_ranks(prof):
    c, cid = prof
    sid, h, (asha, ben, chen) = _game(c, cid, count=5)
    code = h["code"]
    assert len(code) == 6 and code.isdigit()
    assert _host(c, sid)["players"] == 3
    _act(c, sid, "start")
    h = _host(c, sid)
    assert h["status"] == "question" and h["question"]["index"] == 0
    right = h["question"]["correct"]
    wrong = (right + 1) % len(h["question"]["options"])
    _started_ago(sid, 0.0)          # asha answers instantly
    assert _answer(asha, 0, right).json() == {"locked": True}
    _started_ago(sid, 10.0)         # ben at half time
    assert _answer(ben, 0, right).status_code == 200
    assert _answer(chen, 0, wrong).status_code == 200      # the last answer closes the question
    h = _host(c, sid)
    assert h["status"] == "reveal" and h["answered"] == 3
    scores = {p["name"]: p["score"] for p in h["players_list"]}
    assert 990 <= scores["Asha"] <= 1000 and 740 <= scores["Ben"] <= 760 and scores["Chen"] == 0
    assert h["distribution"][right] == 2 and h["distribution"][wrong] == 1
    pv = asha.get("/api/quiz/play").json()
    assert pv["result"]["correct"] is True and pv["result"]["points"] == scores["Asha"] and pv["player"]["rank"] == 1
    assert chen.get("/api/quiz/play").json()["result"]["correct"] is False
    # question 2: asha and ben both right again: the streak bonus is +50 for the second correct answer in a row
    _act(c, sid, "leaderboard")
    assert c.get(f"/api/quiz/sessions/{sid}").json()["status"] == "board"
    _act(c, sid, "next")
    h = _host(c, sid)
    assert h["question"]["index"] == 1
    right = h["question"]["correct"]
    _started_ago(sid, 0.0)
    for pc in (asha, ben, chen):
        assert _answer(pc, 1, right).status_code == 200
    h = _host(c, sid)
    by = {p["name"]: p for p in h["players_list"]}
    assert by["Asha"]["gain"] >= 1000 + 50 - 20 and by["Chen"]["streak"] == 1 and by["Asha"]["streak"] == 2
    assert by["Asha"]["rank"] == 1
    # finish: the podium and results
    _act(c, sid, "end")
    h = _host(c, sid)
    assert h["status"] == "finished"
    fin = ben.get("/api/quiz/play").json()["final"]
    assert fin["of"] == 5 and fin["correct"] == 2 and fin["podium"][0]["rank"] == 1


def test_players_with_equal_scores_share_a_rank(prof):
    c, cid = prof
    sid, h, (a, b, d) = _game(c, cid, names=("Ann", "Bob", "Dee"), count=5)
    _act(c, sid, "start")
    q = _host(c, sid)["question"]
    wrong = (q["correct"] + 1) % len(q["options"])
    for pc in (a, b, d):     # nobody is right: all on 0
        _answer(pc, 0, wrong)
    ranks = [p["rank"] for p in _host(c, sid)["players_list"]]
    assert ranks == [1, 1, 1]


# ----------------------------------------------------------------------------------- the answer window
def test_answer_window_and_grace_and_one_answer_each(prof):
    c, cid = prof
    sid, h, (a, b) = _game(c, cid, names=("Ann", "Bob"), count=5, seconds=10)
    _act(c, sid, "start")
    q = _host(c, sid)["question"]
    right = q["correct"]
    _started_ago(sid, 11.5)      # past the limit but inside the 2 s grace: accepted, scored as the slowest (500)
    assert _answer(a, 0, right).status_code == 200
    assert _answer(a, 0, right).status_code == 409           # one answer per question
    _started_ago(sid, 12.5)      # past limit + grace
    r = _answer(b, 0, right)
    assert r.status_code == 409 and "Time is up" in r.json()["detail"]
    h = _host(c, sid)             # reading the quiz moves the finished question on to its reveal
    assert h["status"] == "reveal"
    assert {p["name"]: p["score"] for p in h["players_list"]} == {"Ann": 500, "Bob": 0}
    assert _answer(b, 0, right).status_code == 409           # closed now
    assert _answer(a, 5, 0).status_code == 409
    c2 = _anon()
    assert c2.post("/api/quiz/answer", json={"q_index": 0, "choice": 0}).status_code == 401


def test_a_question_is_closed_by_time_without_anyone_pressing_a_button(prof):
    c, cid = prof
    sid, h, (a, b) = _game(c, cid, names=("Ann", "Bob"), count=5, seconds=10)
    _act(c, sid, "start")
    _answer(a, 0, 0)
    assert _host(c, sid)["status"] == "question"             # Bob has until the time is up
    _started_ago(sid, 13)
    assert b.get("/api/quiz/play").json()["session"]["status"] == "reveal"


def test_host_actions_refuse_a_stale_press(prof):
    c, cid = prof
    sid, h, _ = _game(c, cid, names=("Ann",), count=5)
    _act(c, sid, "start")
    rev = _host(c, sid)["rev"]
    assert _act(c, sid, "reveal", rev=rev).status_code == 200
    assert _act(c, sid, "reveal", ok=False, rev=rev).status_code == 409
    rev = _host(c, sid)["rev"]
    _act(c, sid, "next", rev=rev)
    assert _act(c, sid, "next", ok=False, rev=rev).status_code == 409
    assert _host(c, sid)["question"]["index"] == 1
    assert _act(c, sid, "leaderboard", ok=False).status_code == 400       # not revealed yet


def test_skipping_a_question_scores_nothing(prof):
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Ann",), count=5)
    _act(c, sid, "start")
    right = _host(c, sid)["question"]["correct"]
    _answer(a, 0, right)          # this is the only player, so the question closes; use a second game for skip
    sid, h, (a, b) = _game(c, cid, names=("Ann", "Bob"), count=5)
    _act(c, sid, "start")
    right = _host(c, sid)["question"]["correct"]
    _answer(a, 0, right)
    _act(c, sid, "skip")
    h = _host(c, sid)
    assert h["status"] == "question" and h["question"]["index"] == 1
    assert {p["score"] for p in h["players_list"]} == {0}


# --------------------------------------------------------------------------------------------- secrecy
def test_players_and_the_projector_never_see_the_answer_before_the_reveal(prof):
    c, cid = prof
    sid, h, (a, b) = _game(c, cid, names=("Ann", "Bob"), count=5)
    _act(c, sid, "start")
    host = _host(c, sid)
    key = host["screen_key"]
    q = host["question"]
    assert "correct" in q and q["explanation"]
    right = q["correct"]
    _answer(a, 0, right)
    pv = a.get("/api/quiz/play")
    sv = _anon().get(f"/api/quiz/screen/{sid}", params={"k": key})
    for resp in (pv, sv, b.get("/api/quiz/play")):
        assert resp.status_code == 200
        text = resp.text
        assert q["explanation"] not in text
        body = resp.json()
        flat = json.dumps(body)
        assert '"correct"' not in flat and '"explanation"' not in flat and '"distribution"' not in flat
        assert '"result"' not in flat
    assert pv.json()["my_choice"] == right and b.get("/api/quiz/play").json()["my_choice"] is None
    assert sv.json()["answered"] == 1 and "names" not in sv.json()
    # after the reveal it is shown, with the distribution but no names
    _act(c, sid, "reveal")
    sv = _anon().get(f"/api/quiz/screen/{sid}", params={"k": key}).json()
    assert sv["question"]["correct"] == right and sv["question"]["explanation"] and sv["distribution"][right] == 1
    assert "Ann" not in json.dumps(sv.get("distribution"))


def test_the_projector_needs_its_key_and_players_need_their_own_token(prof):
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Ann",))
    host = _host(c, sid)
    anon = _anon()
    assert anon.get(f"/api/quiz/screen/{sid}").status_code == 403
    assert anon.get(f"/api/quiz/screen/{sid}", params={"k": "nope"}).status_code == 403
    assert anon.get(f"/api/quiz/screen/{sid}/qr.svg", params={"k": "nope"}).status_code == 403
    assert anon.get(f"/api/quiz/screen/{sid}", params={"k": host["screen_key"]}).status_code == 200
    assert anon.get("/api/quiz/play").status_code == 401
    bad = _anon()
    bad.headers.update({"X-Quiz-Player": "t.abc." + "0" * 32})     # an Arena-style team token
    assert bad.get("/api/quiz/play").status_code == 401
    tok = a.headers["X-Quiz-Player"]
    forged = _anon()
    forged.headers.update({"X-Quiz-Player": tok[:-4] + "0000"})
    assert forged.get("/api/quiz/play").status_code == 401
    # the token is stored hashed
    row = db.q1("SELECT token_hash FROM quiz_players WHERE id=?", (a.player["id"],))
    assert row["token_hash"] != tok and tok not in json.dumps(row)
    # a removed player is signed out
    assert c.delete(f"/api/quiz/sessions/{sid}/players/{a.player['id']}").status_code == 200
    assert a.get("/api/quiz/play").status_code == 401


# --------------------------------------------------------------------------------------- joining
def test_names_are_validated_and_duplicates_get_a_number(prof):
    c, cid = prof
    sid = _make(c, cid, 5)
    code = _lobby(c, sid)["code"]
    anon = _anon()
    for bad in ("", "   ", "\x00\x01", "x" * 25):
        r = anon.post("/api/quiz/join", json={"code": code, "name": bad})
        assert r.status_code == 400, bad
    assert anon.post("/api/quiz/join", json={"code": "000000", "name": "Ann"}).status_code == 404
    names = [_join(code, n).player["name"] for n in ("  Sam   Lee ", "sam lee", "Sam Lee")]
    assert names == ["Sam Lee", "sam lee 2", "Sam Lee 3"]
    assert anon.get(f"/api/quiz/lookup/{code}").json()["players"] == 3
    assert anon.get("/api/quiz/lookup/123456").status_code == 404


def test_a_quiz_holds_at_most_the_player_limit(prof, monkeypatch):
    c, cid = prof
    monkeypatch.setattr(config, "QUIZ_MAX_PLAYERS", 3)
    sid = _make(c, cid, 5)
    code = _lobby(c, sid)["code"]
    for n in ("a", "b", "c"):
        _join(code, n)
    r = _anon().post("/api/quiz/join", json={"code": code, "name": "late"})
    assert r.status_code == 400 and "full" in r.json()["detail"]
    assert _anon().get(f"/api/quiz/lookup/{code}").json()["full"] is True


def test_nobody_can_join_before_the_lobby_opens_or_after_the_end(prof):
    c, cid = prof
    sid = _make(c, cid, 5)
    code = db.q1("SELECT code FROM quiz_sessions WHERE id=?", (sid,))["code"]
    assert _anon().post("/api/quiz/join", json={"code": code, "name": "early"}).status_code == 404
    _lobby(c, sid)
    p = _join(code, "ok")
    _act(c, sid, "start")
    _join(code, "late joiner")            # joining a running quiz is allowed
    _act(c, sid, "end")
    assert _anon().post("/api/quiz/join", json={"code": code, "name": "too late"}).status_code == 404
    assert p.get("/api/quiz/play").json()["session"]["status"] == "finished"


def test_a_quiz_expires(prof):
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Ann",))
    db.ex("UPDATE quiz_sessions SET expires_at=? WHERE id=?", (db.now() - 5, sid))
    anon = _anon()
    assert anon.get(f"/api/quiz/lookup/{h['code']}").status_code == 410
    assert anon.post("/api/quiz/join", json={"code": h["code"], "name": "Zed"}).status_code == 410
    assert a.get("/api/quiz/play").status_code == 410
    assert c.get(f"/api/quiz/sessions/{sid}").status_code == 200      # the teacher still sees the results


# --------------------------------------------------------------------------------------------- access
def test_only_the_owner_can_use_the_teacher_endpoints(prof, other_client):
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Ann",))
    o = other_client
    assert o.post(f"/api/cases/{cid}/quiz", json={"count": 5, "time_limit": 20}).status_code == 404
    assert o.get(f"/api/cases/{cid}/quiz").status_code == 404
    assert o.get("/api/quiz/sessions").json() == []
    for method, url, body in (("get", f"/api/quiz/sessions/{sid}", None),
                              ("put", f"/api/quiz/sessions/{sid}/questions", {"questions": [], "rev": 1}),
                              ("post", f"/api/quiz/sessions/{sid}/open", None),
                              ("post", f"/api/quiz/sessions/{sid}/action", {"action": "start"}),
                              ("post", f"/api/quiz/sessions/{sid}/questions/0/regenerate", None),
                              ("post", f"/api/quiz/sessions/{sid}/regenerate", None),
                              ("delete", f"/api/quiz/sessions/{sid}", None),
                              ("delete", f"/api/quiz/sessions/{sid}/players/{a.player['id']}", None),
                              ("get", f"/api/quiz/sessions/{sid}/export.csv", None),
                              ("get", f"/api/quiz/sessions/{sid}/qr.svg", None)):
        r = getattr(o, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, url, r.status_code)
    assert _anon().get(f"/api/quiz/sessions/{sid}").status_code == 401
    assert db.q1("SELECT 1 AS x FROM quiz_sessions WHERE id=?", (sid,))


def test_results_export_is_csv_and_formulas_are_defused(prof):
    c, cid = prof
    sid, h, (a, b) = _game(c, cid, names=("=SUM(A1)", "Bea"), count=5)
    _act(c, sid, "start")
    right = _host(c, sid)["question"]["correct"]
    _answer(a, 0, right)
    _answer(b, 0, (right + 1) % 2)
    r = c.get(f"/api/quiz/sessions/{sid}/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert "'=SUM(A1)" in r.text and "Bea" in r.text and "correct" in r.text


# ------------------------------------------------------------------------------------------- cleanup
def test_deleting_a_case_deletes_its_quizzes_and_players(prof):
    c, cid = prof
    r = c.post("/api/cases", json={"source_kind": "text", "source_text": ARENA_SOURCE, "context": {}})
    other = r.json()["id"]
    wait_for(lambda: c.get(f"/api/cases/{other}").json()["status"] == "ready")
    sid, h, (a,) = _game(c, other, names=("Ann",))
    _act(c, sid, "start")
    _answer(a, 0, 0)
    assert db.q1("SELECT COUNT(*) AS n FROM quiz_answers WHERE session_id=?", (sid,))["n"] == 1
    assert c.delete(f"/api/cases/{other}").status_code == 200
    for tbl in ("quiz_sessions", "quiz_players", "quiz_answers"):
        col = "id" if tbl == "quiz_sessions" else "session_id"
        assert db.q1(f"SELECT COUNT(*) AS n FROM {tbl} WHERE {col}=?", (sid,))["n"] == 0
    assert _anon().get(f"/api/quiz/lookup/{h['code']}").status_code == 404


def test_deleting_a_quiz_removes_it_and_its_players(prof):
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Ann",))
    assert c.delete(f"/api/quiz/sessions/{sid}").status_code == 200
    assert a.get("/api/quiz/play").status_code == 401
    assert c.get(f"/api/quiz/sessions/{sid}").status_code == 404


def test_a_failed_writing_leaves_a_message_and_can_be_retried(prof, monkeypatch):
    c, cid = prof
    from backend.core import settings
    monkeypatch.setattr(settings, "demo_mode", lambda: False)
    monkeypatch.setattr(llm, "call_json", lambda *a, **k: (_ for _ in ()).throw(llm.AIError("Bad key.", "auth")))
    r = c.post(f"/api/cases/{cid}/quiz", json={"count": 5, "time_limit": 20})
    sid = r.json()["id"]
    wait_for(lambda: c.get(f"/api/quiz/sessions/{sid}").json()["status"] == "setup")
    h = _host(c, sid)
    assert "Bad key" in h["error"] and h["question_list"] == []
    assert c.post(f"/api/quiz/sessions/{sid}/open").status_code == 400      # nothing to play yet
    monkeypatch.setattr(settings, "demo_mode", lambda: True)
    assert c.post(f"/api/quiz/sessions/{sid}/regenerate").status_code == 200
    wait_for(lambda: _host(c, sid)["status"] == "setup" and _host(c, sid)["question_list"])
    assert not _host(c, sid)["error"]


def test_live_watcher_cleans_up_when_the_last_screen_leaves():
    async def run():
        w = {"rev": 1, "ev": asyncio.Event(), "n": 0}
        key = ("arena_sessions", "gone")
        live._watch[key] = w
        await live._watcher(key, w)
        assert key not in live._watch and w["ev"].is_set()
    asyncio.run(run())


def test_a_whole_class_answering_at_once_is_all_recorded_once(prof):
    """Feedback from a real class: answers were slow to lock. They run side by side now, and a repeat (a phone retrying
    after a slow network) is refused as 'already answered' without a second row."""
    from concurrent.futures import ThreadPoolExecutor
    c, cid = prof
    names = [f"P{i}" for i in range(12)]
    sid, h, players = _game(c, cid, names=names, count=5, seconds=20)
    _act(c, sid, "start")
    q = _host(c, sid)["question"]
    with ThreadPoolExecutor(12) as pool:
        first = list(pool.map(lambda pc: _answer(pc, 0, q["correct"]).status_code, players))
        again = list(pool.map(lambda pc: _answer(pc, 0, q["correct"]).status_code, players))
    assert first == [200] * 12
    assert again == [409] * 12
    assert db.q1("SELECT COUNT(*) AS n FROM quiz_answers WHERE session_id=?", (sid,))["n"] == 12
    assert _host(c, sid)["status"] == "reveal"          # everyone answered: the question closed


def test_an_answer_is_timed_from_when_it_arrived(prof, monkeypatch):
    """Waiting for a turn on a busy server must not cost the player points."""
    c, cid = prof
    sid, h, (a,) = _game(c, cid, names=("Zed",), count=5, seconds=10)
    _act(c, sid, "start")
    q = _host(c, sid)["question"]
    _started_ago(sid, 1.0)
    real = db.tx

    def slow(*a, **k):          # the database is slow to give this answer its turn
        time.sleep(0.3)
        return real(*a, **k)
    monkeypatch.setattr(db, "tx", slow)
    assert _answer(a, 0, q["correct"]).status_code == 200
    ms = db.q1("SELECT elapsed_ms FROM quiz_answers WHERE session_id=?", (sid,))["elapsed_ms"]
    assert 900 <= ms < 1250      # about 1 s: the 0.3 s wait for a turn is not added on top
