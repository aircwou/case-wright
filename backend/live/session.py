"""What Case Arena and the live quiz share: join links, QR codes, CSV safety and live change notices."""
from __future__ import annotations

import asyncio
import io
import json
import time

from fastapi import HTTPException, WebSocket
from fastapi.responses import Response

from .. import config
from ..core import db


def join_url(request: object | None, path: str) -> str:
    base = config.BASE_URL
    if request is not None and ("localhost" in base or "127.0.0.1" in base):
        base = str(request.base_url).rstrip("/")
    return f"{base}/#/{path}"


def qr(url: str) -> Response:
    try:
        import segno
    except ImportError:
        raise HTTPException(501, "QR codes need the 'segno' package. Students can type the code instead.")
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=10, border=2, dark="#0f172a")
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


def csv_cell(v):
    """A CSV cell a spreadsheet will not run as a formula (names are typed by students)."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def instructor_disabled(user_id: str) -> bool:
    return bool(db.q1("SELECT 1 AS x FROM users WHERE id=? AND disabled=1", (user_id,)))


# ---------------------------------------------------------------- live change notices
# One database watcher per game, shared by every connected phone, projector and console: a class of 100 costs
# the same few queries a second as a class of 10. Each change wakes all sockets of that game at once.
_watch: dict[tuple[str, str], dict] = {}


async def _watcher(key: tuple[str, str], w: dict) -> None:
    table, sid = key  # table is a constant from our own code, never user input
    try:
        while w["n"] > 0:
            row = await asyncio.to_thread(db.q1, f"SELECT rev FROM {table} WHERE id=?", (sid,))
            rev = row["rev"] if row else None
            if rev != w["rev"]:
                w["rev"] = rev
                old, w["ev"] = w["ev"], asyncio.Event()
                old.set()
            if rev is None:
                break
            await asyncio.sleep(0.5)
    finally:
        if _watch.get(key) is w:
            _watch.pop(key, None)
        w["ev"].set()


async def serve(ws: WebSocket, table: str, sid: str, rev: int) -> None:
    """Send {"rev": n, "now": server time} on every change to an already accepted socket."""
    key = (table, sid)
    w = _watch.get(key)
    if not w:
        w = _watch[key] = {"rev": rev, "ev": asyncio.Event(), "n": 1}
        w["task"] = asyncio.create_task(_watcher(key, w))
    else:
        w["n"] += 1
    if w["n"] > 400:   # far more than a class of 100 with its phones, console and projector
        w["n"] -= 1
        await ws.close(code=4429)
        return
    try:
        while True:
            if w["rev"] is None:
                await ws.close(code=4404)
                return
            ev = w["ev"]
            await ws.send_text(json.dumps({"rev": w["rev"], "now": time.time()}))
            try:
                await asyncio.wait_for(ev.wait(), timeout=15)   # a change, or a heartbeat every 15 s
            except asyncio.TimeoutError:
                pass
    except Exception:   # the phone went away (closed tab, lost network): nothing to clean up but the count
        return
    finally:
        w["n"] -= 1
