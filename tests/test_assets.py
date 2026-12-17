"""Merged scripts and stylesheets, caching and compression (backend/web/assets.py)."""
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def _refs(html):
    return re.findall(r'(?:src|href)="(/(?:static|assets)/[^"]+\.(?:js|css)[^"]*)"', html)


def test_app_page_is_merged_and_compressed():
    r = client.get("/app", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    refs = _refs(r.text)
    assert 0 < len(refs) <= 12
    assert any(x.startswith("/assets/") for x in refs)
    assert r.headers["cache-control"] == "no-cache"


def test_merged_files_are_cached_for_a_year_and_unknown_ones_404():
    for ref in _refs(client.get("/app").text):
        r = client.get(ref)
        assert r.status_code == 200, ref
        if ref.startswith("/assets/") or "?v=" in ref:
            assert "immutable" in r.headers["cache-control"], ref
    assert client.get("/assets/nope.js").status_code == 404


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_every_merged_script_parses(tmp_path):
    for i, ref in enumerate(x for x in _refs(client.get("/app").text) if x.startswith("/assets/") and ".js" in x):
        f = tmp_path / f"b{i}.js"
        f.write_bytes(client.get(ref).content)
        done = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr


def test_landing_forwards_app_links_before_loading_anything():
    r = client.get("/", headers={"Accept": "text/html"})
    assert r.status_code == 200
    assert 'location.replace("/app"+location.hash)' in r.text
    assert r.text.index("location.replace") < r.text.index("<title>")
    assert "{{FORWARD}}" not in r.text
    assert "sha256-" in r.headers["content-security-policy"]
