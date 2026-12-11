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

from backend import app as appmod, auth, config, db, pacing, security  # noqa: E402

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
def fresh_rate_limits():
    security.reset_rate_limits()
    pacing._blocked.clear()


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
