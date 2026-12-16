"""Shared test setup. Each test module gets its own empty database.

Settings are forced here, before anything imports the app, so no test can reach a real database,
AI service or mail server. Set TEST_DATABASE_URL to run the whole suite against PostgreSQL
(each module then uses its own temporary schema, dropped afterwards).
"""
import os
import tempfile
import uuid

TMP = tempfile.mkdtemp(prefix="casewright-test-")
os.environ.update({
    "CASEWRIGHT_DB": os.path.join(TMP, "test.db"),
    "CASEWRIGHT_UPLOADS": os.path.join(TMP, "uploads"),
    "CASEWRIGHT_DEMO_MODE": "1",
    "CASEWRIGHT_ENV": "development",
    "CASEWRIGHT_SECRET": "test-secret-" + "x" * 40,
    "CASEWRIGHT_BASE_URL": "http://localhost:8000",
    "CASEWRIGHT_REGISTRATION": "open",
    "DATABASE_URL": "",
    "ANTHROPIC_API_KEY": "",
    "ANTHROPIC_AUTH_TOKEN": "",
    "SMTP_HOST": "",
    "RESEND_API_KEY": "",
    "EMAIL_FROM": "",
    "CRON_TOKEN": "",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as appmod, config  # noqa: E402
from backend.accounts import auth
from backend.core import db
from backend.ai_services import pacing, free_limits
from backend.web import security

appmod.app.state.no_scheduler = True
PASSWORD = "Correct-horse-9-battery"


@pytest.fixture(scope="module", autouse=True)
def module_database():
    """A fresh database for each test module."""
    old = (config.DB_PATH, config.DATABASE_URL)
    schema = f"cwtest_{uuid.uuid4().hex[:12]}"
    pg = os.environ.get("TEST_DATABASE_URL", "")
    if pg:
        import psycopg
        with psycopg.connect(pg, autocommit=True) as c:
            c.execute(f"CREATE SCHEMA {schema}")
        config.DATABASE_URL = pg + ("&" if "?" in pg else "?") + f"options=-csearch_path%3D{schema}"
    else:
        config.DB_PATH = os.path.join(tempfile.mkdtemp(dir=TMP), "test.db")
    db.reset_connection()
    security.reset_rate_limits()
    yield
    db.reset_connection()
    config.DB_PATH, config.DATABASE_URL = old
    if pg:
        with psycopg.connect(pg, autocommit=True) as c:
            c.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture(autouse=True)
def no_auto_arena_draft(monkeypatch):
    """A drafted game plan is one more AI call per case: only the Case Arena tests ask for it."""
    monkeypatch.setattr(config, "ARENA_AUTO_DRAFT", False)


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    security.reset_rate_limits()
    pacing._blocked.clear()
    free_limits._recent.clear()
    free_limits._last_used.clear()


@pytest.fixture
def make_user():
    """make_user("a@uni.edu", role="user") -> user id, inserted directly (no HTTP)."""
    def make(email: str, password: str = PASSWORD, role: str = "user", name: str = "Prof. Example") -> str:
        uid = db.new_id()
        db.ex("INSERT INTO users (id,email,name,password_hash,created_at,role) VALUES (?,?,?,?,?,?)",
              (uid, email, name, auth.hash_password(password), db.now(), role))
        return uid
    return make


@pytest.fixture
def client():
    with TestClient(appmod.app) as c:
        yield c


@pytest.fixture
def user_client(client, make_user):
    """A client signed in as a new ordinary user (client.user_id)."""
    client.user_id = make_user(f"{db.new_id()}@uni.edu")
    client.cookies.set("cw_session", auth.create_session(client.user_id))
    return client


@pytest.fixture
def admin_client(client, make_user):
    """A client holding an admin session (client.user_id); it has not re-entered the password."""
    client.user_id = make_user(f"{db.new_id()}@uni.edu", role="admin")
    client.cookies.set("cw_session", auth.create_session(client.user_id))
    client.cookies.set("cw_admin", auth.create_session(client.user_id, kind="admin"))
    client.admin_token = client.cookies.get("cw_admin")
    return client


# --------------------------------------------------------------------------- Case Arena tests

import time  # noqa: E402

ARENA_SOURCE = ("A major Indian retail company is struggling with declining customer loyalty despite expanding its digital "
                "presence. Over three years it doubled app downloads and grew online orders by 64 percent, yet its 90-day "
                "repeat purchase rate fell for six straight quarters. Quick-commerce rivals promise ten-minute delivery. "
                "The chief customer officer must recommend a new loyalty strategy to the board within three weeks: "
                "deeper discounts, a paid membership, or investment in the in-store experience. ") * 2


def fake_from_schema(schema):
    """Schema-shaped fake answer (handles enums), like a structured-output response."""
    t = schema.get("type")
    if "enum" in schema:
        return schema["enum"][0]
    if t == "object":
        return {k: fake_from_schema(v) for k, v in schema["properties"].items()}
    if t == "array":
        return [fake_from_schema(schema["items"]) for _ in range(2)]
    if t == "integer":
        return 1
    if t == "number":
        return 1.0
    if t == "boolean":
        return True
    return "text"


def assert_strict_schema(s):
    """Structured-output rules: every object closed and fully required."""
    if s.get("type") == "object":
        assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"]), s
        for v in s["properties"].values():
            assert_strict_schema(v)
    if s.get("type") == "array":
        assert_strict_schema(s["items"])


def wait_for(fn, timeout=30, every=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("timed out waiting")


def _generous():
    from backend.core import settings
    settings.update({k: 100000 for k in settings.SPEC if k.startswith("limit_")} | {"demo_mode": "on"})


@pytest.fixture(scope="module")
def app_client():
    """A signed-in professor with one ready demo case: (client, case_id)."""
    with TestClient(appmod.app) as c:
        _generous()
        uid = db.new_id()
        db.ex("INSERT INTO users (id,email,name,password_hash,created_at,role) VALUES (?,?,?,?,?,?)",
              (uid, f"{uid}@uni.edu", "Prof. Feature", auth.hash_password(PASSWORD), db.now(), "user"))
        c.cookies.set("cw_session", auth.create_session(uid))
        config.ARENA_AUTO_DRAFT = True   # this case gets its drafted game, as every case does in production
        try:
            cid = c.post("/api/cases", json={"source_kind": "text", "source_text": ARENA_SOURCE, "context": {}}).json()["id"]
            wait_for(lambda: c.get(f"/api/cases/{cid}").json()["status"] == "ready")
            wait_for(lambda: c.get(f"/api/cases/{cid}/arena").json())
        finally:
            config.ARENA_AUTO_DRAFT = False
        yield c, cid


@pytest.fixture
def other_client():
    """A second, unrelated professor (for access-control tests)."""
    with TestClient(appmod.app) as c:
        uid = db.new_id()
        db.ex("INSERT INTO users (id,email,name,password_hash,created_at,role) VALUES (?,?,?,?,?,?)",
              (uid, f"{uid}@uni.edu", "Other", auth.hash_password(PASSWORD), db.now(), "user"))
        c.cookies.set("cw_session", auth.create_session(uid))
        yield c
