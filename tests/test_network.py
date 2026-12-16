"""Network safety: safe fetch, input limits, source reading and the news feeds.
No test leaves this machine: names are resolved by a fake and pages come from a local server."""
import gzip
import io
import socket
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import config
from backend.core import db
from backend.sources import fetch, ingest, monitor
from backend.web import limits
from backend.ai_services import llm

ARTICLE = ("<html><head><title>Retail story</title></head><body><article><p>"
           + "The retailer must decide whether to start a paid membership this year. " * 12
           + "</p></article></body></html>").encode()


# --------------------------------------------------------------------------- address checks

@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/", "http://10.0.0.5/", "http://192.168.1.1/", "http://172.16.3.4/",
    "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/", "http://100.100.100.200/",
    "http://0.0.0.0/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://[fe80::1]/", "http://[fd00::1]/",
    "http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::]/", "http://224.0.0.1/", "http://168.63.129.16/",
    "http://2130706433/", "http://127.1/",
])
def test_private_addresses_are_refused(url):
    with pytest.raises(fetch.FetchError, match="private"):
        fetch.check_url(url)
    with pytest.raises(fetch.FetchError, match="private"):
        fetch.safe_fetch(url, timeout=2)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "gopher://x", "http://", "nonsense",
                                 "http://user:pw@8.8.8.8/", "http://8.8.8.8:99999/"])
def test_bad_addresses_are_refused(url):
    with pytest.raises(fetch.FetchError):
        fetch.check_url(url)


def test_check_url_accepts_public_and_can_require_https():
    assert fetch.check_url("https://8.8.8.8/v1", require_https=True) == "https://8.8.8.8/v1"
    with pytest.raises(fetch.FetchError):
        fetch.check_url("http://8.8.8.8/", require_https=True)


def test_one_private_answer_refuses_the_name(monkeypatch):
    answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 80)) for a in ("8.8.8.8", "10.0.0.1")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: answers)
    with pytest.raises(fetch.FetchError, match="private"):
        fetch.check_url("http://mixed.test/")


# --------------------------------------------------------------------------- fetching from a local server

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, status, body=b"", **headers):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/article":
            self.reply(200, ARTICLE, Content_Type="text/html; charset=utf-8", X_Host=self.headers["Host"])
        elif path == "/gzip":
            self.reply(200, gzip.compress(ARTICLE), Content_Encoding="gzip")
        elif path == "/bomb":
            self.reply(200, gzip.compress(b"0" * 5_000_000), Content_Encoding="gzip")
        elif path == "/big":
            self.reply(200, b"x" * 200_000)
        elif path == "/hop":
            self.reply(302, Location="/article")
        elif path == "/loop":
            self.reply(302, Location="/loop")
        elif path == "/inward":
            self.reply(302, Location="http://internal.test/secret")
        elif path == "/to-file":
            self.reply(302, Location="file:///etc/passwd")
        elif path == "/slow":
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(40):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass
        else:
            self.reply(404, b"no")


@pytest.fixture
def web(monkeypatch):
    """A local server reachable as http://news.test; 127.0.0.1 stands in for a public address and
    internal.test resolves to a private one."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real_resolve, real_public = socket.getaddrinfo, fetch._is_public
    names = {"news.test": "127.0.0.1", "internal.test": "10.1.2.3"}
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: real_resolve(names.get(host, host), *a, **k))
    monkeypatch.setattr(fetch, "_is_public", lambda a: a == "127.0.0.1" or real_public(a))
    yield f"http://news.test:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_fetch_follows_redirects_and_keeps_the_host_name(web):
    r = fetch.safe_fetch(web + "/hop")
    assert r.status == 200 and r.url == web + "/article" and r.content == ARTICLE
    assert r.headers["x-host"] == web.removeprefix("http://")
    assert r.content_type.startswith("text/html") and "membership" in r.text
    assert fetch.safe_fetch(web + "/gzip").content == ARTICLE
    assert fetch.safe_fetch(web + "/missing").status == 404  # returned, not raised


def test_redirects_are_checked_again(web):
    with pytest.raises(fetch.FetchError, match="private"):
        fetch.safe_fetch(web + "/inward")
    with pytest.raises(fetch.FetchError):
        fetch.safe_fetch(web + "/to-file")
    with pytest.raises(fetch.FetchError, match="too many"):
        fetch.safe_fetch(web + "/loop", max_redirects=3)
    with pytest.raises(fetch.FetchError):
        fetch.safe_fetch(web + "/hop", require_https=True)


def test_a_name_that_changes_its_answer_is_caught_when_connecting(web, monkeypatch):
    seen = []
    fake = socket.getaddrinfo

    def rebinding(host, *a, **k):
        seen.append(host)
        return fake("internal.test" if len(seen) > 1 else host, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", rebinding)
    fetch.check_url(web + "/article")  # first answer looks fine
    with pytest.raises(fetch.FetchError, match="private"):
        fetch.safe_fetch(web + "/article")


def test_size_and_time_are_capped(web):
    for path, cap in (("/big", 100_000), ("/bomb", 100_000)):
        with pytest.raises(fetch.FetchError, match="too large"):
            fetch.safe_fetch(web + path, max_bytes=cap)
    start = time.monotonic()
    with pytest.raises(fetch.FetchError, match="too long"):
        fetch.safe_fetch(web + "/slow", timeout=0.3)
    assert time.monotonic() - start < 3


def test_from_url_reads_pages_and_wraps_errors(web):
    r = ingest.from_url(web + "/hop?" + "utm=" + "a" * 700)
    assert r["title"] == "Retail story" and "membership" in r["text"] and len(r["ref"]) <= 500
    for bad in (web + "/inward", web + "/missing", "http://169.254.169.254/", "http://x/" + "a" * 3000):
        with pytest.raises(ingest.IngestError):
            ingest.from_url(bad)


# --------------------------------------------------------------------------- news feeds

def rss(*links):
    items = "".join(f"<item><title>Retailer weighs paid membership {n}</title><link>{link}</link>"
                    f"<description>Loyalty is falling.</description></item>" for n, link in enumerate(links))
    return f"<?xml version='1.0'?><rss version='2.0'><channel><title>t</title>{items}</channel></rss>".encode()


def fake_feed(monkeypatch, body, status=200):
    asked = []

    def get(url, **kw):
        asked.append(url)
        return fetch.FetchResult(url=url, status=status, content=body)

    monkeypatch.setattr(fetch, "safe_fetch", get)
    return asked


def test_feed_keeps_only_web_links(monkeypatch):
    fake_feed(monkeypatch, rss("javascript:alert(1)", "data:text/html,x", "/relative", "http://ok.example/a",
                               "https://ok.example/" + "a" * 2100, "https://ok.example/b"))
    assert [i["url"] for i in monitor.fetch_items(["https://feed.example/rss"])] == [
        "http://ok.example/a", "https://ok.example/b"]


def test_feed_body_is_never_opened_as_a_file(monkeypatch, tmp_path):
    secret = tmp_path / "local.xml"
    secret.write_bytes(rss("https://ok.example/leaked"))
    fake_feed(monkeypatch, str(secret).encode())
    assert monitor.fetch_items(["https://feed.example/rss"]) == []


def test_private_feed_is_refused():
    with pytest.raises(monitor.FeedError):
        monitor.fetch_items(["http://127.0.0.1:9/rss", "http://169.254.169.254/"])


def test_related_items(monkeypatch):
    asked = fake_feed(monkeypatch, rss("https://ok.example/1", "https://ok.example/2", "https://ok.example/3"))
    got = monitor.related_items("Retailer weighs a paid membership - Example Times", limit=2)
    assert [i["url"] for i in got] == ["https://ok.example/1", "https://ok.example/2"]
    assert asked[0].startswith("https://news.google.com/rss/search?q=Retailer") and "Times" not in asked[0]
    assert monitor.related_items("Volcano erupts near airport") == []
    assert monitor.related_items("") == []
    fake_feed(monkeypatch, b"", status=503)
    assert monitor.related_items("Retailer weighs membership") == []


def test_scheduled_scan_attributes_usage(make_user, monkeypatch):
    uid = make_user("scan@uni.edu")
    db.ex("INSERT INTO watchlists (id,user_id,name,industries,keywords,regions,feeds,active,created_at) VALUES ('w1',?,'n','[]','[]','[]','[]',1,0)", (uid,))
    seen = []
    monkeypatch.setattr(monitor, "scan_watchlist", lambda w: seen.append(llm.attributed_to()["user_id"]) or [])
    assert monitor.scan_all() == {"flagged": 0, "error": ""}
    assert seen == [uid]


# --------------------------------------------------------------------------- files

@pytest.mark.parametrize("data", [
    "Café sales fell – again".encode("cp1252"),  # even length used to be read as UTF-16
    "Café sales fell – again".encode("cp1252") + b"!",
    "Café sales fell – again".encode("utf-8"),
    "Café sales fell – again".encode("utf-8-sig"),
    "Café sales fell – again".encode("utf-16"),
])
def test_text_encodings(data):
    assert ingest.from_txt(data).startswith("Café sales fell – again")


def test_long_filename_and_nothing_left_on_disk(monkeypatch):
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    before = set(config.UPLOAD_DIR.iterdir())
    r = ingest.read_upload("n" * 400 + ".txt", io.BytesIO(b"hello " * 50))
    assert r["ref"].endswith(".txt") and len(r["ref"]) <= 100 and r["kind"] == "file"

    paths = []

    def transcribe(path):
        paths.append(path)
        assert open(path, "rb").read() == b"sound"
        raise ingest.IngestError("too quiet")

    monkeypatch.setattr(ingest, "from_audio", transcribe)
    with pytest.raises(ingest.IngestError):
        ingest.read_upload("v" * 400 + ".mp3", io.BytesIO(b"sound"))
    assert paths and set(config.UPLOAD_DIR.iterdir()) == before


def test_upload_is_read_in_bounded_pieces(monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    sizes = []

    class Endless(io.RawIOBase):
        def read(self, n=-1):
            assert 0 < n <= 1024 * 1024
            sizes.append(n)
            return b"x" * n

    with pytest.raises(ingest.IngestError, match="larger than"):
        ingest.read_upload("a.txt", Endless())
    assert sum(sizes) == 1024 * 1024 + 1


def docx_bytes(rows=0):
    import docx
    d = docx.Document()
    d.add_paragraph("A short paragraph about the decision.")
    if rows:
        t = d.add_table(rows=rows, cols=2)
        t.cell(0, 0).text, t.cell(0, 1).text = "Revenue", "42"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_docx_text_and_expansion_limit(monkeypatch):
    assert "Revenue | 42" in ingest.from_docx(docx_bytes(rows=1))
    bomb = io.BytesIO(docx_bytes())
    with zipfile.ZipFile(bomb, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/media/huge.bin", b"0" * 3_000_000)
    monkeypatch.setattr(ingest, "MAX_DOCX_BYTES", 2_000_000)
    with pytest.raises(ingest.IngestError, match="too large"):
        ingest.from_docx(bomb.getvalue())
    with pytest.raises(ingest.IngestError):
        ingest.from_docx(b"not a zip")


def test_pasted_text_is_capped():
    assert ingest.read_source("text", text="word " * 40_000)["chars"] == ingest.MAX_CHARS


# --------------------------------------------------------------------------- request limits

SOURCE = "A retailer must choose a loyalty strategy before the board meets next month. " * 3


@pytest.mark.parametrize("change", [
    {"source_text": "x" * 120_001}, {"title": "t" * 501}, {"source_ref": "r" * 501}, {"source_kind": "k" * 21},
    {"context": {"a": "x" * 30_000}}, {"analysis": {"a": "x" * 300_000}},
])
def test_case_fields_are_bounded(user_client, change):
    body = {"source_kind": "text", "source_text": SOURCE, **change}
    assert user_client.post("/api/cases", json=body).status_code == 422


def test_other_models_are_bounded():
    from pydantic import ValidationError
    for model, data in ((limits.SaveIn, {"package": {"a": "x" * (2 * limits.MB)}}),
                        (limits.WatchIn, {"name": "n", "keywords": ["k" * 201]}),
                        (limits.WatchIn, {"name": "n", "industries": ["i"] * 51}),
                        (limits.WatchIn, {"name": "n", "feeds": ["https://a/" + "f" * 2000]}),
                        (limits.DraftIn, {"context": {"a": "x" * 30_000}})):
        with pytest.raises(ValidationError):
            model(**data)


def test_account_fields_are_bounded(client):
    base = {"name": "A", "email": "long@uni.edu", "password": "Correct-horse-9-battery"}
    assert client.post("/api/auth/register", json={**base, "institution": "i" * 201}).status_code == 422
    assert client.post("/api/auth/login", json={"email": "a@b.cd", "password": "p" * 201}).status_code == 422


def test_request_body_limit(user_client, monkeypatch):
    big = b'{"x":"' + b"a" * (3 * limits.MB) + b'"}'
    headers = {"content-type": "application/json"}
    for content in (big, iter([big[:limits.MB], big[limits.MB:]])):  # with and without Content-Length
        r = user_client.post("/api/cases", content=content, headers=headers)
        assert r.status_code == 413 and "too large" in r.json()["detail"]

    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 4)  # uploads may be larger than other requests
    ok = user_client.post("/api/sources/read", data={"kind": "file", "analyze": "false"},
                          files={"file": ("a.txt", b"word " * 800_000)})
    assert ok.status_code == 200 and ok.json()["chars"] <= ingest.MAX_CHARS
    r = user_client.post("/api/sources/read", data={"kind": "file"},
                         files={"file": ("a.txt", b"x" * (6 * limits.MB))})
    assert r.status_code == 413 and "4 MB" in r.json()["detail"]

    def chunks():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n'
        for _ in range(7):
            yield b"x" * limits.MB

    r = user_client.post("/api/sources/read", content=chunks(),
                         headers={"content-type": "multipart/form-data; boundary=b"})
    assert r.status_code == 413
