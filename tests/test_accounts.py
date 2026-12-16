"""Accounts and security: access control, registration, rate limits, quotas, sessions, headers, cron."""
import threading

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

from backend.cases import ai, jobs
from backend import app as appmod, config
from backend.accounts import auth, invites
from backend.core import db, settings, usage
from backend.sources import ingest, monitor
from backend.ai_services import llm
from backend.web import security
from backend.routes import cases as case_routes, watch as watch_routes

TEXT = "A retailer must decide how to respond to falling loyalty. " * 10
GOOD = "Violet-lantern-42-river"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    """Each test starts with default settings, no usage records and no background case writing."""
    monkeypatch.setattr(jobs, "submit", lambda cid: db.ex("UPDATE cases SET status='queued' WHERE id=?", (cid,)))
    yield
    for table in ("usage", "settings", "cases"):
        db.ex(f"DELETE FROM {table} WHERE {'key NOT LIKE ?' if table == 'settings' else '1=1'}",
              ("^_%",) if table == "settings" else ())
    settings.clear_cache()


def reg(client, email, password=GOOD, **extra):
    security.reset_rate_limits()
    return client.post("/api/auth/register", json={"name": "Prof. R", "email": email, "password": password, **extra})


def signed_in(make_user, email, **kw):
    uid = make_user(email, **kw)
    c = TestClient(appmod.app)
    c.cookies.set("cw_session", auth.create_session(uid))
    return c, uid


def add_case(uid, status="failed"):
    cid, t = db.new_id(), db.now()
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_text,package_json,created_at,updated_at)
             VALUES (?,?,?,?,?,?,?,?)""",
          (cid, uid, "T", status, TEXT, db.dumps({"narrative": {"opening": "o"}}), t, t))
    return cid


def add_watch_and_event(uid):
    wid, eid = db.new_id(), db.new_id()
    db.ex("INSERT INTO watchlists (id,user_id,name,industries,keywords,created_at) VALUES (?,?,?,?,?,?)",
          (wid, uid, "W", '["Retail"]', "[]", db.now()))
    db.ex("""INSERT INTO events (id,user_id,watchlist_id,url,title,summary,status,created_at)
             VALUES (?,?,?,?,?,?,?,?)""", (eid, uid, wid, f"https://news.example/{eid}", "E", "s", "new", db.now()))
    return wid, eid


def new_case(client):
    return client.post("/api/cases", json={"source_kind": "text", "source_text": TEXT})


# --------------------------------------------------------------------------- access control

def test_other_users_and_visitors_cannot_touch_data(client, make_user):
    owner, uid = signed_in(make_user, "owner@uni.edu")
    other, _ = signed_in(make_user, "other@uni.edu")
    cid = add_case(uid, "ready")
    wid, eid = add_watch_and_event(uid)
    watch = {"name": "x", "industries": ["a"]}
    calls = [("get", f"/api/cases/{cid}", None), ("put", f"/api/cases/{cid}", {"package": {}}),
             ("post", f"/api/cases/{cid}/refine", {"part": "narrative", "instruction": "shorter"}),
             ("post", f"/api/cases/{cid}/retry", None), ("delete", f"/api/cases/{cid}", None),
             ("get", f"/api/cases/{cid}/versions", None), ("post", f"/api/cases/{cid}/versions/1/restore", None),
             ("post", f"/api/cases/{cid}/share", {"enabled": True}), ("get", f"/api/cases/{cid}/export", None),
             ("put", f"/api/watchlists/{wid}", watch), ("post", f"/api/watchlists/{wid}/scan", None),
             ("post", f"/api/events/{eid}/draft", {"context": {}})]
    for method, path, body in calls:
        kw = {"json": body} if body is not None else {}
        assert client.request(method, path, **kw).status_code == 401, path
        assert other.request(method, path, **kw).status_code == 404, path
    other.delete(f"/api/watchlists/{wid}")
    other.post(f"/api/events/{eid}/dismiss")
    assert db.q1("SELECT status FROM events WHERE id=?", (eid,))["status"] == "new"
    assert db.q1("SELECT id FROM watchlists WHERE id=?", (wid,))
    assert db.q1("SELECT status, share_token FROM cases WHERE id=?", (cid,)) == {"status": "ready", "share_token": None}
    assert other.get("/api/cases").json() == [] and other.get("/api/events").json() == []
    assert usage.count("refine") + usage.count("scan") + usage.count("case") == 0
    for path in ("/api/me", "/api/cases", "/api/watchlists", "/api/events", "/api/notifications"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/sources/read", data={"kind": "text", "text": TEXT}).status_code == 401


# --------------------------------------------------------------------------- registration

def test_register_sets_cookie_only(client):
    r = reg(client, "New@Uni.edu")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert "httponly" in r.headers["set-cookie"].lower()
    me = client.get("/api/me").json()
    assert me["email"] == "new@uni.edu" and me["role"] == "user" and me["must_change_password"] is False
    assert client.get("/api/status").json()["registration"] == "open"


def test_invite_mode_and_neutral_errors(client, make_user):
    settings.update({"registration_mode": "invite"})
    assert reg(client, "i1@uni.edu").status_code == 400
    bad = reg(client, "i1@uni.edu", invite_code="nope")
    assert bad.status_code == 400
    inv = invites.create("admin")
    make_user("taken@uni.edu")
    existing = reg(client, "taken@uni.edu", invite_code=inv["code"])
    assert existing.status_code == 400 and existing.json() == bad.json()
    assert "exists" not in existing.json()["detail"]
    assert invites.list_invitations()[0]["uses"] == 0  # nothing consumed
    assert reg(client, "i1@uni.edu", password="password123", invite_code=inv["code"]).status_code == 400
    assert reg(client, "i1@uni.edu", invite_code=inv["code"]).status_code == 200
    assert reg(client, "i2@uni.edu", invite_code=inv["code"]).status_code == 400
    assert not db.q1("SELECT id FROM users WHERE email='i2@uni.edu'")


def test_domain_open_and_closed_modes(client, monkeypatch):
    monkeypatch.setenv("CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION", "1")
    settings.update({"registration_mode": "domain", "allowed_email_domains": ["uni.edu"]})
    assert reg(client, "d1@uni.edu").status_code == 200
    assert reg(client, "d2@evil.com").status_code == 403
    assert reg(client, "d2@uni.edu.evil.com").status_code == 403
    assert reg(client, "d2@evil.com", invite_code="bad").status_code == 400
    assert reg(client, "d2@evil.com", invite_code=invites.create("admin")["code"]).status_code == 200
    settings.update({"registration_mode": "closed"})
    assert reg(client, "d3@uni.edu", invite_code=invites.create("admin")["code"]).status_code == 403


def test_common_passwords_are_rejected():
    for pw in ("password", "Password123!", "12345678", "qwerty2024", "aaaaaaaa", "welcome1", "short",
               "jsmith@uni.edu", "jsmith2024"):
        with pytest.raises(ValueError):
            auth.validate_password(pw, "jsmith@uni.edu")
    for pw in ("secret123", PASSWORD, GOOD):
        auth.validate_password(pw, "t@uni.edu")


# --------------------------------------------------------------------------- rate limits

def test_login_is_throttled_per_account_and_address(client, make_user, monkeypatch):
    make_user("guess@uni.edu")
    body = {"email": "guess@uni.edu", "password": "wrong-password"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(10)]
    assert codes == [400] * 8 + [429] * 2
    r = client.post("/api/auth/login", json={**body, "password": PASSWORD})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    # Changing address does not help beyond the account-wide limit.
    monkeypatch.setenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", "1")
    codes = [client.post("/api/auth/login", json=body, headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code
             for i in range(100)]
    assert codes.count(400) == 92 and codes[-1] == 429


def test_registration_is_throttled_per_address(client):
    codes = [client.post("/api/auth/register", json={"name": "n", "email": f"m{i}@uni.edu", "password": GOOD})
             .status_code for i in range(15)]
    assert codes == [200] * 10 + [429] * 5


def test_client_ip_only_trusts_configured_hops(monkeypatch):
    from starlette.requests import Request
    req = Request({"type": "http", "client": ("10.0.0.1", 1),
                   "headers": [(b"x-forwarded-for", b"6.6.6.6, 198.51.100.7, 10.0.0.9")]})
    monkeypatch.delenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", raising=False)
    assert security.client_ip(req) == "10.0.0.1"
    for hops, want in (("1", "10.0.0.9"), ("2", "198.51.100.7"), ("9", "10.0.0.1"), ("x", "10.0.0.1")):
        monkeypatch.setenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", hops)
        assert security.client_ip(req) == want


# --------------------------------------------------------------------------- passwords and sessions

def test_login_logout_and_hashed_tokens(client, make_user):
    uid = make_user("s@uni.edu")
    r = client.post("/api/auth/login", json={"email": "S@uni.edu", "password": PASSWORD})
    assert r.json() == {"ok": True, "must_change_password": False}
    token = client.cookies.get("cw_session")
    stored = [x["token"] for x in db.q("SELECT token FROM sessions WHERE user_id=?", (uid,))]
    assert stored and token not in stored
    assert auth.session_for(stored[0]) is None  # a leaked database row is not a usable token
    assert db.q1("SELECT last_login_at FROM users WHERE id=?", (uid,))["last_login_at"]
    client.post("/api/auth/logout")
    assert auth.session_for(token) is None


def test_change_password_ends_other_sessions(client, make_user):
    c, uid = signed_in(make_user, "p@uni.edu")
    other = auth.create_session(uid)
    admin = auth.create_session(uid, kind="admin")
    body = {"current_password": "wrong", "new_password": GOOD}
    assert client.post("/api/auth/password", json=body).status_code == 401
    assert c.post("/api/auth/password", json=body).status_code == 400
    body["current_password"] = PASSWORD
    for weak in ("password123", PASSWORD):
        assert c.post("/api/auth/password", json={**body, "new_password": weak}).status_code == 400
    assert c.post("/api/auth/password", json=body).json() == {"ok": True}
    assert c.get("/api/me").status_code == 200
    assert auth.session_for(other) is None and auth.session_for(admin, kind="admin") is None
    assert auth.check_credentials("p@uni.edu", GOOD) and not auth.check_credentials("p@uni.edu", PASSWORD)
    codes = [c.post("/api/auth/password", json=body).status_code for _ in range(10)]
    assert codes[-1] == 429


def test_forced_password_change_blocks_everything_else(make_user):
    c, uid = signed_in(make_user, "f@uni.edu")
    auth.set_password(uid, "Temporary-pass-77", must_change=True, keep_token=c.cookies.get("cw_session"))
    assert c.get("/api/me").json()["must_change_password"] is True
    for method, path in (("get", "/api/cases"), ("get", "/api/watchlists"), ("patch", "/api/me"),
                         ("get", "/api/notifications")):
        r = c.request(method, path, **({"json": {"name": "x"}} if method == "patch" else {}))
        assert r.status_code == 403 and r.json()["detail"] == auth.MUST_CHANGE_MESSAGE, path
    r = c.post("/api/auth/password", json={"current_password": "Temporary-pass-77", "new_password": GOOD})
    assert r.status_code == 200 and c.get("/api/cases").status_code == 200
    auth.set_password(uid, "Temporary-pass-78", must_change=True)
    assert c.get("/api/me").status_code == 401  # a reset signs the person out
    assert c.post("/api/auth/logout").status_code == 200


def test_old_sessions_are_removed_at_start_up(make_user):
    uid = make_user("x@uni.edu")
    live, dead = auth.create_session(uid), auth.create_session(uid, ttl=-1)
    db.ex("INSERT INTO sessions (token,user_id,created_at,expires_at) VALUES ('plain',?,1,?)", (uid, db.now() + 999))
    with TestClient(appmod.app):
        assert db.q1("SELECT COUNT(*) n FROM sessions WHERE user_id=?", (uid,))["n"] == 1
        assert auth.session_for(live) and not auth.session_for(dead)


# --------------------------------------------------------------------------- quotas

def test_case_limits(make_user):
    c, uid = signed_in(make_user, "q@uni.edu")
    assert [new_case(c).status_code for _ in range(2)] == [200, 200]
    r = new_case(c)
    assert r.status_code == 429 and "being written" in r.json()["detail"]
    db.ex("UPDATE cases SET status='ready'")
    settings.update({"limit_cases_per_user_day": 3})
    assert new_case(c).status_code == 200
    r = new_case(c)
    assert r.status_code == 429 and "3 new cases" in r.json()["detail"] and "24 hours" in r.json()["detail"]
    assert int(r.headers["retry-after"]) > 86000
    assert db.q1("SELECT COUNT(*) n FROM cases")["n"] == 3 and usage.count("case", user_id=uid) == 3
    settings.update({"limit_cases_per_user_day": 100, "limit_cases_global_day": 3})
    other, _ = signed_in(make_user, "q2@uni.edu")
    assert "service-wide" in new_case(other).json()["detail"]
    settings.update({"limit_cases_global_day": 0})
    assert "turned off" in new_case(other).json()["detail"]


def test_retry_and_draft_count_as_cases(make_user, monkeypatch):
    c, uid = signed_in(make_user, "r@uni.edu")
    settings.update({"limit_cases_per_user_day": 2})
    cid = add_case(uid)
    assert c.post(f"/api/cases/{cid}/retry").status_code == 200
    assert c.post(f"/api/cases/{cid}/retry").status_code == 200  # already queued: not counted
    assert usage.count("case", user_id=uid) == 1
    fetched = []

    def fake_from_url(url):
        fetched.append(url)
        raise ingest.IngestError("no")

    monkeypatch.setattr(ingest, "from_url", fake_from_url)
    _, eid = add_watch_and_event(uid)
    first = c.post(f"/api/events/{eid}/draft", json={"context": {}})
    assert first.status_code == 200 and usage.count("case", user_id=uid) == 2
    assert c.post(f"/api/events/{eid}/draft", json={"context": {}}).json() == first.json()
    _, eid2 = add_watch_and_event(uid)
    db.ex("UPDATE cases SET status='failed'")
    assert c.post(f"/api/events/{eid2}/draft", json={"context": {}}).status_code == 429
    assert c.post(f"/api/cases/{cid}/retry").status_code == 429
    assert len(fetched) == 1  # nothing is fetched for a refused draft
    assert db.q1("SELECT status FROM cases WHERE id=?", (cid,))["status"] == "failed"


def test_refine_scan_and_source_limits_and_attribution(make_user, monkeypatch):
    c, uid = signed_in(make_user, "z@uni.edu")
    settings.update({"limit_refines_per_user_day": 1, "limit_scans_per_user_day": 1,
                     "limit_source_reads_per_user_day": 1, "demo_mode": "off"})
    seen = []

    def spy(result):
        def fake(*a, **k):
            seen.append(llm.attributed_to())
            return result
        return fake

    monkeypatch.setattr(ai, "refine_part", spy({"opening": "n"}))
    monkeypatch.setattr(ai, "analyze_source", spy({}))
    monkeypatch.setattr(monitor, "scan_watchlist", spy([]))
    cid = add_case(uid, "ready")
    wid, _ = add_watch_and_event(uid)
    refine = lambda: c.post(f"/api/cases/{cid}/refine", json={"part": "narrative", "instruction": "shorter"})
    scan = lambda: c.post(f"/api/watchlists/{wid}/scan")
    read = lambda: c.post("/api/sources/read", data={"kind": "text", "text": TEXT})
    for action in (refine, scan, read):
        assert action().status_code == 200
        assert action().status_code == 429
    assert [s["user_id"] for s in seen] == [uid] * 3 and seen[0]["case_id"] == cid


def test_concurrent_requests_do_not_overshoot(make_user):
    uid = make_user("t@uni.edu")
    settings.update({"limit_scans_per_user_day": 3})

    def attempt():
        try:
            with security.quota("scan", uid):
                pass
        except Exception:
            pass

    threads = [threading.Thread(target=attempt) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert usage.count("scan", user_id=uid) == 3


def test_watchlists_are_capped(make_user):
    c, _ = signed_in(make_user, "w@uni.edu")
    body = {"name": "x", "industries": ["a"]}
    for _ in range(watch_routes.MAX_WATCHLISTS):
        assert c.post("/api/watchlists", json=body).status_code == 200
    assert c.post("/api/watchlists", json=body).status_code == 400


def test_source_reading_does_not_run_on_the_event_loop():
    import inspect
    assert not inspect.iscoroutinefunction(case_routes.read_source)


# --------------------------------------------------------------------------- headers, docs, Origin

def test_security_headers_everywhere(client, monkeypatch):
    for path in ("/", "/health", "/static/app/main.js", "/api/me", "/nothing-here"):
        h = client.get(path).headers
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY", path
        assert h["referrer-policy"] == "no-referrer"
        assert h["content-security-policy"] == security.CSP
        assert "strict-transport-security" not in h
    monkeypatch.setenv("CASEWRIGHT_ENV", "production")
    assert "max-age=" in client.get("/health").headers["strict-transport-security"]


def test_docs_are_off_in_production(monkeypatch):
    assert security.app_kwargs() == {}
    monkeypatch.setenv("CASEWRIGHT_ENV", "production")
    assert security.app_kwargs() == {"docs_url": None, "redoc_url": None, "openapi_url": None}


def test_origin_check(client, monkeypatch):
    post = lambda **headers: client.post("/api/auth/logout", headers=headers)
    assert post().status_code == 200
    assert post(Origin="http://testserver").status_code == 200  # same as Host
    assert post(Origin="http://localhost:8000").status_code == 200  # BASE_URL
    for origin in ("https://evil.example", "http://sub.testserver", "http://testserver:81", "null",
                   "https://localhost:8000", "http://testserver:abc"):
        r = post(Origin=origin)
        assert r.status_code == 403 and r.headers["x-frame-options"] == "DENY", origin
    monkeypatch.setattr(config, "BASE_URL", "https://cases.uni.edu")
    assert post(Origin="https://cases.uni.edu").status_code == 200
    assert post(Origin="https://cases.uni.edu:443").status_code == 200
    assert client.get("/health", headers={"Origin": "https://evil.example"}).status_code == 200


# --------------------------------------------------------------------------- cron

def test_cron_endpoint(client, monkeypatch):
    token = "cron-token-0123456789"
    ran = threading.Event()
    monkeypatch.setattr(monitor, "scan_all", lambda: ran.set())
    call = lambda t=None: client.post("/api/cron/scan", headers={"X-Cron-Token": t} if t else {})
    monkeypatch.setenv("CRON_TOKEN", "")
    assert call().status_code == 404
    monkeypatch.setenv("CRON_TOKEN", "too-short")
    assert call("too-short").status_code == 404
    monkeypatch.setenv("CRON_TOKEN", token)
    assert call().status_code == 401 and call("wrong-token-0123456789").status_code == 401
    assert not ran.is_set()
    uid = db.new_id()
    auth.create_session(uid, ttl=-1)
    r = call(token)
    assert r.status_code == 202 and r.json() == {"ok": True, "started": True}
    assert ran.wait(5)
    assert not db.q1("SELECT 1 AS x FROM sessions WHERE user_id=?", (uid,))
    monkeypatch.setattr(monitor, "scan_running", lambda: True)
    r = call(token)
    assert r.status_code == 200 and r.json()["started"] is False
    assert [call(token).status_code for _ in range(8)][-1] == 429
