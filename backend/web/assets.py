"""Faster page loads without a build step.

The pages in frontend/pages list many small scripts and stylesheets. Fetched one by one, a phone on a busy classroom
network spends most of its time waiting for round trips, and on every repeat visit the browser still has to ask the
server about each file. This module changes what the server sends, not what is on disk:

  * the stylesheets of a page are merged into one, and each run of scripts is merged into one script per run of the
    same mode ("use strict" or not), in the original order, so nothing runs in a different order or mode;
  * every other local file gets `?v=<content hash>`, so it can be cached for a year and is fetched again only when it
    changes;
  * merged files are served from /assets/<content hash>.js|css with a one-year `immutable` cache.

Pages are rebuilt when a source file changes, so editing a file on disk still shows up on the next request.
"""
from __future__ import annotations

import base64
import hashlib
import posixpath
import re
import threading
import time

from fastapi.staticfiles import StaticFiles

from .. import config

FRONTEND = config.ROOT / "frontend"

# The landing page forwards app links (/#/quiz-play/123456) to the app. It runs first, before anything is downloaded.
LANDING_FORWARD = 'if(location.hash.length>2&&location.hash.indexOf("#/")===0)location.replace("/app"+location.hash);'
FORWARD_CSP_SOURCE = "'sha256-" + base64.b64encode(hashlib.sha256(LANDING_FORWARD.encode()).digest()).decode() + "'"

_CSS = re.compile(r'<link rel="stylesheet" href="(/static/[^"?]+\.css)">')
_JS = re.compile(r'<script src="(/static/[^"?]+\.js)"></script>')
_STRICT = re.compile(r'\A(?:\s|//[^\n]*\n|/\*.*?\*/)*["\']use strict["\']', re.S)
_URL = re.compile(r'url\(\s*(["\']?)([^)"\']+)\1\s*\)')
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_CHECK_EVERY = 1.0        # seconds between looks at the files on disk

_lock = threading.Lock()
_files: dict[str, tuple[tuple, str, str]] = {}    # path -> (stat key, text, content hash)
_bundles: dict[str, tuple[bytes, str]] = {}       # "<hash>.js" -> (bytes, content type)
_pages: dict[str, dict] = {}                      # page name -> {"checked", "deps", "html"}


def _read(url: str) -> tuple[str, str]:
    """(text, content hash) of /static/... , read again only when the file's size or time changed."""
    path = FRONTEND / url[len("/static/"):]
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size)
    hit = _files.get(url)
    if hit and hit[0] == key:
        return hit[1], hit[2]
    data = path.read_bytes()
    text = data.decode("utf-8")
    h = hashlib.sha1(data).hexdigest()[:12]
    _files[url] = (key, text, h)
    return text, h


def _css(url: str) -> str:
    """One stylesheet with its relative url(...) made absolute (it now lives at another address) and comments dropped."""
    text, _ = _read(url)
    base = posixpath.dirname(url)

    def fix(m):
        u = m.group(2)
        if u.startswith(("data:", "http:", "https:", "/", "#")):
            return m.group(0)
        return f'url("{posixpath.normpath(posixpath.join(base, u))}")'
    text = _URL.sub(fix, _COMMENT.sub("", text))
    return "\n".join(s for s in (ln.strip() for ln in text.splitlines()) if s)


def _store(body: str, ext: str) -> str:
    data = body.encode("utf-8")
    name = hashlib.sha1(data).hexdigest()[:16] + ext
    _bundles[name] = (data, "text/css; charset=utf-8" if ext == ".css" else "text/javascript; charset=utf-8")
    return name


def _runs(html: str, tag: re.Pattern):
    """Groups of tags that sit next to each other (only white space between them): [(start, end, [urls])]."""
    out, cur = [], None
    for m in tag.finditer(html):
        if cur and not html[cur[1]:m.start()].strip():
            cur[1] = m.end()
            cur[2].append(m.group(1))
        else:
            cur = [m.start(), m.end(), [m.group(1)]]
            out.append(cur)
    return out


def _build(html: str) -> tuple[str, set[str]]:
    """The page with merged and stamped asset tags, and the files it depends on."""
    deps: set[str] = set()
    edits: list[tuple[int, int, str]] = []
    for start, end, urls in _runs(html, _CSS):
        deps.update(urls)
        if len(urls) == 1:
            edits.append((start, end, f'<link rel="stylesheet" href="{urls[0]}?v={_read(urls[0])[1]}">'))
            continue
        name = _store("\n".join(_css(u) for u in urls), ".css")
        edits.append((start, end, f'<link rel="stylesheet" href="/assets/{name}">'))
    for start, end, urls in _runs(html, _JS):
        deps.update(urls)
        tags, group, strict = [], [], None

        def flush():
            if not group:
                return
            if len(group) == 1:
                tags.append(f'<script src="{group[0]}?v={_read(group[0])[1]}"></script>')
            else:
                head = '"use strict";\n' if strict else ""
                body = "\n;\n".join(f"/* {u} */\n{_read(u)[0]}" for u in group)
                tags.append(f'<script src="/assets/{_store(head + body, ".js")}"></script>')
            group.clear()

        for u in urls:
            s = bool(_STRICT.match(_read(u)[0]))
            if group and s != strict:
                flush()
            strict = s
            group.append(u)
        flush()
        edits.append((start, end, "\n  ".join(tags)))
    for start, end, new in sorted(edits, reverse=True):
        html = html[:start] + new + html[end:]
    return html, deps


def page(name: str) -> str:
    """frontend/pages/<name> with its assets merged and stamped. Rebuilt if any file it uses has changed."""
    now = time.monotonic()
    with _lock:
        hit = _pages.get(name)
        if hit and now - hit["checked"] < _CHECK_EVERY:
            return hit["html"]
        src = f"/static/pages/{name}"
        if hit and [_read(u)[1] for u in [src, *hit["deps"]]] == hit["sig"]:
            hit["checked"] = now
            return hit["html"]
        html, deps = _build(_read(src)[0])
        deps = sorted(deps)
        _pages[name] = {"checked": now, "deps": deps, "html": html, "sig": [_read(u)[1] for u in [src, *deps]]}
        return html


def bundle(name: str) -> tuple[bytes, str] | None:
    """A merged file by name, for /assets/<name>. Pages are built first so a restart can serve an open page's address."""
    if name not in _bundles:
        for p in ("index.html", "admin.html", "landing.html"):
            page(p)
    return _bundles.get(name)


class FastStatic(StaticFiles):
    """/static with caching that matches the stamped addresses: a year for `?v=` files, a week for fonts and images,
    and a quick check (ETag) for the rest."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code in (200, 304):
            if b"v=" in scope.get("query_string", b""):
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif path.endswith((".woff2", ".png", ".jpg", ".webp", ".ico")):
                resp.headers["Cache-Control"] = "public, max-age=604800"
            elif path.endswith(".svg"):
                resp.headers["Cache-Control"] = "public, max-age=3600"
            else:
                resp.headers["Cache-Control"] = "no-cache"
        return resp
