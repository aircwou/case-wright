"""Admin API, two-factor codes, command line tool and the admin page."""
import base64
import io
import json
import re

import pytest

from backend import admin_cli, config
from backend.accounts import auth, invites, totp
from backend.core import crypto, db, settings, usage
from backend.sources import fetch
from backend.ai_services import provider_store, providers
from backend.web import security
from backend.routes import admin as admin_routes
from conftest import PASSWORD

KEY = "sk-test-0123456789abcdefWXYZ"
KEY2 = "sk-test-zzzzzzzzzzzzzzzzQRST"
FRONTEND = config.ROOT / "frontend"

# Every admin route except sign-in, as (method, path).
ROUTES = sorted((method, route.path) for route in admin_routes.router.routes
                if route.path.startswith("/api/admin/") and route.path != "/api/admin/login"
                for method in route.methods)
NEEDS_REAUTH = {
    ("POST", "/api/admin/providers"), ("PATCH", "/api/admin/providers/{provider_id}"),
    ("DELETE", "/api/admin/providers/{provider_id}"), ("PUT", "/api/admin/providers/order"),
    ("POST", "/api/admin/users/{user_id}/reset-password"),
    ("PATCH", "/api/admin/users/{user_id}"), ("POST", "/api/admin/users/{user_id}/end-sessions"),
    ("POST", "/api/admin/invitations"), ("PATCH", "/api/admin/settings"),
}


@pytest.fixture(autouse=True)
def clean_providers():
    db.init()
    db.ex("DELETE FROM ai_providers")


def call(client, method, path, body=None):
    path = path.replace("{provider_id}", "x").replace("{user_id}", "x").replace("{invitation_id}", "x")
    return client.request(method, path, json=body if body is not None else {})


def reauthed(client):
    auth.mark_reauth(client.admin_token)
    return client


def secrets_in_database():
    values = [r["api_key_enc"] for r in db.q("SELECT api_key_enc FROM ai_providers") if r["api_key_enc"]]
    values += [r["password_hash"] for r in db.q("SELECT password_hash FROM users")]
    values += [r["totp_secret"] for r in db.q("SELECT totp_secret FROM users") if r["totp_secret"]]
    values += [r["code_hash"] for r in db.q("SELECT code_hash FROM invitations")]
    return values


def assert_no_secrets(text, *extra):
    for value in [KEY, KEY2, PASSWORD, *secrets_in_database(), *extra]:
        assert value not in text


def make_admin(make_user, email=None):
    """An administrator with two-factor set up."""
    email = email or f"{db.new_id()}@uni.edu"
    uid = make_user(email, role="admin")
    secret = totp.new_secret()
    db.ex("UPDATE users SET totp_secret=? WHERE id=?", (crypto.encrypt(secret, f"totp:{uid}"), uid))
    return uid, email, secret


def current_code(secret, offset=0):
    return totp.code_at(secret, int(totp.time.time() // totp.PERIOD) + offset)


# --------------------------------------------------------------------------- access control

def test_route_list_is_complete():
    assert len(ROUTES) >= 20 and NEEDS_REAUTH <= set(ROUTES)


def test_everyone_but_an_admin_is_refused_on_every_route(client, make_user):
    uid = make_user("plain-routes@uni.edu")
    aid, _, _ = make_admin(make_user)
    user_session = auth.create_session(uid)
    cases = {
        "anonymous": {},
        "ordinary user": {"cw_session": user_session},
        "user session as admin cookie": {"cw_admin": user_session},
        "admin-kind session of a non-admin": {"cw_admin": auth.create_session(uid, kind="admin")},
        "admin's ordinary session": {"cw_admin": auth.create_session(aid)},
        "admin's user cookie only": {"cw_session": auth.create_session(aid)},
        "expired admin session": {"cw_admin": auth.create_session(aid, kind="admin", ttl=-1)},
    }
    before = db.q1("SELECT COUNT(*) n FROM users")["n"], settings.all()
    for who, cookies in cases.items():
        client.cookies.clear()
        for name, value in cookies.items():
            client.cookies.set(name, value)
        for method, path in ROUTES:
            r = call(client, method, path)
            assert r.status_code == 403, f"{who}: {method} {path} gave {r.status_code}"
            assert "x-reauth-required" not in r.headers
        # a real body and real ids make no difference
        assert client.patch("/api/admin/settings", json={"registration_mode": "closed"}).status_code == 403
        assert client.patch(f"/api/admin/users/{uid}", json={"disabled": True}).status_code == 403
        assert client.post("/api/admin/providers", json={"kind": "groq", "api_key": KEY}).status_code == 403
    assert (db.q1("SELECT COUNT(*) n FROM users")["n"], settings.all()) == before
    assert provider_store.list_providers() == [] and not db.q1("SELECT disabled FROM users WHERE id=?", (uid,))["disabled"]


def test_demoted_or_disabled_admin_loses_access(admin_client):
    assert admin_client.get("/api/admin/me").status_code == 200
    db.ex("UPDATE users SET role='user' WHERE id=?", (admin_client.user_id,))
    assert admin_client.get("/api/admin/me").status_code == 403
    db.ex("UPDATE users SET role='admin', disabled=1 WHERE id=?", (admin_client.user_id,))
    assert admin_client.get("/api/admin/me").status_code == 403


def test_sensitive_changes_need_the_password_again(admin_client):
    for method, path in NEEDS_REAUTH:
        body = {"kind": "groq", "task": "writing", "ids": []}
        if method == "PATCH":
            body = {"api_key": KEY}
        elif path.endswith("order"):
            body = {"task": "writing", "ids": []}
        elif path == "/api/admin/providers":
            body = {"kind": "groq", "api_key": KEY}
        r = call(admin_client, method, path, body)
        assert r.status_code == 403 and r.headers["x-reauth-required"] == "1", (method, path)
    assert provider_store.list_providers() == []

    assert admin_client.post("/api/admin/reauth", json={"password": "wrong-password"}).status_code == 401
    assert admin_client.post("/api/admin/providers", json={"kind": "groq"}).status_code == 403
    r = admin_client.post("/api/admin/reauth", json={"password": PASSWORD})
    assert r.status_code == 200 and r.json()["valid_until"] > db.now()
    assert admin_client.get("/api/admin/me").json()["reauth_valid_until"] > db.now()
    assert admin_client.post("/api/admin/providers", json={"kind": "groq", "api_key": KEY}).status_code == 200

    # It runs out again.
    db.ex("UPDATE sessions SET reauth_at=? WHERE kind='admin'", (db.now() - security.REAUTH_SECONDS - 1,))
    assert admin_client.get("/api/admin/me").json()["reauth_valid_until"] is None
    pid = provider_store.list_providers()[0]["id"]
    assert admin_client.patch(f"/api/admin/providers/{pid}", json={"api_key": KEY2}).status_code == 403
    assert provider_store.config_for(pid).api_key == KEY


def test_reauth_is_rate_limited(admin_client):
    codes = [admin_client.post("/api/admin/reauth", json={"password": "nope-nope"}).status_code for _ in range(10)]
    assert codes[0] == 401 and codes[-1] == 429
    assert db.q1("SELECT 1 AS x FROM audit_log WHERE action='admin.reauth_failed'")


def test_admin_can_change_their_own_password(admin_client):
    new = "Brand-new-passphrase-42"
    url = "/api/admin/password"
    email = db.q1("SELECT email FROM users WHERE id=?", (admin_client.user_id,))["email"]
    other = auth.create_session(admin_client.user_id, kind="admin")
    assert admin_client.post(url, json={"current_password": "wrong-password", "new_password": new}).status_code == 400
    assert admin_client.post(url, json={"current_password": PASSWORD, "new_password": PASSWORD}).status_code == 400
    assert admin_client.post(url, json={"current_password": PASSWORD, "new_password": "password1"}).status_code == 400
    assert auth.check_credentials(email, PASSWORD)  # nothing changed yet

    r = admin_client.post(url, json={"current_password": PASSWORD, "new_password": new})
    assert r.status_code == 200
    assert auth.check_credentials(email, new) and not auth.check_credentials(email, PASSWORD)
    assert admin_client.get("/api/admin/me").status_code == 200          # this session stays
    assert auth.session_for(other, kind="admin") is None                  # the others end
    assert db.q1("SELECT 1 AS x FROM audit_log WHERE action='admin.password_changed'")
    assert db.q1("SELECT 1 AS x FROM audit_log WHERE action='admin.password_change_failed'")
    assert new not in json.dumps([dict(r) for r in db.q("SELECT * FROM audit_log")])


# --------------------------------------------------------------------------- sign-in

def test_login_needs_password_admin_role_and_a_fresh_code(client, make_user):
    uid, email, secret = make_admin(make_user)
    make_user("plain-login@uni.edu")
    make_user("no-totp@uni.edu", role="admin")
    good = current_code(secret)
    wrong = "000000" if good != "000000" else "111111"
    attempts = [
        {"email": email, "password": "wrong-password", "code": good},
        {"email": email, "password": PASSWORD, "code": wrong},
        {"email": email, "password": PASSWORD, "code": ""},
        {"email": "nobody@uni.edu", "password": PASSWORD, "code": good},
        {"email": "plain-login@uni.edu", "password": PASSWORD, "code": good},
        {"email": "no-totp@uni.edu", "password": PASSWORD, "code": good},
    ]
    for body in attempts:
        r = client.post("/api/admin/login", json=body)
        assert r.status_code == 401 and r.json() == {"detail": "Sign-in failed."}, body
        assert "set-cookie" not in r.headers

    r = client.post("/api/admin/login", json={"email": email.upper(), "password": PASSWORD, "code": good})
    assert r.status_code == 200 and r.json()["ok"]
    assert 0 < r.json()["expires_at"] - db.now() <= auth.ADMIN_SESSION_SECONDS
    cookie = r.headers["set-cookie"].lower()
    for part in ("cw_admin=", "httponly", "samesite=strict", f"max-age={auth.ADMIN_SESSION_SECONDS}"):
        assert part in cookie
    assert "secure" not in cookie  # BASE_URL is http in tests
    assert r.headers["cache-control"] == "no-store" and "token" not in r.text
    me = client.get("/api/admin/me").json()
    assert me["id"] == uid and me["reauth_valid_until"] is None
    assert db.q1("SELECT last_login_at FROM users WHERE id=?", (uid,))["last_login_at"]

    # The same code cannot be used twice.
    assert client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": good}).status_code == 401

    token = client.cookies.get("cw_admin")
    assert client.post("/api/admin/logout").json() == {"ok": True}
    assert auth.session_for(token, kind="admin") is None

    actions = [r["action"] for r in db.q("SELECT action FROM audit_log")]
    assert {"admin.login", "admin.login_failed", "admin.logout"} <= set(actions)
    log = json.dumps(db.q("SELECT * FROM audit_log"))
    assert PASSWORD not in log and "wrong-password" not in log and secret not in log and good not in log


def test_login_cookie_is_secure_over_https(client, make_user, monkeypatch):
    _, email, secret = make_admin(make_user)
    monkeypatch.setattr(config, "BASE_URL", "https://cases.example.edu")
    r = client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": current_code(secret)})
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


def test_disabled_admin_cannot_sign_in(client, make_user):
    uid, email, secret = make_admin(make_user)
    db.ex("UPDATE users SET disabled=1 WHERE id=?", (uid,))
    r = client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": current_code(secret)})
    assert r.status_code == 401


def test_login_is_rate_limited(client, make_user):
    _, email, secret = make_admin(make_user)
    codes = [client.post("/api/admin/login", json={"email": email, "password": "bad-password", "code": "1"}).status_code
             for _ in range(10)]
    assert codes[0] == 401 and codes[-1] == 429
    r = client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": current_code(secret)})
    assert r.status_code == 429


def test_invalid_input_is_never_echoed(admin_client):
    reauthed(admin_client)
    bad = [
        ("post", "/api/admin/providers", {"api_key": KEY}),  # no kind
        ("post", "/api/admin/providers", {"kind": "groq", "api_key": [KEY]}),
        ("post", "/api/admin/providers", [{"api_key": KEY}]),
        ("post", "/api/admin/providers", {"kind": "groq", "api_key": KEY, "surprise": KEY}),
        ("post", "/api/admin/providers", {"kind": "groq", "api_key": KEY + " space"}),
        ("post", "/api/admin/reauth", {"password": PASSWORD, "extra": 1}),
        ("post", "/api/admin/login", {"password": PASSWORD}),
        ("patch", "/api/admin/settings", [PASSWORD]),
    ]
    for method, path, body in bad:
        r = getattr(admin_client, method)(path, json=body)
        assert r.status_code == 400, (path, body, r.text)
        assert KEY not in r.text and PASSWORD not in r.text
    r = admin_client.post("/api/admin/providers", content=f'{{"api_key": "{KEY}",',
                          headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and KEY not in r.text


# --------------------------------------------------------------------------- providers

def test_manage_providers_while_running_and_keys_are_never_returned(admin_client, caplog):
    caplog.set_level("DEBUG")
    reauthed(admin_client)
    seen = []

    def check(r, status=200):
        assert r.status_code == status, r.text
        seen.append(r.text + json.dumps(dict(r.headers)))
        return r.json()

    first = check(admin_client.post("/api/admin/providers", json={
        "kind": "openrouter", "api_key": KEY, "model_writing": "m1", "writing_priority": 0}))
    assert first["has_key"] and first["key_last4"] == "WXYZ" and "api_key" not in first
    second = check(admin_client.post("/api/admin/providers", json={
        "kind": "gemini", "api_key": KEY2, "model_writing": "m2", "writing_priority": 1}))
    assert [p.id for p in provider_store.chain("writing")] == [first["id"], second["id"]]

    listing = check(admin_client.get("/api/admin/providers"))
    assert {p["kind"] for p in listing["presets"]} >= {"openrouter", "gemini", "groq", "custom"}
    assert len(listing["providers"]) == 2

    ordered = check(admin_client.put("/api/admin/providers/order",
                                     json={"task": "writing", "ids": [second["id"], first["id"]]}))
    assert len(ordered["providers"]) == 2
    assert [p.id for p in provider_store.chain("writing")] == [second["id"], first["id"]]
    check(admin_client.put("/api/admin/providers/order", json={"task": "writing", "ids": ["nope"]}), 400)
    check(admin_client.put("/api/admin/providers/order", json={"task": "other", "ids": []}), 400)

    # Disable, then change model and key: the next AI call sees it.
    assert check(admin_client.patch(f"/api/admin/providers/{second['id']}", json={"enabled": False}))["enabled"] is False
    assert [p.id for p in provider_store.chain("writing")] == [first["id"]]
    check(admin_client.patch(f"/api/admin/providers/{first['id']}", json={"model_writing": "m3"}))
    assert provider_store.chain("writing")[0].api_key == KEY  # omitted key is kept
    check(admin_client.patch(f"/api/admin/providers/{first['id']}", json={"api_key": KEY2}))
    cfg = provider_store.chain("writing")[0]
    assert (cfg.model, cfg.api_key) == ("m3", KEY2)
    assert check(admin_client.patch(f"/api/admin/providers/{first['id']}", json={"api_key": ""}))["has_key"] is False

    check(admin_client.patch(f"/api/admin/providers/{first['id']}", json={"kind": "groq"}), 400)
    check(admin_client.patch("/api/admin/providers/none", json={"name": "x"}), 404)
    assert check(admin_client.delete(f"/api/admin/providers/{first['id']}")) == {"ok": True}
    check(admin_client.delete(f"/api/admin/providers/{first['id']}"), 404)

    for path in ("overview", "providers", "users", "invitations", "settings", "usage", "audit", "me"):
        check(admin_client.get(f"/api/admin/{path}"))
    assert_no_secrets("".join(seen))
    actions = {r["action"] for r in db.q("SELECT action FROM audit_log")}
    assert {"provider.create", "provider.update", "provider.order", "provider.delete"} <= actions
    assert_no_secrets(json.dumps(db.q("SELECT * FROM audit_log")))
    assert KEY not in caplog.text and KEY2 not in caplog.text


def test_a_new_model_can_reuse_a_saved_key_without_the_key_leaving_the_server(admin_client):
    reauthed(admin_client)
    post = lambda body: admin_client.post("/api/admin/providers", json=body)
    first = post({"kind": "openrouter", "api_key": KEY, "model_writing": "free/model-a:free", "writing_priority": 0}).json()

    # One key, many models: the copy works, is shown only by its last four characters, and is counted as one account.
    second = post({"kind": "openrouter", "use_key_from": first["id"], "model_writing": "free/model-b:free", "writing_priority": 1})
    assert second.status_code == 200, second.text
    second = second.json()
    assert second["has_key"] and second["key_last4"] == "WXYZ" and KEY not in second.values()
    assert [c.api_key for c in provider_store.chain("writing")] == [KEY, KEY]
    assert sorted(provider_store.sharing_account(second["id"])) == sorted([first["id"], second["id"]])
    assert_no_secrets(json.dumps(admin_client.get("/api/admin/providers").json()))

    # Later changes to one entry's key do not touch the other.
    admin_client.patch(f"/api/admin/providers/{first['id']}", json={"api_key": KEY2})
    assert provider_store.config_for(second["id"]).api_key == KEY

    # Refused: another kind of service, both a key and a source, an unknown or keyless source, and the update route.
    other = post({"kind": "gemini", "use_key_from": second["id"], "model_writing": "m"})
    assert other.status_code == 400 and "can't be used" in other.json()["detail"]
    assert post({"kind": "openrouter", "use_key_from": second["id"], "api_key": KEY2}).status_code == 400
    assert post({"kind": "openrouter", "use_key_from": "nope", "model_writing": "m"}).status_code == 400
    keyless = post({"kind": "openrouter", "model_writing": "m"}).json()
    assert post({"kind": "openrouter", "use_key_from": keyless["id"], "model_writing": "m"}).status_code == 400
    assert admin_client.patch(f"/api/admin/providers/{second['id']}", json={"use_key_from": first["id"]}).status_code == 400
    assert len(provider_store.list_providers()) == 3

    audit = [json.loads(r["detail"]) if isinstance(r["detail"], str) else r["detail"]
             for r in db.q("SELECT detail FROM audit_log WHERE action='provider.create'")]
    assert any(d.get("key_reused") for d in audit)
    assert_no_secrets(json.dumps(db.q("SELECT * FROM audit_log")))


def test_custom_address_must_be_public_and_needs_the_key_to_change(admin_client, monkeypatch):
    reauthed(admin_client)
    checked = []

    def fake_check(url, *, require_https=False):
        checked.append((url, require_https))
        if "internal" in url:
            raise fetch.FetchError("private")
        return url

    monkeypatch.setattr(fetch, "check_url", fake_check)
    new = {"kind": "custom", "api_key": KEY, "base_url": "https://internal.example/v1"}
    assert admin_client.post("/api/admin/providers", json=new).status_code == 400
    assert admin_client.post("/api/admin/providers",
                             json={**new, "base_url": "http://a.example/v1"}).status_code == 400
    p = admin_client.post("/api/admin/providers", json={**new, "base_url": "https://a.example/v1"}).json()
    assert ("https://a.example/v1", True) in checked

    path = f"/api/admin/providers/{p['id']}"
    r = admin_client.patch(path, json={"base_url": "https://b.example/v1"})
    assert r.status_code == 400 and "key again" in r.json()["detail"]
    assert admin_client.patch(path, json={"base_url": "https://internal.example/v1",
                                          "api_key": KEY}).status_code == 400
    assert provider_store.config_for(p["id"]).base_url == "https://a.example/v1"
    assert admin_client.patch(path, json={"base_url": "https://b.example/v1", "api_key": KEY2}).status_code == 200
    # Editing something else does not need the address to be reachable.
    monkeypatch.setattr(fetch, "check_url", lambda *a, **k: pytest.fail("address checked again"))
    assert admin_client.patch(path, json={"base_url": "https://b.example/v1", "enabled": False}).status_code == 200


def test_connection_test(admin_client, monkeypatch):
    used = []

    def fake(cfg):
        used.append(cfg)
        return {"ok": False, "error": f"rejected key {cfg.api_key}", "model": cfg.model, "latency_ms": 12}

    monkeypatch.setattr(providers, "test_connection", fake)
    p = provider_store.create_provider({"kind": "groq", "api_key": KEY, "model_screening": "fast", "enabled": False})
    r = admin_client.post(f"/api/admin/providers/{p['id']}/test")  # no password re-entry needed
    assert r.json() == {"ok": False, "error": "rejected key [key]", "model": "fast", "latency_ms": 12}
    assert used[0].api_key == KEY
    stored = provider_store.get_provider(p["id"])
    assert stored["last_test_ok"] is False and KEY not in stored["last_test_error"]

    def boom(cfg):
        raise RuntimeError(cfg.api_key)

    monkeypatch.setattr(providers, "test_connection", boom)
    r = admin_client.post(f"/api/admin/providers/{p['id']}/test")
    assert r.status_code == 200 and not r.json()["ok"] and KEY not in r.text

    no_key = provider_store.create_provider({"kind": "gemini"})
    assert "No API key" in admin_client.post(f"/api/admin/providers/{no_key['id']}/test").json()["error"]
    monkeypatch.setattr(config, "SECRET", "another-secret-" + "y" * 30)
    r = admin_client.post(f"/api/admin/providers/{p['id']}/test")
    assert r.status_code == 200 and "CASEWRIGHT_SECRET" in r.json()["error"]
    assert admin_client.post("/api/admin/providers/none/test").status_code == 404
    codes = [admin_client.post("/api/admin/providers/none/test").status_code for _ in range(20)]
    assert codes[-1] == 429


# --------------------------------------------------------------------------- users

def test_list_disable_and_end_sessions(admin_client, make_user):
    uid = make_user("target@uni.edu")
    db.ex("""INSERT INTO cases (id,user_id,title,status,created_at,updated_at) VALUES (?,?,?,?,?,?)""",
          (db.new_id(), uid, "T", "ready", db.now(), db.now()))
    users = admin_client.get("/api/admin/users").json()["users"]
    target = next(u for u in users if u["id"] == uid)
    assert target["cases"] == 1 and target["disabled"] is False and target["must_change_password"] is False
    assert set(target) == {"id", "email", "name", "institution", "role", "disabled", "must_change_password",
                           "created_at", "last_login_at", "cases"}

    token = auth.create_session(uid)
    reauthed(admin_client)
    assert admin_client.post(f"/api/admin/users/{uid}/end-sessions").json() == {"ok": True}
    assert auth.session_for(token) is None

    token = auth.create_session(uid)
    r = admin_client.patch(f"/api/admin/users/{uid}", json={"disabled": True})
    assert r.status_code == 200 and r.json()["disabled"] is True
    assert not db.q1("SELECT 1 AS x FROM sessions WHERE user_id=?", (uid,))
    assert auth.session_for(token) is None and not auth.check_credentials("target@uni.edu", PASSWORD)
    assert admin_client.patch(f"/api/admin/users/{uid}", json={"disabled": False}).json()["disabled"] is False

    me = admin_client.user_id
    assert admin_client.patch(f"/api/admin/users/{me}", json={"disabled": True}).status_code == 400
    for body in ({"disabled": "yes"}, {"role": "admin"}, {"disabled": True, "role": "admin"}):
        assert admin_client.patch(f"/api/admin/users/{uid}", json=body).status_code == 400
    assert db.q1("SELECT role, disabled FROM users WHERE id=?", (uid,)) == {"role": "user", "disabled": 0}
    assert admin_client.patch("/api/admin/users/none", json={"disabled": True}).status_code == 404
    assert admin_client.post("/api/admin/users/none/end-sessions").status_code == 404

    # Ending your own sessions keeps the admin session in use.
    assert admin_client.post(f"/api/admin/users/{me}/end-sessions").status_code == 200
    assert admin_client.get("/api/admin/me").status_code == 200


def test_the_last_enabled_admin_cannot_be_disabled(admin_client, make_user, monkeypatch):
    # Reachable only when two administrators act at the same moment, so fake the stale session.
    db.ex("UPDATE users SET disabled=1 WHERE role='admin'")
    last = make_user("last-admin@uni.edu", role="admin")
    app = admin_client.app
    app.dependency_overrides[security.require_admin] = lambda: {"id": "gone", "email": "g@uni.edu", "token": "t",
                                                                "reauth_at": db.now()}
    try:
        r = admin_client.patch(f"/api/admin/users/{last}", json={"disabled": True})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 400 and "last administrator" in r.json()["detail"]


def test_reset_password(admin_client, make_user):
    uid = make_user("reset-me@uni.edu")
    other_admin = make_user("other-admin@uni.edu", role="admin")
    token = auth.create_session(uid)
    reauthed(admin_client)
    r = admin_client.post(f"/api/admin/users/{uid}/reset-password")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    temporary = r.json()["temporary_password"]
    assert len(temporary) >= 12 and auth.check_credentials("reset-me@uni.edu", temporary)
    assert not auth.check_credentials("reset-me@uni.edu", PASSWORD) and auth.session_for(token) is None
    assert db.q1("SELECT must_change_password FROM users WHERE id=?", (uid,))["must_change_password"] == 1
    assert temporary not in json.dumps(db.q("SELECT * FROM audit_log"))
    assert temporary not in admin_client.get("/api/admin/users").text

    assert admin_client.post(f"/api/admin/users/{other_admin}/reset-password").status_code == 400
    assert auth.check_credentials("other-admin@uni.edu", PASSWORD)
    assert admin_client.post("/api/admin/users/none/reset-password").status_code == 404


# --------------------------------------------------------------------------- invitations, settings

def test_invitations(admin_client):
    reauthed(admin_client)
    r = admin_client.post("/api/admin/invitations", json={"email": "New@Uni.edu", "note": "spring"})
    assert r.status_code == 200
    inv = r.json()
    assert inv["link"] == f"{config.BASE_URL}/#/register/{inv['code']}"
    assert inv["email"] == "new@uni.edu" and inv["max_uses"] == 1 and inv["active"]
    listing = admin_client.get("/api/admin/invitations")
    assert inv["code"] not in listing.text and "code_hash" not in listing.text
    assert inv["code"] not in json.dumps(db.q("SELECT * FROM audit_log"))

    for bad in ({"max_uses": 0}, {"max_uses": "3"}, {"expires_days": 9999}, {"email": "nonsense"}, {"x": 1}):
        assert admin_client.post("/api/admin/invitations", json=bad).status_code == 400, bad

    assert admin_client.delete(f"/api/admin/invitations/{inv['id']}").json() == {"ok": True}
    assert not invites.redeem(inv["code"], "new@uni.edu")
    assert admin_client.delete("/api/admin/invitations/none").status_code == 404


def test_settings(admin_client, monkeypatch):
    monkeypatch.setenv("CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION", "1")
    reauthed(admin_client)
    assert admin_client.get("/api/admin/settings").json()["settings"] == settings.all()
    r = admin_client.patch("/api/admin/settings",
                           json={"registration_mode": "domain", "allowed_email_domains": ["Uni.edu"],
                                 "limit_cases_per_user_day": 3, "demo_mode": "on"})
    assert r.status_code == 200 and r.json()["settings"]["allowed_email_domains"] == ["uni.edu"]
    assert settings.get("limit_cases_per_user_day") == 3 and settings.demo_mode()
    for bad in ({"demo_mode": "maybe"}, {"_kdf_salt": "x"}, {"limit_cases_global_day": -1}):
        assert admin_client.patch("/api/admin/settings", json=bad).status_code == 400
    entry = db.q1("SELECT * FROM audit_log WHERE action='settings.update'")
    assert db.loads(entry["detail"])["limit_cases_per_user_day"] == 3 and entry["actor_id"] == admin_client.user_id
    settings.update({"registration_mode": "open", "demo_mode": "auto"})


# --------------------------------------------------------------------------- overview, usage, audit

def test_overview_usage_and_audit(admin_client, make_user):
    db.ex("DELETE FROM usage")
    uid = make_user("busy@uni.edu")
    p = provider_store.create_provider({"kind": "openrouter", "api_key": KEY})
    usage.record("case", user_id=uid)
    usage.record("refine", user_id=uid)
    usage.record("ai_call", user_id=uid, provider_id=p["id"], model="m", input_tokens=10, output_tokens=5)
    usage.record("ai_call", user_id=uid, provider_id=p["id"], model="m", ok=False, error="rate limit")
    db.insert("INSERT INTO scan_log (started_at,finished_at,items_flagged,error) VALUES (?,?,?,?)", (1.0, 2.0, 3, ""))

    o = admin_client.get("/api/admin/overview").json()
    assert o["users"]["total"] >= 2 and o["users"]["admins"] >= 1 and o["database"] == db.backend()
    assert set(o["cases"]) == {"total", "queued", "running", "ready", "failed"}
    assert o["last_scan"] == {"started_at": 1.0, "finished_at": 2.0, "items_flagged": 3, "error": ""}

    u = admin_client.get("/api/admin/usage?days=7").json()
    assert u["by_provider"] == [{"provider_id": p["id"], "name": "OpenRouter", "calls": 2, "errors": 1,
                                 "input_tokens": 10, "output_tokens": 5}]
    assert u["by_user"] == [{"user_id": uid, "email": "busy@uni.edu", "case": 1, "refine": 1, "material": 0, "scan": 0,
                             "source_read": 0}]
    assert u["recent_errors"][0]["error"] == "rate limit" and u["recent_errors"][0]["provider"] == "OpenRouter"
    assert admin_client.get("/api/admin/usage?days=0").status_code == 400
    assert admin_client.get("/api/admin/usage?days=91").status_code == 400

    for n in range(3):
        security.audit("test.entry", target=str(n), detail={"n": n})
    entries = admin_client.get("/api/admin/audit?limit=2").json()["entries"]
    assert [e["target"] for e in entries] == ["2", "1"] and entries[0]["detail"] == {"n": 2}
    older = admin_client.get(f"/api/admin/audit?limit=2&before_id={entries[-1]['id']}").json()["entries"]
    assert older[0]["target"] == "0"
    assert admin_client.get("/api/admin/audit?limit=501").status_code == 400


# --------------------------------------------------------------------------- two-factor codes

def test_totp_matches_the_rfc(monkeypatch):
    secret = base64.b32encode(b"12345678901234567890").decode()
    for at, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")):
        monkeypatch.setattr(totp.time, "time", lambda: at)
        step = at // 30
        assert totp.code_at(secret, step) == code and totp.verify(secret, code, 0) == step
        assert totp.verify(secret, code, step) is None  # already used
        for offset in (-1, 1) if step > 1 else ():  # step 0 counts as used
            assert totp.verify(secret, totp.code_at(secret, step + offset), 0) == step + offset
        for offset in (-2, 2) if step > 1 else ():
            assert totp.verify(secret, totp.code_at(secret, step + offset), 0) is None
    for junk in ("", "12345", "1234567", "abcdef", "١٢٣٤٥٦", None):
        assert totp.verify(secret, junk, 0) is None
    new = totp.new_secret()
    assert len(base64.b32decode(new)) == 20
    uri = totp.uri(new, "a b@uni.edu")
    assert uri.startswith("otpauth://totp/Casewright:a%20b@uni.edu?") and f"secret={new}" in uri


# --------------------------------------------------------------------------- command line tool

def run_cli(monkeypatch, *argv, password=None):
    if password is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    return admin_cli.main(list(argv))


def printed_secret(capsys):
    return re.search(r"Secret key: ([A-Z2-7]+)", capsys.readouterr().out).group(1)


def test_cli_creates_resets_and_demotes(monkeypatch, capsys, client):
    db.ex("DELETE FROM ai_providers")
    db.ex("UPDATE users SET totp_secret=NULL")
    email = "owner@uni.edu"
    assert run_cli(monkeypatch, "create-admin", "--email", "Owner@Uni.edu", "--name", "Owner", "--password-stdin",
                   password=PASSWORD) == 0
    secret = printed_secret(capsys)
    u = db.q1("SELECT * FROM users WHERE email=?", (email,))
    assert u["role"] == "admin" and secret not in u["totp_secret"]
    assert crypto.decrypt(u["totp_secret"], f"totp:{u['id']}") == secret
    r = client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": current_code(secret)})
    assert r.status_code == 200
    token = client.cookies.get("cw_admin")

    assert run_cli(monkeypatch, "reset-totp", "--email", email) == 0
    assert printed_secret(capsys) != secret and auth.session_for(token, kind="admin") is None

    assert run_cli(monkeypatch, "list-admins") == 0
    out = capsys.readouterr().out
    assert email in out and "two-factor: yes" in out

    assert run_cli(monkeypatch, "demote", "--email", email) == 0
    assert db.q1("SELECT role, totp_secret FROM users WHERE email=?", (email,)) == {"role": "user", "totp_secret": None}
    assert run_cli(monkeypatch, "reset-totp", "--email", email) == 1

    # Promoting an existing account always asks for a new password: someone else may have registered it.
    token = auth.create_session(u["id"])
    new = "Another-long-pass-33"
    monkeypatch.setattr(admin_cli.getpass, "getpass", lambda prompt="": new)
    assert run_cli(monkeypatch, "create-admin", "--email", email) == 0
    assert "password has been replaced" in capsys.readouterr().out
    assert auth.check_credentials(email, new)["role"] == "admin"
    assert not auth.check_credentials(email, PASSWORD) and auth.session_for(token) is None
    assert {"admin.cli.create_admin", "admin.cli.reset_totp", "admin.cli.demote"} <= {
        r["action"] for r in db.q("SELECT action FROM audit_log")}


def test_cli_refuses_bad_input_and_the_wrong_secret(monkeypatch, capsys, make_user):
    make_admin(make_user)
    db.ex("DELETE FROM users WHERE totp_secret IS NOT NULL AND email='owner@uni.edu'")
    assert run_cli(monkeypatch, "create-admin", "--email", "weak@uni.edu", "--password-stdin", password="short") == 1
    assert run_cli(monkeypatch, "create-admin", "--email", "nonsense", "--password-stdin", password=PASSWORD) == 1
    assert not db.q1("SELECT 1 AS x FROM users WHERE email IN ('weak@uni.edu','nonsense')")

    monkeypatch.setattr(config, "SECRET", "another-secret-" + "y" * 30)
    assert run_cli(monkeypatch, "create-admin", "--email", "new@uni.edu", "--password-stdin", password=PASSWORD) == 1
    assert "does not match" in capsys.readouterr().err
    assert not db.q1("SELECT 1 AS x FROM users WHERE email='new@uni.edu'")


def test_cli_needs_a_real_secret_for_a_hosted_database(monkeypatch, capsys):
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://example.invalid/db")
    monkeypatch.setattr(db, "init", lambda: pytest.fail("must refuse before connecting"))
    for secret in (config.DEFAULT_SECRET, "too-short"):
        monkeypatch.setattr(config, "SECRET", secret)
        assert admin_cli.main(["list-admins"]) == 1
        assert "CASEWRIGHT_SECRET" in capsys.readouterr().err


# --------------------------------------------------------------------------- page

def test_page_is_served_and_fits_the_content_security_policy(client):
    r = client.get("/admin")
    assert r.status_code == 200 and re.search(r"/(static/admin/main\.js|assets/\w+\.js)", r.text)
    assert client.get("/static/admin/main.js").status_code == 200
    assert client.get("/static/admin/admin.css").status_code == 200
    html = (FRONTEND / "pages" / "admin.html").read_text()
    script = "".join(p.read_text(encoding="utf-8") for p in (FRONTEND / "admin").glob("*.js"))
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)
    assert not re.search(r"\son[a-z]+\s*=", html) and not re.search(r"\sstyle\s*=", html)
    for text in (html, script, (FRONTEND / "admin" / "admin.css").read_text()):
        assert "javascript:" not in text
        assert not re.search(r"""(src|href)=["']https?:|@import|url\(\s*["']?https?:""", text)
    assert "innerHTML" not in script and "eval(" not in script
    assert "localStorage" not in script and "sessionStorage" not in script


def test_invitation_and_reset_emails(admin_client, make_user, monkeypatch):
    sent = []
    monkeypatch.setattr("backend.core.mailer.send_email", lambda to, subject, text, html=None: sent.append((to, subject, text)) or True)
    reauthed(admin_client)
    inv = admin_client.post("/api/admin/invitations", json={"email": "guest@uni.edu"}).json()
    assert inv["emailed"] and sent[0][0] == "guest@uni.edu" and inv["link"] in sent[0][2]
    assert not admin_client.post("/api/admin/invitations", json={}).json()["emailed"] and len(sent) == 1
    uid = make_user("reset-mail@uni.edu")
    r = admin_client.post(f"/api/admin/users/{uid}/reset-password").json()
    assert r["emailed"] and sent[1][0] == "reset-mail@uni.edu" and r["temporary_password"] in sent[1][2]
    monkeypatch.setattr("backend.core.mailer.send_email", lambda *a, **k: False)
    assert admin_client.post(f"/api/admin/users/{uid}/reset-password").json()["emailed"] is False


def test_email_can_be_switched_off(admin_client, make_user, monkeypatch):
    calls = []
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setattr("backend.core.mailer.httpx.post", lambda *a, **k: calls.append(1) or __import__("httpx").Response(200, json={}))
    reauthed(admin_client)
    assert admin_client.patch("/api/admin/settings", json={"email_enabled": False}).status_code == 200
    inv = admin_client.post("/api/admin/invitations", json={"email": "guest@uni.edu"}).json()
    assert not inv["emailed"] and "switched off" in inv["email_error"] and not calls
    assert admin_client.patch("/api/admin/settings", json={"email_enabled": "no"}).status_code == 400
    assert admin_client.patch("/api/admin/settings", json={"email_enabled": True}).status_code == 200
    assert admin_client.post("/api/admin/invitations", json={"email": "guest@uni.edu"}).json()["emailed"] and calls
