"""End-to-end tests. Run with:  python -m pytest -q tests
They run in demo mode (no API key needed) and mock the network for the event monitor.
A second test drives the real AI pipeline with a fake Claude that returns schema-shaped JSON."""
import io
import os
import tempfile
import time

TMP = tempfile.mkdtemp()
os.environ["CASEWRIGHT_DB"] = os.path.join(TMP, "test.db")
os.environ["CASEWRIGHT_UPLOADS"] = os.path.join(TMP, "uploads")
os.environ["CASEWRIGHT_DEMO_MODE"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.ai_services import llm  # noqa: E402
from backend.cases import ai
from backend import app as appmod
from backend.sources import monitor

appmod.app.state.no_scheduler = True

SOURCE = ("A major Indian retail company is struggling with declining customer loyalty despite expanding its digital "
          "presence. Over three years it doubled app downloads and grew online orders by 64 percent, yet its 90-day "
          "repeat purchase rate fell for six straight quarters. Quick-commerce rivals promise ten-minute delivery. "
          "The chief customer officer must recommend a new loyalty strategy to the board within three weeks: "
          "deeper discounts, a paid membership, or investment in the in-store experience. ") * 2


@pytest.fixture(scope="module")
def c():
    with TestClient(appmod.app) as client:
        r = client.post("/api/auth/register", json={"name": "Prof. Test", "email": "t@uni.edu", "password": "secret123",
                                                    "institution": "Test University"})
        assert r.status_code == 200, r.text
        yield client


def wait_ready(c, cid, timeout=30):
    for _ in range(timeout * 4):
        d = c.get(f"/api/cases/{cid}").json()
        if d["status"] in ("ready", "failed"):
            return d
        time.sleep(0.25)
    raise AssertionError("case did not finish")


def test_auth(c):
    assert c.get("/api/me").json()["name"] == "Prof. Test"
    with TestClient(appmod.app) as anon:
        assert anon.get("/api/cases").status_code == 401
        assert anon.post("/api/auth/login", json={"email": "t@uni.edu", "password": "nope"}).status_code == 400
        assert anon.post("/api/auth/login", json={"email": "t@uni.edu", "password": "secret123"}).status_code == 200


def test_method1_full_flow(c):
    r = c.post("/api/sources/read", data={"kind": "text", "text": SOURCE})
    assert r.status_code == 200, r.text
    src = r.json()
    assert src["analysis"]["suggested_context"]["industry"]
    r = c.post("/api/cases", json={"source_kind": "text", "source_text": src["text"], "context": {"geography": "India",
               "length": "short"}, "analysis": src["analysis"]})
    cid = r.json()["id"]
    d = wait_ready(c, cid)
    assert d["status"] == "ready", d
    pkg = d["package"]
    for part in ("blueprint", "narrative", "exhibits", "teaching_note", "quality"):
        assert part in pkg
    assert d["context"]["geography"] == "India"

    # edit + version history + restore
    pkg["narrative"]["opening"] = "EDITED OPENING"
    assert c.put(f"/api/cases/{cid}", json={"package": pkg}).status_code == 200
    assert c.get(f"/api/cases/{cid}").json()["package"]["narrative"]["opening"] == "EDITED OPENING"
    vs = c.get(f"/api/cases/{cid}/versions").json()
    assert len(vs) == 2
    assert c.post(f"/api/cases/{cid}/versions/{vs[-1]['id']}/restore").status_code == 200
    assert c.get(f"/api/cases/{cid}").json()["package"]["narrative"]["opening"] != "EDITED OPENING"

    # AI refine (demo returns unchanged content)
    r = c.post(f"/api/cases/{cid}/refine", json={"part": "teaching_note", "instruction": "Make it 60 minutes"})
    assert r.status_code == 200 and r.json()["demo"]

    # share
    r = c.post(f"/api/cases/{cid}/share", json={"enabled": True, "include_teaching_note": False})
    token = r.json()["share_url"].split("/s/")[1]
    with TestClient(appmod.app) as anon:
        s = anon.get(f"/api/shared/{token}").json()
        assert "narrative" in s and "teaching_note" not in s and s["author"] == "Prof. Test"
    c.post(f"/api/cases/{cid}/share", json={"enabled": False})
    assert c.get(f"/api/shared/{token}").status_code == 404

    # Word export
    for part in ("case", "tn", "all"):
        r = c.get(f"/api/cases/{cid}/export?part={part}")
        assert r.status_code == 200 and r.content[:2] == b"PK"

    # notification
    assert any("ready" in n["subject"] for n in c.get("/api/notifications").json())


def test_file_sources(c):
    import docx
    d = docx.Document()
    d.add_paragraph(SOURCE)
    buf = io.BytesIO(); d.save(buf)
    r = c.post("/api/sources/read", data={"kind": "file", "analyze": "false"},
               files={"file": ("story.docx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 200 and "loyalty" in r.json()["text"]
    r = c.post("/api/sources/read", data={"kind": "file", "analyze": "false"},
               files={"file": ("story.txt", SOURCE.encode(), "text/plain")})
    assert r.status_code == 200
    r = c.post("/api/sources/read", data={"kind": "file"}, files={"file": ("x.xls", b"abc", "application/x")})
    assert r.status_code == 400 and "upload" in r.json()["detail"].lower()
    r = c.post("/api/sources/read", data={"kind": "text", "text": "too short"})
    assert r.status_code == 400
    r = c.post("/api/sources/read", data={"kind": "url", "url": "http://127.0.0.1/admin"})
    assert r.status_code == 400 and "private" in r.json()["detail"]


def test_method2_monitor(c, monkeypatch):
    fake = [
        {"url": "https://news.example/a", "title": "RetailCo weighs paid membership as customer loyalty declines",
         "summary": "The retail chain considers a strategy pivot.", "source": "Example Times", "published": "today"},
        {"url": "https://news.example/b", "title": "Ten best shopping apps", "summary": "A list.", "source": "Blog",
         "published": "today"},
    ]
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: fake)
    r = c.post("/api/watchlists", json={"name": "Retail", "industries": ["Retail"], "keywords": ["loyalty"],
                                        "regions": ["India"], "min_score": 60})
    wid = r.json()["id"]
    assert monitor.feeds_for(monitor.db.q1("SELECT * FROM watchlists WHERE id=?", (wid,)))[0].startswith("https://news.google.com/rss")
    assert c.post(f"/api/watchlists/{wid}/scan").json()["flagged"] == 1
    assert c.post(f"/api/watchlists/{wid}/scan").json()["flagged"] == 0  # no duplicates
    ev = c.get("/api/events?status=new").json()
    assert len(ev) == 1 and ev[0]["score"] >= 60
    assert any("case idea" in n["subject"] for n in c.get("/api/notifications").json())
    r = c.post(f"/api/events/{ev[0]['id']}/draft", json={"context": {}})
    cid = r.json()["id"]
    assert wait_ready(c, cid)["status"] == "ready"
    assert c.get("/api/events?status=drafted").json()[0]["case_id"] == cid
    assert monitor.scan_all()["flagged"] == 0


# ---------------------------------------------------------------- real pipeline with a fake Claude

def fake_from_schema(schema):
    t = schema.get("type")
    if t == "object":
        return {k: fake_from_schema(v) for k, v in schema["properties"].items()}
    if t == "array":
        return [fake_from_schema(schema["items"]) for _ in range(2)]
    if t == "integer":
        return 40
    if t == "boolean":
        return True
    return "text"


def test_pipeline_wiring(monkeypatch):
    calls = []

    def fake_call(system, user, schema, **kw):
        calls.append(kw.get("effort"))
        # structured-output rules: every object closed and fully required
        def check(s):
            if s.get("type") == "object":
                assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
                for v in s["properties"].values():
                    check(v)
            if s.get("type") == "array":
                check(s["items"])
        check(schema)
        return fake_from_schema(schema)

    monkeypatch.setattr(llm, "call_json", fake_call)
    stages = []
    pkg = ai.generate_package(SOURCE, {"geography": "India"}, lambda *a: stages.append(a[0]))
    assert stages == [s[0] for s in ai.STAGES]
    assert len(calls) == 6
    assert pkg["context"]["industry"] == "text" and pkg["context"]["geography"] == "India"
    assert ai.refine_part("narrative", pkg["narrative"], "shorter", pkg)["opening"] == "text"
    assert ai.screen_events([{"title": "x"}], [], [])[0]["score"] == 40
