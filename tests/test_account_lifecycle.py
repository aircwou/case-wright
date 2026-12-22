"""Emailed password reset, downloading and deleting your own data, and the welcome / share-reminder emails."""
import re

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

from backend import app as appmod
from backend.accounts import auth, lifecycle
from backend.core import db, mailer
from backend.web import security

NEW = "Violet-lantern-42-river"
SECRET_TEXT = "CONFIDENTIAL-BOARD-MEMO " * 20


@pytest.fixture(autouse=True)
def clean_users():
    """Each test starts without the previous test's accounts, so the same addresses can be used again."""
    for t in ("password_resets", "cases", "case_materials", "notifications", "sessions", "users"):
        db.ex(f"DELETE FROM {t}")
    yield


@pytest.fixture
def sent(monkeypatch):
    """Mail is 'configured' and every message is recorded instead of sent."""
    out = []
    monkeypatch.setattr(mailer, "email_configured", lambda: True)
    monkeypatch.setattr(mailer, "send_email", lambda to, subject, text, html=None: out.append((to, subject, text)) or True)
    return out


def client_for(uid):
    c = TestClient(appmod.app)
    c.cookies.set("cw_session", auth.create_session(uid))
    return c


def add_case(uid, title="My case", age_days=0, shared=False, status="ready"):
    cid, t = db.new_id(), db.now() - age_days * 86400
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_text,package_json,context_json,share_token,created_at,updated_at)
             VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (cid, uid, title, status, SECRET_TEXT, db.dumps({"narrative": {"opening": "o"}}), db.dumps({"course": "MBA"}),
           "tok" + cid if shared else None, t, t))
    return cid


def token_from(sent_mail):
    return re.search(r"#/reset/([\w-]+)", sent_mail[-1][2]).group(1)


def ask(client, email):
    return client.post("/api/auth/forgot", json={"email": email})


# ---------------------------------------------------------------- password reset

def test_forgot_answers_alike_and_only_mails_real_accounts(client, make_user, sent):
    make_user("real@uni.edu")
    a, b = ask(client, "real@uni.edu"), ask(client, "nobody@uni.edu")
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert [m[0] for m in sent] == ["real@uni.edu"]


def test_forgot_sends_nothing_when_email_is_off(client, make_user, monkeypatch):
    out = []
    monkeypatch.setattr(mailer, "email_configured", lambda: False)
    monkeypatch.setattr(mailer, "send_email", lambda *a, **k: out.append(a) or True)
    make_user("real@uni.edu")
    assert ask(client, "real@uni.edu").status_code == 200 and not out
    assert db.q1("SELECT COUNT(*) n FROM password_resets")["n"] == 0


def test_reset_works_once_and_signs_out_other_sessions(client, make_user, sent):
    uid = make_user("once@uni.edu")
    other = auth.create_session(uid)
    ask(client, "once@uni.edu")
    token = token_from(sent)
    row = db.q1("SELECT * FROM password_resets WHERE user_id=?", (uid,))
    assert token not in str(row) and row["token_hash"] != token      # only a hash is stored
    r = client.post("/api/auth/reset", json={"token": token, "password": NEW})
    assert r.status_code == 200
    assert auth.session_for(other) is None
    assert client.post("/api/auth/login", json={"email": "once@uni.edu", "password": PASSWORD}).status_code == 400
    assert client.post("/api/auth/login", json={"email": "once@uni.edu", "password": NEW}).status_code == 200
    again = client.post("/api/auth/reset", json={"token": token, "password": "Another-long-pass-77"})
    assert again.status_code == 400


def test_reset_link_expires(client, make_user, sent):
    make_user("late@uni.edu")
    ask(client, "late@uni.edu")
    token = token_from(sent)
    db.ex("UPDATE password_resets SET expires_at=?", (db.now() - 1,))
    assert client.post("/api/auth/reset", json={"token": token, "password": NEW}).status_code == 400


def test_reset_enforces_the_password_policy_and_keeps_the_link(client, make_user, sent):
    make_user("weak@uni.edu")
    ask(client, "weak@uni.edu")
    token = token_from(sent)
    assert client.post("/api/auth/reset", json={"token": token, "password": "password123"}).status_code == 400
    assert client.post("/api/auth/reset", json={"token": token, "password": "short"}).status_code == 422
    assert client.post("/api/auth/reset", json={"token": token, "password": NEW}).status_code == 200


def test_unknown_token_and_new_request_replaces_old_link(client, make_user, sent):
    make_user("two@uni.edu")
    assert client.post("/api/auth/reset", json={"token": "nope", "password": NEW}).status_code == 400
    ask(client, "two@uni.edu"); first = token_from(sent)
    ask(client, "two@uni.edu"); second = token_from(sent)
    assert first != second
    assert client.post("/api/auth/reset", json={"token": first, "password": NEW}).status_code == 400
    assert client.post("/api/auth/reset", json={"token": second, "password": NEW}).status_code == 200


def test_forgot_is_rate_limited(client, make_user, sent):
    make_user("busy@uni.edu")
    codes = [ask(client, "busy@uni.edu").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert ask(client, "nobody@uni.edu").status_code == 200   # a different address is not blocked


def test_disabled_account_gets_no_link_and_two_factor_stays(client, make_user, sent):
    uid = make_user("off@uni.edu")
    db.ex("UPDATE users SET disabled=1 WHERE id=?", (uid,))
    ask(client, "off@uni.edu")
    assert not sent
    uid2 = make_user("tfa@uni.edu", role="admin")
    db.ex("UPDATE users SET totp_secret='enc' WHERE id=?", (uid2,))
    ask(client, "tfa@uni.edu")
    client.post("/api/auth/reset", json={"token": token_from(sent), "password": NEW})
    assert db.q1("SELECT totp_secret FROM users WHERE id=?", (uid2,))["totp_secret"] == "enc"


# ---------------------------------------------------------------- your data

def test_export_holds_own_data_only_and_no_secrets(make_user):
    a, b = make_user("a@uni.edu"), make_user("b@uni.edu")
    add_case(a, "Mine")
    add_case(b, "Theirs")
    db.ex("UPDATE users SET totp_secret='SECRET-TOTP' WHERE id=?", (a,))
    db.ex("INSERT INTO case_materials (case_id,status,kind,content_json,created_at,updated_at) "
          "SELECT id,'ready','cards','{\"cards\":[1]}',1,1 FROM cases WHERE title='Mine'")
    r = client_for(a).get("/api/me/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert [c["title"] for c in data["cases"]] == ["Mine"]
    assert data["cases"][0]["source_text"] == SECRET_TEXT and data["cases"][0]["materials"] == {"cards": {"cards": [1]}}
    assert data["profile"]["email"] == "a@uni.edu"
    for banned in ("password_hash", "pbkdf2", "SECRET-TOTP", "totp", "Theirs", "b@uni.edu"):
        assert banned not in r.text


def test_export_needs_sign_in(client):
    assert client.get("/api/me/export").status_code == 401


def test_delete_account_needs_password_and_removes_only_own_data(make_user):
    a, b = make_user("del@uni.edu"), make_user("keep@uni.edu")
    mine, theirs = add_case(a), add_case(b)
    db.ex("INSERT INTO notifications (id,user_id,subject,body,created_at) VALUES (?,?,?,?,?)", (db.new_id(), a, "s", "b", 1))
    c = client_for(a)
    assert c.post("/api/me/delete", json={"password": "wrong-password-1"}).status_code == 400
    assert db.q1("SELECT id FROM users WHERE id=?", (a,))
    assert c.post("/api/me/delete", json={"password": PASSWORD}).status_code == 200
    assert not db.q1("SELECT id FROM users WHERE id=?", (a,))
    assert not db.q1("SELECT id FROM cases WHERE id=?", (mine,))
    assert not db.q("SELECT 1 FROM notifications WHERE user_id=?", (a,))
    assert c.get("/api/me").status_code == 401
    assert db.q1("SELECT id FROM users WHERE id=?", (b,)) and db.q1("SELECT id FROM cases WHERE id=?", (theirs,))


def test_administrators_cannot_delete_themselves_here(make_user):
    a = make_user("boss@uni.edu", role="admin")
    assert client_for(a).post("/api/me/delete", json={"password": PASSWORD}).status_code == 400
    assert db.q1("SELECT id FROM users WHERE id=?", (a,))


# ---------------------------------------------------------------- lifecycle emails

def test_welcome_email_after_registration(client, sent):
    r = client.post("/api/auth/register", json={"name": "Prof. W", "email": "new@uni.edu", "password": NEW})
    assert r.status_code == 200
    to, subject, text = sent[-1]
    assert to == "new@uni.edu" and "Welcome" in subject and "/#/new" in text


def test_welcome_respects_opt_out_and_the_email_switch(make_user, sent, monkeypatch):
    uid = make_user("quiet@uni.edu")
    db.ex("UPDATE users SET email_alerts=0 WHERE id=?", (uid,))
    lifecycle.welcome(uid)
    assert not sent
    db.ex("UPDATE users SET email_alerts=1 WHERE id=?", (uid,))
    monkeypatch.setattr(mailer, "email_configured", lambda: False)
    lifecycle.welcome(uid)
    assert not sent


def test_share_reminder_once_per_case_and_only_when_due(make_user, sent):
    a = make_user("nudge@uni.edu")
    due = add_case(a, "Due case", age_days=4)
    add_case(a, "Too new", age_days=1)
    add_case(a, "Shared", age_days=5, shared=True)
    add_case(a, "Failed", age_days=5, status="failed")
    add_case(a, "Ancient", age_days=90)
    assert lifecycle.nudge_unshared() == 1
    to, subject, text = sent[-1]
    assert to == "nudge@uni.edu" and "Due case" in subject and due in text
    assert "CONFIDENTIAL" not in text and "MBA" not in text      # nothing from the case but its title
    assert lifecycle.nudge_unshared() == 0 and len(sent) == 1    # recorded, so not sent again
    assert db.q1("SELECT nudged_at FROM cases WHERE id=?", (due,))["nudged_at"]


def test_share_reminder_skips_opted_out_and_disabled_email(make_user, sent, monkeypatch):
    a = make_user("opt@uni.edu")
    add_case(a, age_days=4)
    db.ex("UPDATE users SET email_alerts=0 WHERE id=?", (a,))
    assert lifecycle.nudge_unshared() == 0
    db.ex("UPDATE users SET email_alerts=1 WHERE id=?", (a,))
    monkeypatch.setattr(mailer, "email_configured", lambda: False)
    assert lifecycle.nudge_unshared() == 0 and not sent
