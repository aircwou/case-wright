"""Regression tests for security and robustness fixes. R-numbers refer to review findings.
No test leaves this machine."""
import io
import socket
import threading
import time
import tracemalloc
import zipfile

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

from backend.cases import ai, case_store, jobs
from backend import app as appmod, config
from backend.accounts import auth, totp
from backend.core import crypto, db, settings, usage
from backend.sources import fetch, ingest, monitor
from backend.ai_services import provider_store, providers
from backend.web import security
from backend.ai_services.providers import openai_compat
from backend.routes import accounts, cases as case_routes

TEXT = "A retailer must decide how to respond to falling loyalty. " * 10


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    db.init()
    monkeypatch.setattr(jobs, "submit", lambda cid: db.ex("UPDATE cases SET status='queued' WHERE id=?", (cid,)))
    yield
    for table in ("usage", "settings", "cases", "case_versions", "watchlists", "events", "ai_providers"):
        where = "key NOT LIKE ?" if table == "settings" else "1=1"
        db.ex(f"DELETE FROM {table} WHERE {where}", ("^_%",) if table == "settings" else ())


def signed_in(make_user, email=None, **kw):
    uid = make_user(email or f"{db.new_id()}@uni.edu", **kw)
    c = TestClient(appmod.app)
    c.cookies.set("cw_session", auth.create_session(uid))
    return c, uid


def add_case(uid, status="ready", package=None, share=None):
    cid, t = db.new_id(), db.now()
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_text,package_json,share_token,created_at,
             updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (cid, uid, "T", status, "text", TEXT, db.dumps(package or {"narrative": {"opening": "o"}}), share, t, t))
    return cid


def add_watch(uid, **kw):
    wid = db.new_id()
    db.ex("""INSERT INTO watchlists (id,user_id,name,industries,keywords,regions,feeds,min_score,active,last_scan,
             created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
          (wid, uid, "W", '["Retail"]', "[]", "[]", "[]", 50, 1, kw.get("last_scan"), db.now()))
    return db.q1("SELECT * FROM watchlists WHERE id=?", (wid,))


def peak_memory(fn):
    tracemalloc.start()
    try:
        result = fn()
        return result, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


# --------------------------------------------------------------------------- R1: web pages

@pytest.mark.parametrize("page", [
    "<html><body>" + ("<li>" + "a" * 40) * 20_000,             # unclosed tags nest
    "<html><body><article>" + "<div><p>" * 20_000 + "word " * 20_000,
    "<td>" * 100_000,
])
def test_nested_pages_use_little_memory(page):
    (_, text), peak = peak_memory(lambda: ingest.html_to_text(page))
    assert len(text) <= 2 * ingest.MAX_CHARS
    assert peak < 20_000_000, peak


@pytest.mark.parametrize("page", [
    "<a" + " a" * 1_000_000 + ">",
    "<a " * 700_000,
    '<a b="' * 300_000,
    "<a" + ' x="y"' * 300_000,
])
def test_enormous_tags_are_not_parsed(page):
    _, peak = peak_memory(lambda: ingest.html_to_text(page))
    assert peak < 20_000_000, peak


def test_page_text_is_still_read_correctly():
    long = "The retailer must decide whether to start a paid membership. "
    page = f"""<html><head><title>Tab title</title><meta property="og:title" content="Real title"></head><body>
      <nav><p>{"menu " * 20}</p></nav><div><p>{"outside " * 20}</p></div>
      <article><header><p>{"byline " * 20}</p></header><h2>Background:</h2>
      <p>{long}<b>Margins</b> fell &amp; costs rose.</p><script>var x = "{"code " * 20}"</script>
      <ul><li><p>{long}Again.</p></li></ul><img src="data:{"A" * 60_000}"><p>{long}After the picture.</p>
      <p>tiny</p></article></body></html>"""
    title, text = ingest.html_to_text(page)
    assert title == "Real title"
    assert text.split("\n\n") == ["Background:", f"{long}Margins fell & costs rose.", f"{long}Again.",
                                  f"{long}After the picture."]
    assert ingest.html_to_text("<title>T</title><body><div>Just a div</div></body>") == ("T", "Just a div")


# --------------------------------------------------------------------------- R3: Word files

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def docx_with(body: str, name="word/document.xml") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   f'officeDocument" Target="{name}"/></Relationships>')
        z.writestr(name, f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


@pytest.mark.parametrize("name", ["word/document.xml", "word/document.png"])
@pytest.mark.parametrize("body", ["<w:p/>" * 3_000_000, "<w:p><w:r><w:t></w:t></w:r></w:p>" * 100_000,
                                  "<w:p w:x='" + "y" * 20_000_000 + "'/>"])
def test_word_files_are_bounded_whatever_the_part_is_called(name, body):
    data = docx_with(body, name)
    assert len(data) < 200_000

    def read():
        with pytest.raises(ingest.IngestError, match="too large"):
            ingest.from_docx(data)

    _, peak = peak_memory(read)
    assert peak < 40_000_000, peak


def test_long_word_file_stops_at_the_text_limit():
    body = "<w:p><w:r><w:t>" + "word " * 20 + "</w:t></w:r></w:p>"
    text, peak = peak_memory(lambda: ingest.from_docx(docx_with(body * 20_000)))
    assert len(text) == ingest.MAX_CHARS and peak < 20_000_000


def test_word_text_tables_and_hostile_xml():
    p = lambda t: f"<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr><w:r><w:t>{t}</w:t></w:r></w:p>"
    body = (p("First") + "<w:tbl><w:tr><w:tc>" + p("Revenue") + "</w:tc><w:tc>" + p("42") + "</w:tc></w:tr></w:tbl>"
            + "<w:p><w:ins><w:r><w:t>Added</w:t><w:tab/><w:t>text</w:t></w:r></w:ins>"
              "<w:del><w:r><w:delText>gone</w:delText></w:r></w:del></w:p>")
    assert ingest.from_docx(docx_with(body)) == "First\n\nAdded text\n\nRevenue | 42"
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w") as z:
        z.writestr("word/document.xml", '<!DOCTYPE d [<!ENTITY a "aaaa">]><d>&a;</d>')
    with pytest.raises(ingest.IngestError):
        ingest.from_docx(bomb.getvalue())
    many = io.BytesIO()
    with zipfile.ZipFile(many, "w") as z:
        for n in range(ingest.MAX_DOCX_PARTS + 1):
            z.writestr(f"p{n}", "")
    with pytest.raises(ingest.IngestError, match="too large"):
        ingest.from_docx(many.getvalue())


# --------------------------------------------------------------------------- R2: control characters

VARIANTS = ["adm\x00in@x.org", "\x00admin@x.org", "admin@x.org\x00", "adm\x01in@x.org", "admin​@x.org",
            "adm\ud800in@x.org"]


def old_postgres_args(monkeypatch):
    """The database layer as it was on PostgreSQL: NULs silently removed before the lookup."""
    monkeypatch.setattr(db, "_args", lambda args, pg: tuple(
        a.replace("\x00", "") if isinstance(a, str) else a for a in args))


def post_raw(client, path, body):
    import json
    return client.post(path, content=json.dumps(body), headers={"Content-Type": "application/json"})


def test_control_characters_never_reach_a_login_lookup(client, make_user, monkeypatch):
    uid = make_user("admin@x.org", role="admin")
    secret = totp.new_secret()
    db.ex("UPDATE users SET totp_secret=? WHERE id=?", (crypto.encrypt(secret, f"totp:{uid}"), uid))
    old_postgres_args(monkeypatch)
    for email in VARIANTS:
        security.reset_rate_limits()
        assert auth.check_credentials(email, PASSWORD) is None
        r = post_raw(client, "/api/auth/login", {"email": email, "password": PASSWORD})
        # a lone surrogate is already refused by input validation (422)
        assert r.status_code in (400, 422) and "set-cookie" not in r.headers, repr(email)
        code = totp.code_at(secret, int(time.time() // 30))
        r = post_raw(client, "/api/admin/login", {"email": email, "password": PASSWORD, "code": code})
        assert r.status_code in (400, 401) and "set-cookie" not in r.headers, repr(email)
        r = post_raw(client, "/api/auth/register", {"name": "n", "email": email, "password": "Violet-lantern-42"})
        assert r.status_code in (400, 422), repr(email)
    db.ex("DELETE FROM users WHERE id=?", (uid,))


def test_the_database_layer_never_removes_characters():
    for pg in (True, False):
        (value,) = db._args(("a\ud800b",), pg)
        assert value == "a�b"
    assert db._args(("a\x00b",), True) == ("a�b",)
    assert db._args(("a\x00b",), False) == ("a\x00b",)
    assert ingest.from_txt(b"clean\x00 text\x01") == "clean text"


# --------------------------------------------------------------------------- R4: slow work

def test_slow_work_is_limited_and_health_still_answers(make_user, monkeypatch):
    release, entered = threading.Event(), threading.Semaphore(0)

    def slow(*a, **k):
        entered.release()
        release.wait(20)
        return {"kind": "text", "title": "", "ref": "", "text": TEXT, "chars": len(TEXT)}

    monkeypatch.setattr(ingest, "read_source", slow)
    signed = [signed_in(make_user) for _ in range(security.SLOTS_TOTAL + 1)]
    read = lambda c: c.post("/api/sources/read", data={"kind": "text", "text": TEXT, "analyze": "false"})
    results = []
    threads = [threading.Thread(target=lambda c=c: results.append(read(c).status_code))
               for c, _ in signed[:security.SLOTS_TOTAL]]
    try:
        for t in threads:
            t.start()
        for _ in threads:
            assert entered.acquire(timeout=10)
        first, uid = signed[0]
        mine = read(first)
        assert mine.status_code == 429 and mine.headers["retry-after"]
        other, other_id = signed[-1]
        assert read(other).status_code == 503
        wid = add_watch(other_id)["id"]
        assert other.post(f"/api/watchlists/{wid}/scan").status_code == 503
        assert usage.count("source_read", user_id=other_id) == 0 and usage.count("scan") == 0
        assert other.get("/health").json() == {"ok": True}
    finally:
        release.set()
        for t in threads:
            t.join(10)
    assert results == [200] * security.SLOTS_TOTAL
    assert read(signed[-1][0]).status_code == 200  # slots are given back
    import inspect
    assert inspect.iscoroutinefunction(appmod.health)


# --------------------------------------------------------------------------- R5: storage

def versions(cid):
    return db.q("SELECT id, note FROM case_versions WHERE case_id=? ORDER BY id", (cid,))


def test_versions_are_pruned_and_saves_limited(make_user, monkeypatch):
    c, uid = signed_in(make_user)
    cid = add_case(uid)
    for n in range(case_store.MAX_VERSIONS + 5):
        assert c.put(f"/api/cases/{cid}", json={"package": {"n": n}, "note": f"v{n}"}).status_code == 200
    kept = [v["note"] for v in versions(cid)]
    assert len(kept) == case_store.MAX_VERSIONS and kept[0] == "v0" and kept[-1] == "v24" and "v1" not in kept
    assert c.post(f"/api/cases/{cid}/versions/{versions(cid)[0]['id']}/restore").status_code == 200
    assert len(versions(cid)) == case_store.MAX_VERSIONS
    monkeypatch.setattr(case_routes, "SAVES_PER_10_MINUTES", 2)
    security.reset_rate_limits()
    codes = [c.put(f"/api/cases/{cid}", json={"package": {}}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert c.post(f"/api/cases/{cid}/versions/{versions(cid)[-1]['id']}/restore").status_code == 429


def test_storage_per_user_is_capped(make_user, monkeypatch):
    c, uid = signed_in(make_user)
    a, b = add_case(uid), add_case(uid)
    monkeypatch.setattr(case_store, "MAX_STORED_CHARS", 10_000)
    save = lambda cid, size: c.put(f"/api/cases/{cid}", json={"package": {"x": "y" * size}})
    for cid in (a, b, a, b, a, b):
        assert save(cid, 2_000).status_code == 200
        assert case_store.stored_chars(uid) <= 10_000
    assert versions(a) and versions(b)
    before = case_store.stored_chars(uid), db.q1("SELECT package_json FROM cases WHERE id=?", (a,))
    assert save(a, 20_000).status_code == 413
    assert (case_store.stored_chars(uid), db.q1("SELECT package_json FROM cases WHERE id=?", (a,))) == before


def test_large_cases_are_not_sent_for_revision(make_user, monkeypatch):
    c, uid = signed_in(make_user)
    cid = add_case(uid, package={"narrative": {"opening": "o" * 500}})
    monkeypatch.setattr(case_routes, "MAX_REFINE_CHARS", 100)
    r = c.post(f"/api/cases/{cid}/refine", json={"part": "narrative", "instruction": "shorter"})
    assert r.status_code == 400 and "too large" in r.json()["detail"] and usage.count("refine") == 0


# --------------------------------------------------------------------------- R6: disabled users

def test_disabled_users_are_not_scanned_shared_or_written_for(make_user, monkeypatch):
    c, uid = signed_in(make_user)
    watch = add_watch(uid)
    add_case(uid, share="share-token-r6")
    queued = add_case(uid, status="queued")
    assert c.get("/api/shared/share-token-r6").status_code == 200
    db.ex("UPDATE users SET disabled=1 WHERE id=?", (uid,))
    fetched = []
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: fetched.append(urls) or [])
    assert monitor.scan_all()["flagged"] == 0 and monitor.scan_watchlist(watch) == [] and not fetched
    assert c.get("/api/shared/share-token-r6").status_code == 404
    written = []
    monkeypatch.setattr(jobs, "_write", lambda *a: written.append(a))
    jobs.run_case(queued)
    row = db.q1("SELECT status, error FROM cases WHERE id=?", (queued,))
    assert not written and row == {"status": "failed", "error": jobs.DISABLED_MESSAGE}
    db.ex("UPDATE users SET disabled=0 WHERE id=?", (uid,))
    assert c.get("/api/shared/share-token-r6").status_code == 200


def test_disabling_during_writing_stops_the_case(make_user, monkeypatch):
    _, uid = signed_in(make_user)
    cid = add_case(uid, status="queued")
    reached = []

    def package(source, ctx, on_stage):
        on_stage("analysis", "A", 10)
        db.ex("UPDATE users SET disabled=1 WHERE id=?", (uid,))
        on_stage("blueprint", "B", 20)
        reached.append(1)

    monkeypatch.setattr(jobs.demo, "package", package)
    monkeypatch.setattr(settings, "demo_mode", lambda: True)
    jobs.run_case(cid)
    assert not reached and db.q1("SELECT status FROM cases WHERE id=?", (cid,))["status"] == "failed"


# --------------------------------------------------------------------------- R7: lock-out

def admin_with_totp(make_user):
    email = f"{db.new_id()}@uni.edu"
    uid = make_user(email, role="admin")
    secret = totp.new_secret()
    db.ex("UPDATE users SET totp_secret=? WHERE id=?", (crypto.encrypt(secret, f"totp:{uid}"), uid))
    return email, lambda: totp.code_at(secret, int(time.time() // 30))


def from_address(n):
    return {"X-Forwarded-For": f"203.0.{n // 250}.{n % 250}"}


def test_strangers_cannot_lock_the_administrator_out(client, make_user, monkeypatch):
    monkeypatch.setenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", "1")
    email, code = admin_with_totp(make_user)
    bad = {"email": email, "password": "wrong-password", "code": "000000"}
    for n in range(40):
        codes = [client.post("/api/admin/login", json=bad, headers=from_address(n)).status_code for _ in range(9)]
        assert codes == [401] * 8 + [429]  # each address is still limited
    r = client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": code()},
                    headers=from_address(999))
    assert r.status_code == 200


def test_code_guessing_with_a_known_password_is_limited_for_the_account(client, make_user, monkeypatch):
    monkeypatch.setenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", "1")
    email, code = admin_with_totp(make_user)
    right = code()
    body = {"email": email, "password": PASSWORD, "code": "000000" if right != "000000" else "111111"}
    for n in range(8):
        assert client.post("/api/admin/login", json=body, headers=from_address(n)).status_code == 401
    r = client.post("/api/admin/login", json={**body, "code": code()}, headers=from_address(50))
    assert r.status_code == 401 and r.json() == {"detail": "Sign-in failed."}  # does not confirm the password


def test_a_known_address_is_not_locked_out_of_a_user_account(client, make_user, monkeypatch):
    monkeypatch.setenv("CASEWRIGHT_TRUSTED_PROXY_HOPS", "1")
    make_user("known@uni.edu")
    good = {"email": "known@uni.edu", "password": PASSWORD}
    assert client.post("/api/auth/login", json=good, headers=from_address(1)).status_code == 200
    bad = {**good, "password": "wrong-password"}
    codes = [client.post("/api/auth/login", json=bad, headers=from_address(10 + n // 8)).status_code
             for n in range(accounts.ACCOUNT_FAILURES + 5)]
    assert codes.count(400) == accounts.ACCOUNT_FAILURES and codes[-1] == 429
    assert client.post("/api/auth/login", json=good, headers=from_address(999)).status_code == 429
    assert client.post("/api/auth/login", json=good, headers=from_address(1)).status_code == 200


# --------------------------------------------------------------------------- R8: domain registration

def test_domain_registration_is_off_unless_switched_on(client, make_user, monkeypatch):
    monkeypatch.delenv("CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION", raising=False)
    settings.update({"registration_mode": "domain", "allowed_email_domains": ["uni.edu"]})
    body = {"name": "n", "email": "nobody-at-all@uni.edu", "password": "Violet-lantern-42"}
    assert client.get("/api/status").json()["registration"] == "invite"
    assert client.post("/api/auth/register", json=body).status_code == 400
    monkeypatch.setenv("CASEWRIGHT_REGISTRATION", "domain")
    db.ex("DELETE FROM settings WHERE key='registration_mode'")
    assert settings.get("registration_mode") == "invite"
    uid = make_user(f"{db.new_id()}@uni.edu", role="admin")
    token = auth.create_session(uid, kind="admin")
    auth.mark_reauth(token)
    client.cookies.set("cw_admin", token)
    assert client.get("/api/admin/settings").json()["domain_registration_allowed"] is False
    r = client.patch("/api/admin/settings", json={"registration_mode": "domain"})
    assert r.status_code == 400 and "CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION" in r.json()["detail"]
    monkeypatch.setenv("CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION", "1")
    assert client.patch("/api/admin/settings", json={"registration_mode": "domain"}).status_code == 200
    assert client.post("/api/auth/register", json=body).status_code == 200
    db.ex("DELETE FROM users WHERE id=?", (uid,))


# --------------------------------------------------------------------------- R9: custom AI address

def test_custom_ai_address_is_checked_when_connecting(monkeypatch):
    answers = []

    def rebinding(host, port, *a, **k):
        answers.append("8.8.8.8" if not answers else "127.0.0.1")  # public when checked, then local
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (answers[-1], port))]

    monkeypatch.setattr(socket, "getaddrinfo", rebinding)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("must not connect"))
    monkeypatch.setattr(openai_compat, "transport", None)
    cfg = provider_store.ProviderConfig(id="p", name="Mine", kind="custom", base_url="https://rebind.test/v1",
                                        model="m", api_key="sk-test-123456", max_input_chars=None,
                                        max_output_tokens=None)
    with pytest.raises(providers.ProviderError) as e:
        providers.get_adapter(cfg).complete_json("s", "u", {"type": "object"})
    assert e.value.kind == "config" and "private" in str(e.value) and answers == ["8.8.8.8", "127.0.0.1"]


def test_guarded_transport_still_reaches_a_public_service(monkeypatch):
    """127.0.0.1 stands in for a public address."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import httpx

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(fetch, "_is_public", lambda a: a == "127.0.0.1")
    try:
        with httpx.Client(transport=fetch.GuardedTransport(10)) as c:
            assert c.post(f"http://127.0.0.1:{server.server_address[1]}/x", json={}).text == "ok"
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------- R10, R12: administrator actions

def test_every_invitation_expires(admin_client):
    auth.mark_reauth(admin_client.admin_token)
    assert admin_client.post("/api/admin/invitations", json={"expires_days": None}).status_code == 400
    assert admin_client.post("/api/admin/invitations", json={}).json()["expires_at"]


def test_cookies_are_secure_in_production(client, make_user, monkeypatch):
    make_user("secure@uni.edu")
    monkeypatch.setenv("CASEWRIGHT_ENV", "production")
    r = client.post("/api/auth/login", json={"email": "secure@uni.edu", "password": PASSWORD})
    assert "secure" in r.headers["set-cookie"].lower()
    email, code = admin_with_totp(make_user)
    r = client.post("/api/admin/login", json={"email": email, "password": PASSWORD, "code": code()})
    assert "secure" in r.headers["set-cookie"].lower()


def test_published_secret_cannot_encrypt_a_key_behind_a_proxy(admin_client, monkeypatch):
    auth.mark_reauth(admin_client.admin_token)
    monkeypatch.setattr(config, "SECRET", config.DEFAULT_SECRET)
    body = {"kind": "openrouter", "api_key": "sk-test-123456", "model_writing": "m"}
    for headers in ({"Host": "cases.uni.edu"}, {"Host": "localhost:8000", "X-Forwarded-For": "203.0.113.9"}):
        r = admin_client.post("/api/admin/providers", json=body, headers=headers)
        assert r.status_code == 400 and "CASEWRIGHT_SECRET" in r.json()["detail"], headers
    assert provider_store.list_providers() == []
    r = admin_client.post("/api/admin/providers", json=body, headers={"Host": "localhost:8000"})
    assert r.status_code == 200
    r = admin_client.patch(f"/api/admin/providers/{r.json()['id']}", json={"api_key": "sk-test-654321"},
                           headers={"Host": "cases.uni.edu"})
    assert r.status_code == 400


# --------------------------------------------------------------------------- R11: lone surrogates

@pytest.mark.parametrize("path,body", [
    ("/api/auth/login", '{"email":"\\ud800","password":1}'),
    ("/api/auth/login", '{"email":"\\ud800","password":"x"}'),
    ("/api/auth/register", '{"name":"\\ud800","email":"sur@uni.edu","password":"Violet-lantern-42"}'),
    ("/api/auth/register", '{"name":"n","email":"s2@uni.edu","password":"Violet-lantern-42","invite_code":"\\ud800"}'),
    ("/api/auth/register", '{"\\ud800":1}'),
])
def test_lone_surrogates_do_not_cause_server_errors(client, path, body):
    r = client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert r.status_code < 500, r.text


def test_validation_errors_do_not_echo_input(client):
    r = client.post("/api/auth/login", json={"email": "a@b.cd", "password": "hunter2-secret" * 20})
    assert r.status_code == 422 and "hunter2" not in r.text
    assert r.json()["detail"][0]["loc"][-1] == "password" and r.json()["detail"][0]["msg"]


# --------------------------------------------------------------------------- R13: anonymous uploads

def test_anonymous_upload_is_refused_before_it_is_read():
    import asyncio
    for cookie in (None, b"cw_session=made-up"):
        sent = []

        async def receive():
            raise AssertionError("the body must not be read")

        async def send(message):
            sent.append(message)

        headers = [(b"host", b"testserver"), (b"content-type", b"multipart/form-data; boundary=b")]
        if cookie:
            headers.append((b"cookie", cookie))
        scope = {"type": "http", "method": "POST", "path": "/api/sources/read", "query_string": b"",
                 "headers": headers, "client": ("127.0.0.1", 1), "scheme": "http", "server": ("testserver", 80)}
        db.init()
        asyncio.run(appmod.app(scope, receive, send))
        assert sent[0]["status"] == 401


# --------------------------------------------------------------------------- R15, R16

def test_source_reads_have_a_service_wide_limit(make_user):
    settings.update({"limit_source_reads_global_day": 1})
    read = lambda c: c.post("/api/sources/read", data={"kind": "text", "text": TEXT, "analyze": "false"})
    assert read(signed_in(make_user)[0]).status_code == 200
    r = read(signed_in(make_user)[0])
    assert r.status_code == 429 and "service-wide" in r.json()["detail"]


def test_ipv6_addresses_are_limited_by_network(monkeypatch):
    from starlette.requests import Request
    key = lambda a: security.ip_key(Request({"type": "http", "client": (a, 1), "headers": []}))
    assert key("2001:db8:1:2::1") == key("2001:db8:1:2:ffff::9") != key("2001:db8:1:3::1")
    assert key("::ffff:203.0.113.5") == key("203.0.113.5") == "203.0.113.5"
    assert key("testclient") == "testclient"
    assert key("::1") == "::/64"


def test_inventing_keys_does_not_forget_a_busy_one(monkeypatch):
    monkeypatch.setattr(security, "_MAX_KEYS", 50)
    for _ in range(3):
        security.rate_limit("victim", 3, 60)
    for n in range(500):
        security.rate_limit(f"junk{n}", 3, 60)
    assert len(security._hits) <= 50
    with pytest.raises(Exception, match="429"):
        security.rate_limit("victim", 3, 60)


# --------------------------------------------------------------------------- R18: scan time limits

def test_slow_feeds_are_cut_off(monkeypatch):
    clock = [1000.0]
    asked = []

    def slow(url, **kw):
        asked.append(kw["timeout"])
        clock[0] += 50
        return fetch.FetchResult(url=url, status=200, content=b"<rss/>")

    monkeypatch.setattr(monitor.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(fetch, "safe_fetch", slow)
    with monitor._time_limit(120):
        monitor.fetch_items([f"https://feed.example/{n}" for n in range(12)])
    assert asked == [20, 20, pytest.approx(20 / 3)]


def test_one_user_cannot_use_up_the_scheduled_scan(make_user, monkeypatch):
    slow_user, other = make_user(f"{db.new_id()}@uni.edu"), make_user(f"{db.new_id()}@uni.edu")
    for _ in range(6):
        add_watch(slow_user, last_scan=1)
    add_watch(other, last_scan=2)
    clock = [1000.0]
    scanned = []

    def scan(w):
        scanned.append(w["user_id"])
        clock[0] += monitor.WATCHLIST_SECONDS
        return []

    monkeypatch.setattr(monitor.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(monitor, "scan_watchlist", scan)
    monitor.scan_all()
    assert scanned.count(slow_user) == 3 and scanned.count(other) == 1


# --------------------------------------------------------------------------- QA: repeated item index

def test_a_repeated_item_index_is_counted_once(make_user, monkeypatch):
    uid = make_user(f"{db.new_id()}@uni.edu")
    watch = add_watch(uid)
    item = {"url": "https://news.example/one", "title": "One", "summary": "", "source": "", "published": ""}
    verdict = {"index": 0, "score": 90, "rationale": "r", "dilemma": "d", "industry": "Retail"}
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: [item])
    monkeypatch.setattr(settings, "demo_mode", lambda: False)
    monkeypatch.setattr(ai, "screen_events", lambda *a: [verdict, dict(verdict)])
    digests = []
    monkeypatch.setattr(monitor, "send_digest", lambda user, w, flagged: digests.append(flagged))
    assert len(monitor.scan_watchlist(watch)) == 1
    assert len(digests[0]) == 1 and db.q1("SELECT COUNT(*) n FROM events WHERE user_id=?", (uid,))["n"] == 1
