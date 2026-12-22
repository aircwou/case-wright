"""Extra time for the whole class: a host setting that makes every round timer longer (WCAG 2.2.1)."""
import pytest

from test_arena import _act
from test_arena_class import _new_game


def _round_seconds(c, sid):
    _act(c, sid, "start")
    h = _act(c, sid, "release")
    t = h["timer"]
    return t["deadline_at"] - t["server_now"], h["blueprint"]["rounds"][h["round_idx"]]["minutes"] * 60


def test_extra_time_lengthens_every_round(app_client):
    c, cid = app_client
    sid, _code, h = _new_game(c, cid, time_factor=2)
    assert h["blueprint"]["settings"]["time_factor"] == 2
    c.post(f"/api/arena/sessions/{sid}/open")
    left, base = _round_seconds(c, sid)
    assert base * 2 - 5 <= left <= base * 2 + 1


def test_standard_time_by_default_and_factor_is_validated(app_client):
    c, cid = app_client
    sid, _code, h = _new_game(c, cid)
    assert h["blueprint"]["settings"]["time_factor"] == 1
    bp = h["blueprint"]
    bp["settings"]["time_factor"] = 3
    r = c.put(f"/api/arena/sessions/{sid}/blueprint", json={"blueprint": bp, "rev": h["rev"]})
    assert r.status_code == 400 and "Extra time" in r.text
    c.post(f"/api/arena/sessions/{sid}/open")
    left, base = _round_seconds(c, sid)
    assert base - 5 <= left <= base + 1
