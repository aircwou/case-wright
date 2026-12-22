"""Database layer, migrations, settings, secrets, provider storage and shared helpers."""
import sqlite3
import threading

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from backend.accounts import auth, invites
from backend import config
from backend.core import crypto, db, migrations, settings, usage
from backend.ai_services import provider_store
from backend.web import security

KEY = "sk-test-0123456789abcdefWXYZ"


# --------------------------------------------------------------------------- migrations

def legacy_database(path):
    """A database exactly as the first release created it, with some data."""
    c = sqlite3.connect(path)
    c.executescript(";".join(migrations.statements(migrations.BASELINE, "sqlite")))
    c.execute("INSERT INTO users (id,email,name,password_hash,created_at) VALUES ('u1','old@uni.edu','Old',?,1.5)",
              (auth.hash_password("secret123"),))
    c.execute("INSERT INTO sessions VALUES ('tok','u1',1,9999999999)")
    c.execute("INSERT INTO cases (id,user_id,title,status,created_at,updated_at) VALUES ('c1','u1','Kept','ready',1,2)")
    c.execute("INSERT INTO case_versions (case_id,package_json,created_at) VALUES ('c1','{}',1)")
    c.commit()
    c.close()


def test_migrates_legacy_sqlite_without_losing_data(tmp_path, monkeypatch):
    if db.backend() != "sqlite":
        pytest.skip("SQLite only")
    path = str(tmp_path / "old.db")
    legacy_database(path)
    db.reset_connection()
    monkeypatch.setattr(config, "DB_PATH", path)
    try:
        assert db.q1("SELECT * FROM users WHERE id='u1'")["role"] == "user"
        assert db.q1("SELECT title, notice FROM cases WHERE id='c1'") == {"title": "Kept", "notice": ""}
        assert db.q1("SELECT COUNT(*) n FROM case_versions")["n"] == 1
        assert db.q1("SELECT user_id, kind FROM sessions") == {"user_id": "u1", "kind": "user"}
        assert auth.check_credentials("old@uni.edu", "secret123")
        assert [r["version"] for r in db.q("SELECT version FROM schema_version ORDER BY version")] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
        backups = list(tmp_path.glob("old.db.before-*.bak"))
        assert len(backups) == 1
        b = sqlite3.connect(backups[0])
        assert b.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
        assert "role" not in [r[1] for r in b.execute("PRAGMA table_info(users)")]
        b.close()
        db.reset_connection()
        db.init()  # running again changes nothing and makes no second backup
        assert len(list(tmp_path.glob("old.db.before-*.bak"))) == 1
    finally:
        db.reset_connection()


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    if db.backend() != "sqlite":
        pytest.skip("SQLite only")
    path = str(tmp_path / "old.db")
    legacy_database(path)
    db.reset_connection()
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + [(5, "broken", "CREATE TABLE t (a); NOPE")])
    try:
        with pytest.raises(sqlite3.OperationalError):
            db.init()
        c = sqlite3.connect(path)
        assert "role" not in [r[1] for r in c.execute("PRAGMA table_info(users)")]
        assert c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
        c.close()
    finally:
        db.reset_connection()


# --------------------------------------------------------------------------- database layer

def test_sql_translation():
    sql = "INSERT OR IGNORE INTO t (a,b) VALUES (?, '?%') -- why? 100%"
    assert db.to_postgres(sql, True).startswith("INSERT INTO t (a,b) VALUES (%s, '?%%') -- why? 100%%")
    assert db.to_postgres("SELECT * FROM t WHERE a LIKE 'x%'", False) == "SELECT * FROM t WHERE a LIKE 'x%'"
    assert db.to_postgres("INSERT OR IGNORE INTO t VALUES (?)", True) == "INSERT INTO t VALUES (%s) ON CONFLICT DO NOTHING"


def test_queries_insert_and_ignore():
    ins = "INSERT INTO scan_log (started_at, error) VALUES (?,?)"
    a, b = db.insert(ins, (1.0, "100% ?")), db.insert(ins, (db.now(), ""))
    assert isinstance(a, int) and b > a
    assert db.q1("SELECT error FROM scan_log WHERE id=?", (a,))["error"] == "100% ?"
    assert db.q1("SELECT started_at FROM scan_log WHERE id=?", (b,))["started_at"] > 1_700_000_000
    ev = ("INSERT OR IGNORE INTO events (id,user_id,watchlist_id,url,title,created_at) VALUES (?,?,?,?,?,?)")
    assert db.ex(ev, ("e1", "u", "w", "http://x", "t", 1)) == 1
    assert db.ex(ev, ("e2", "u", "w", "http://x", "t", 1)) == 0
    with pytest.raises(db.IntegrityError):
        db.ex("INSERT INTO events (id,user_id,watchlist_id,url,title,created_at) VALUES ('e1','z','w','u','t',1)")
    db.ex("INSERT INTO notifications (id,user_id,subject,body,read,created_at) VALUES (?,?,?,?,?,?)",
          ("n1", "u", "s", "nul\x00byte", False, 1))
    assert db.q1("SELECT read FROM notifications WHERE id='n1'")["read"] == 0


def test_transactions_commit_rollback_and_nest():
    put = "INSERT INTO settings (key,value,updated_at) VALUES (?,?,0)"
    with pytest.raises(RuntimeError):
        with db.tx():
            db.ex(put, ("_a", "1"))  # db.ex joins the open transaction
            raise RuntimeError
    assert not db.q1("SELECT 1 AS x FROM settings WHERE key='_a'")
    with db.tx(lock="t") as c:
        c.execute(put, ("_b", "1"))
        with pytest.raises(db.IntegrityError):
            with db.tx():  # savepoint: the outer transaction stays usable
                db.ex(put, ("_b", "2"))
        with db.tx() as inner:
            inner.execute(put, ("_c", "3"))
        assert c.execute("SELECT value FROM settings WHERE key='_b'").fetchone()["value"] == "1"
    assert [r["key"] for r in db.q("SELECT key FROM settings WHERE key IN ('_b','_c') ORDER BY key")] == ["_b", "_c"]


def test_locked_transactions_do_not_overshoot_a_limit():
    def attempt():
        with db.tx(lock="quota:z"):
            if usage.count("case", user_id="z") < 3:
                usage.record("case", user_id="z")

    threads = [threading.Thread(target=attempt) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert usage.count("case", user_id="z") == 3


# --------------------------------------------------------------------------- settings and secrets

def test_settings_apply_immediately_and_validate():
    assert settings.get("registration_mode") == "open"  # from CASEWRIGHT_REGISTRATION in conftest
    settings.update({"registration_mode": "domain", "allowed_email_domains": ["@Uni.EDU"]}, "admin")
    assert settings.get("allowed_email_domains") == ["uni.edu"]
    for bad in ({"registration_mode": "x"}, {"limit_cases_per_user_day": -1}, {"_kdf_salt": "x"}):
        with pytest.raises(ValueError):
            settings.update(bad)
    with pytest.raises(ValueError):
        settings.update({"limit_cases_per_user_day": 1, "demo_mode": "maybe"})
    assert settings.get("limit_cases_per_user_day") == 5  # nothing saved when any value is bad
    assert "_kdf_salt" not in settings.all()


def test_demo_mode_precedence(monkeypatch):
    assert settings.demo_mode()  # CASEWRIGHT_DEMO_MODE=1
    settings.update({"demo_mode": "off"})
    assert not settings.demo_mode()
    settings.update({"demo_mode": "auto"})
    monkeypatch.delenv("CASEWRIGHT_DEMO_MODE")
    assert settings.demo_mode()
    p = provider_store.create_provider({"kind": "openrouter", "api_key": KEY, "writing_priority": 0, "model_writing": "m"})
    assert not settings.demo_mode()
    provider_store.delete_provider(p["id"])


def test_encryption_binds_context_and_secret(monkeypatch):
    token = crypto.encrypt("hello", "a")
    assert "hello" not in token and crypto.decrypt(token, "a") == "hello"
    for bad in (lambda: crypto.decrypt(token, "b"), lambda: crypto.decrypt("junk", "a")):
        with pytest.raises(crypto.SecretError):
            bad()
    monkeypatch.setattr(config, "SECRET", "another-secret-" + "y" * 30)
    with pytest.raises(crypto.SecretError):
        crypto.decrypt(token, "a")


def test_production_refuses_weak_secret(monkeypatch):
    for secret in (config.DEFAULT_SECRET, "change-me-to-a-long-random-string", "short"):
        monkeypatch.setattr(config, "SECRET", secret)
        monkeypatch.setenv("CASEWRIGHT_ENV", "development")
        config.check_secret()
        monkeypatch.setenv("CASEWRIGHT_ENV", "production")
        with pytest.raises(config.ConfigError):
            config.check_secret()
    monkeypatch.setattr(config, "SECRET", "z" * 40)
    config.check_secret()
    monkeypatch.setenv("CASEWRIGHT_ENV", "")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(config, "BASE_URL", "http://localhost:8000")
    assert not config.is_production()
    monkeypatch.setattr(config, "BASE_URL", "https://cases.example.edu")
    assert config.is_production()


def test_app_does_not_start_in_production_with_default_secret(monkeypatch):
    from backend import app as appmod
    monkeypatch.setenv("CASEWRIGHT_ENV", "production")
    monkeypatch.setattr(config, "SECRET", config.DEFAULT_SECRET)
    with pytest.raises(config.ConfigError):
        with TestClient(appmod.app):
            pass


# --------------------------------------------------------------------------- providers

def test_provider_keys_are_never_exposed():
    p = provider_store.create_provider({"kind": "groq", "api_key": KEY, "model_screening": "m",
                                        "screening_priority": 0, "base_url": "https://evil.example"})
    assert p["base_url"] == "https://api.groq.com/openai/v1"  # presets cannot be redirected
    assert p["has_key"] and p["key_last4"] == "WXYZ"
    for view in (p, provider_store.get_provider(p["id"]), provider_store.list_providers()):
        assert KEY not in repr(view) and "api_key" not in repr(view)
    assert KEY not in repr(db.q("SELECT * FROM ai_providers"))
    cfg = provider_store.chain("screening")[-1]
    assert cfg.api_key == KEY and cfg.model == "m" and KEY not in repr(cfg)
    assert provider_store.chain("writing") == []
    provider_store.update_provider(p["id"], {"enabled": False})
    assert provider_store.chain("screening") == [] and provider_store.config_for(p["id"]).api_key == KEY
    assert not provider_store.update_provider(p["id"], {"api_key": ""})["has_key"]
    provider_store.delete_provider(p["id"])


def test_changing_a_custom_address_needs_the_key_again():
    with pytest.raises(ValueError):
        provider_store.create_provider({"kind": "custom", "base_url": "http://plain.example/v1"})
    p = provider_store.create_provider({"kind": "custom", "base_url": "https://a.example/v1", "api_key": KEY})
    with pytest.raises(ValueError, match="again"):
        provider_store.update_provider(p["id"], {"base_url": "https://b.example/v1"})
    provider_store.update_provider(p["id"], {"base_url": "https://b.example/v1", "api_key": KEY})
    assert provider_store.config_for(p["id"]).api_key == KEY
    # Editing the stored address behind the app's back makes the key unreadable.
    db.ex("UPDATE ai_providers SET base_url='https://c.example/v1' WHERE id=?", (p["id"],))
    with pytest.raises(crypto.SecretError):
        provider_store.config_for(p["id"])
    provider_store.delete_provider(p["id"])


def test_provider_order():
    ids = [provider_store.create_provider({"kind": k, "api_key": KEY})["id"] for k in ("gemini", "openrouter")]
    provider_store.set_order("writing", [ids[1], ids[0]])
    assert [p.id for p in provider_store.chain("writing")] == [ids[1], ids[0]]
    with pytest.raises(ValueError):
        provider_store.set_order("writing", ["nope"])
    for i in ids:
        provider_store.delete_provider(i)


# --------------------------------------------------------------------------- invitations, sessions, security

def test_invitations_are_single_use_and_hashed():
    inv = invites.create("admin", email="New@Uni.edu")
    assert inv["code"] not in repr(db.q("SELECT * FROM invitations"))
    assert not invites.redeem(inv["code"], "other@uni.edu")
    assert invites.redeem(inv["code"], "new@uni.edu")
    assert not invites.redeem(inv["code"], "new@uni.edu")
    open_code = invites.create("admin", max_uses=2)
    assert invites.redeem(open_code["code"], "a@b.cd")
    assert invites.revoke(open_code["id"]) and not invites.redeem(open_code["code"], "a@b.cd")
    assert all("code" not in i for i in invites.list_invitations())


def test_sessions_and_admin_dependency(make_user):
    app = FastAPI()
    app.get("/a")(lambda admin=Depends(security.require_admin): {"id": admin["id"]})
    app.get("/r")(lambda admin=Depends(security.require_recent_auth): {"ok": True})
    uid, aid = make_user("plain@uni.edu"), make_user("boss@uni.edu", role="admin")
    with TestClient(app) as c:
        assert c.get("/a").status_code == 403
        for cookie in (auth.create_session(aid), auth.create_session(uid, kind="admin")):
            c.cookies.set("cw_admin", cookie)
            assert c.get("/a").status_code == 403
        token = auth.create_session(aid, kind="admin")
        c.cookies.set("cw_admin", token)
        assert c.get("/a").json() == {"id": aid}
        assert c.get("/r").headers["x-reauth-required"] == "1"
        auth.mark_reauth(token)
        assert c.get("/r").status_code == 200
        assert auth.session_for(token) is None  # an admin token is not a user session
        db.ex("UPDATE users SET disabled=1 WHERE id=?", (aid,))
        assert c.get("/a").status_code == 403 and not auth.check_credentials("boss@uni.edu", "x")


def test_rate_limit_and_audit():
    from fastapi import HTTPException
    for _ in range(3):
        security.rate_limit("k", 3, 60)
    with pytest.raises(HTTPException) as e:
        security.rate_limit("k", 3, 60)
    assert e.value.status_code == 429 and int(e.value.headers["Retry-After"]) > 0
    security.audit("test.action", actor={"id": "1", "email": "a@b.cd"}, target="x", detail={"n": 1})
    assert db.q1("SELECT * FROM audit_log")["detail"] == '{"n": 1}'


def test_status(client):
    s = client.get("/api/status").json()
    assert s["demo_mode"] and s["providers"] == [] and s["model"]
