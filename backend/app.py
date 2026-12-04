"""Casewright web server: JSON API + the single-page front end."""
import logging
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, auth, config, db, demo, export, ingest, jobs, mailer, monitor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

FRONTEND = config.ROOT / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.conn()
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    jobs.resume_interrupted()
    if not getattr(app.state, "no_scheduler", False):
        monitor.start_scheduler()
    yield


app = FastAPI(title="Casewright", version="1.0.0", lifespan=lifespan)


@app.exception_handler(ingest.IngestError)
async def _ingest_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(ai.AIError)
async def _ai_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=502)


# ============================================================ status & auth

@app.get("/api/status")
def status():
    return {"demo_mode": config.demo_mode(), "email": mailer.email_configured(), "model": config.MODEL,
            "scan_hours": config.SCAN_HOURS, "next_scan": monitor.next_scan_time()}


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=200)
    institution: str = ""


class LoginIn(BaseModel):
    email: str
    password: str


def _set_cookie(resp: Response, token: str):
    resp.set_cookie("cw_session", token, httponly=True, samesite="lax", max_age=auth.SESSION_DAYS * 86400,
                    secure=config.BASE_URL.startswith("https"))


@app.post("/api/auth/register")
def register(body: RegisterIn, resp: Response):
    email = body.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Please enter a valid email address.")
    if db.q1("SELECT id FROM users WHERE email=?", (email,)):
        raise HTTPException(400, "An account with this email already exists. Please sign in.")
    uid = db.new_id()
    db.ex("INSERT INTO users (id,email,name,institution,password_hash,created_at) VALUES (?,?,?,?,?,?)",
          (uid, email, body.name.strip(), body.institution.strip(), auth.hash_password(body.password), db.now()))
    token = auth.create_session(uid)
    _set_cookie(resp, token)
    return {"ok": True, "token": token}


@app.post("/api/auth/login")
def login(body: LoginIn, resp: Response):
    u = db.q1("SELECT * FROM users WHERE email=?", (body.email.strip().lower(),))
    if not u or not auth.verify_password(body.password, u["password_hash"]):
        raise HTTPException(400, "Email or password is not correct.")
    token = auth.create_session(u["id"])
    _set_cookie(resp, token)
    return {"ok": True, "token": token}


@app.post("/api/auth/logout")
def logout(request: Request, resp: Response):
    tok = request.cookies.get("cw_session")
    if tok:
        auth.end_session(tok)
    resp.delete_cookie("cw_session")
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(auth.current_user)):
    unread = db.q1("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read=0", (user["id"],))["n"]
    return {**user, "unread": unread}


class ProfileIn(BaseModel):
    name: str | None = None
    institution: str | None = None
    email_alerts: bool | None = None


@app.patch("/api/me")
def update_me(body: ProfileIn, user=Depends(auth.current_user)):
    for k, v in body.model_dump(exclude_none=True).items():
        db.ex(f"UPDATE users SET {k}=? WHERE id=?", (int(v) if isinstance(v, bool) else v, user["id"]))
    return {"ok": True}


# ============================================================ Method 1: sources

def _analysis(text: str, hint: dict) -> dict:
    return demo.analysis(text, hint) if config.demo_mode() else ai.analyze_source(text, hint)


@app.post("/api/sources/read")
async def read_source(kind: str = Form(...), url: str = Form(""), text: str = Form(""),
                      file: UploadFile | None = File(None), analyze: bool = Form(True),
                      user=Depends(auth.current_user)):
    """Step 2 + 3: read the source and suggest the teaching context."""
    title, ref = "", ""
    if kind == "url":
        r = ingest.from_url(url)
        title, body, ref = r["title"], r["text"], r["ref"]
    elif kind in ("text", "voice"):
        body = text.strip()
        if len(body) < 200:
            raise HTTPException(400, "Please give a little more detail (at least a few sentences) so we can build a case.")
        ref = "Typed or dictated by the professor"
    elif kind == "file":
        if not file:
            raise HTTPException(400, "Please choose a file to upload.")
        data = await file.read()
        if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(400, f"That file is larger than {config.MAX_UPLOAD_MB} MB.")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "upload")
        path = config.UPLOAD_DIR / f"{secrets.token_hex(6)}_{safe}"
        path.write_bytes(data)
        body = ingest.from_file(safe, data, str(path))
        title, ref = Path(safe).stem.replace("_", " "), safe
        if any(safe.lower().endswith(e) for e in ingest.AUDIO_EXT):
            kind = "voice"
    else:
        raise HTTPException(400, "Unknown source type.")
    result = {"kind": kind, "title": title, "ref": ref, "text": body, "chars": len(body)}
    if analyze:
        result["analysis"] = _analysis(body, {})
    return result


class CaseIn(BaseModel):
    source_kind: str
    source_ref: str = ""
    source_text: str = Field(min_length=50)
    title: str = ""
    context: dict = {}
    analysis: dict | None = None


@app.post("/api/cases")
def create_case(body: CaseIn, user=Depends(auth.current_user)):
    cid = db.new_id()
    ctx = {k: v for k, v in body.context.items() if v not in (None, "")}
    if body.analysis:
        ctx["_analysis"] = body.analysis
    title = body.title or (body.analysis or {}).get("headline") or "Untitled case"
    t = db.now()
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_ref,source_text,context_json,created_at,updated_at)
             VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (cid, user["id"], title[:200], "queued", body.source_kind, body.source_ref, body.source_text,
           db.dumps(ctx), t, t))
    jobs.submit(cid)
    return {"id": cid}


def _own_case(cid: str, user: dict) -> dict:
    c = db.q1("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"]))
    if not c:
        raise HTTPException(404, "Case not found.")
    return c


def _case_out(c: dict, full=True) -> dict:
    out = {k: c[k] for k in ("id", "title", "status", "stage", "progress", "error", "source_kind", "source_ref",
                             "created_at", "updated_at", "share_teaching_note")}
    out["context"] = {k: v for k, v in db.loads(c["context_json"], {}).items() if not k.startswith("_")}
    out["share_url"] = f"{config.BASE_URL}/#/s/{c['share_token']}" if c["share_token"] else None
    if full:
        out["package"] = db.loads(c["package_json"])
        out["source_text"] = c["source_text"]
    return out


@app.get("/api/cases")
def list_cases(user=Depends(auth.current_user)):
    rows = db.q("SELECT * FROM cases WHERE user_id=? ORDER BY updated_at DESC", (user["id"],))
    return [_case_out(r, full=False) for r in rows]


@app.get("/api/cases/{cid}")
def get_case(cid: str, user=Depends(auth.current_user)):
    return _case_out(_own_case(cid, user))


class SaveIn(BaseModel):
    package: dict
    title: str | None = None
    note: str = "Edited by professor"


@app.put("/api/cases/{cid}")
def save_case(cid: str, body: SaveIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    if c["status"] != "ready":
        raise HTTPException(400, "This case is still being written.")
    pj = db.dumps(body.package)
    title = body.title or body.package.get("blueprint", {}).get("title") or c["title"]
    db.ex("UPDATE cases SET package_json=?, title=?, updated_at=? WHERE id=?", (pj, title, db.now(), cid))
    db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
          (cid, pj, body.note[:200], db.now()))
    return {"ok": True}


class RefineIn(BaseModel):
    part: str
    instruction: str = Field(min_length=3, max_length=2000)


@app.post("/api/cases/{cid}/refine")
def refine(cid: str, body: RefineIn, user=Depends(auth.current_user)):
    """Ask the AI to rewrite one part of the case following a plain-language instruction."""
    c = _own_case(cid, user)
    pkg = db.loads(c["package_json"], {})
    if body.part not in ai.PART_SCHEMAS or body.part not in pkg:
        raise HTTPException(400, "Choose a part of the case to revise.")
    if config.demo_mode():
        new = pkg[body.part]
    else:
        new = ai.refine_part(body.part, pkg[body.part], body.instruction, pkg)
    pkg[body.part] = new
    if body.part == "blueprint" and new.get("title"):
        db.ex("UPDATE cases SET title=? WHERE id=?", (new["title"], cid))
    pj = db.dumps(pkg)
    db.ex("UPDATE cases SET package_json=?, updated_at=? WHERE id=?", (pj, db.now(), cid))
    db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
          (cid, pj, f"AI revision of {body.part}: {body.instruction[:120]}", db.now()))
    return {"part": body.part, "value": new, "demo": config.demo_mode()}


@app.post("/api/cases/{cid}/retry")
def retry(cid: str, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    if c["status"] in ("queued", "running"):
        return {"ok": True}
    jobs.submit(cid)
    return {"ok": True}


@app.delete("/api/cases/{cid}")
def delete_case(cid: str, user=Depends(auth.current_user)):
    _own_case(cid, user)
    db.ex("DELETE FROM case_versions WHERE case_id=?", (cid,))
    db.ex("DELETE FROM cases WHERE id=?", (cid,))
    db.ex("UPDATE events SET status='new', case_id=NULL WHERE case_id=?", (cid,))
    return {"ok": True}


@app.get("/api/cases/{cid}/versions")
def versions(cid: str, user=Depends(auth.current_user)):
    _own_case(cid, user)
    return db.q("SELECT id,note,created_at FROM case_versions WHERE case_id=? ORDER BY id DESC LIMIT 50", (cid,))


@app.post("/api/cases/{cid}/versions/{vid}/restore")
def restore(cid: str, vid: int, user=Depends(auth.current_user)):
    _own_case(cid, user)
    v = db.q1("SELECT * FROM case_versions WHERE id=? AND case_id=?", (vid, cid))
    if not v:
        raise HTTPException(404, "Version not found.")
    db.ex("UPDATE cases SET package_json=?, updated_at=? WHERE id=?", (v["package_json"], db.now(), cid))
    db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
          (cid, v["package_json"], f"Restored version from {v['note']}"[:200], db.now()))
    return {"ok": True}


class ShareIn(BaseModel):
    enabled: bool
    include_teaching_note: bool = False


@app.post("/api/cases/{cid}/share")
def share(cid: str, body: ShareIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    token = (c["share_token"] or secrets.token_urlsafe(12)) if body.enabled else None
    db.ex("UPDATE cases SET share_token=?, share_teaching_note=? WHERE id=?",
          (token, int(body.include_teaching_note), cid))
    return {"share_url": f"{config.BASE_URL}/#/s/{token}" if token else None}


@app.get("/api/shared/{token}")
def shared(token: str):
    c = db.q1("SELECT * FROM cases WHERE share_token=?", (token,))
    if not c or c["status"] != "ready":
        raise HTTPException(404, "This case link is no longer active.")
    pkg = db.loads(c["package_json"], {})
    owner = db.q1("SELECT name, institution FROM users WHERE id=?", (c["user_id"],)) or {}
    out = {"title": c["title"], "author": owner.get("name", ""), "institution": owner.get("institution", ""),
           "blueprint": {k: pkg.get("blueprint", {}).get(k) for k in ("title", "subtitle")},
           "narrative": pkg.get("narrative"), "exhibits": pkg.get("exhibits")}
    if c["share_teaching_note"]:
        out["teaching_note"] = pkg.get("teaching_note")
    return out


@app.get("/api/cases/{cid}/export")
def export_docx(cid: str, part: str = "case", user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    pkg = db.loads(c["package_json"], {})
    if not pkg:
        raise HTTPException(400, "This case isn't ready yet.")
    data = export.build_docx(c, pkg, include_case=part in ("case", "all"), include_tn=part in ("tn", "all"),
                             author=user["name"])
    slug = re.sub(r"[^A-Za-z0-9]+", "-", c["title"]).strip("-")[:60] or "case"
    suffix = {"case": "", "tn": "-teaching-note", "all": "-full-package"}.get(part, "")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{slug}{suffix}.docx"'})


# ============================================================ Method 2: event monitor

class WatchIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    industries: list[str] = []
    keywords: list[str] = []
    regions: list[str] = []
    feeds: list[str] = []
    min_score: int = Field(60, ge=0, le=100)
    active: bool = True


def _clean_list(xs):
    return [x.strip() for x in xs if x and x.strip()][:20]


def _watch_out(w):
    return {**w, "industries": db.loads(w["industries"], []), "keywords": db.loads(w["keywords"], []),
            "regions": db.loads(w["regions"], []), "feeds": db.loads(w["feeds"], []), "active": bool(w["active"]),
            "new_events": db.q1("SELECT COUNT(*) n FROM events WHERE watchlist_id=? AND status='new'", (w["id"],))["n"]}


@app.get("/api/watchlists")
def list_watch(user=Depends(auth.current_user)):
    return [_watch_out(w) for w in db.q("SELECT * FROM watchlists WHERE user_id=? ORDER BY created_at", (user["id"],))]


@app.post("/api/watchlists")
def create_watch(body: WatchIn, user=Depends(auth.current_user)):
    if not body.industries and not body.keywords:
        raise HTTPException(400, "Add at least one industry or keyword to watch.")
    feeds = [f for f in _clean_list(body.feeds) if f.startswith(("http://", "https://"))]
    wid = db.new_id()
    db.ex("""INSERT INTO watchlists (id,user_id,name,industries,keywords,regions,feeds,min_score,active,created_at)
             VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (wid, user["id"], body.name, db.dumps(_clean_list(body.industries)), db.dumps(_clean_list(body.keywords)),
           db.dumps(_clean_list(body.regions)), db.dumps(feeds), body.min_score, int(body.active), db.now()))
    return {"id": wid}


@app.put("/api/watchlists/{wid}")
def update_watch(wid: str, body: WatchIn, user=Depends(auth.current_user)):
    if not db.q1("SELECT id FROM watchlists WHERE id=? AND user_id=?", (wid, user["id"])):
        raise HTTPException(404, "Watchlist not found.")
    feeds = [f for f in _clean_list(body.feeds) if f.startswith(("http://", "https://"))]
    db.ex("""UPDATE watchlists SET name=?, industries=?, keywords=?, regions=?, feeds=?, min_score=?, active=? WHERE id=?""",
          (body.name, db.dumps(_clean_list(body.industries)), db.dumps(_clean_list(body.keywords)),
           db.dumps(_clean_list(body.regions)), db.dumps(feeds), body.min_score, int(body.active), wid))
    return {"ok": True}


@app.delete("/api/watchlists/{wid}")
def delete_watch(wid: str, user=Depends(auth.current_user)):
    db.ex("DELETE FROM watchlists WHERE id=? AND user_id=?", (wid, user["id"]))
    db.ex("DELETE FROM events WHERE watchlist_id=? AND user_id=? AND status!='drafted'", (wid, user["id"]))
    return {"ok": True}


@app.post("/api/watchlists/{wid}/scan")
def scan_now(wid: str, user=Depends(auth.current_user)):
    w = db.q1("SELECT * FROM watchlists WHERE id=? AND user_id=?", (wid, user["id"]))
    if not w:
        raise HTTPException(404, "Watchlist not found.")
    try:
        flagged = monitor.scan_watchlist(w)
    except monitor.FeedError as e:
        raise HTTPException(502, str(e))
    return {"flagged": len(flagged)}


@app.get("/api/events")
def list_events(status: str = "new", user=Depends(auth.current_user)):
    return db.q("""SELECT e.*, w.name watchlist FROM events e LEFT JOIN watchlists w ON w.id=e.watchlist_id
                   WHERE e.user_id=? AND e.status=? ORDER BY e.score DESC, e.created_at DESC LIMIT 200""",
                (user["id"], status))


@app.post("/api/events/{eid}/dismiss")
def dismiss(eid: str, user=Depends(auth.current_user)):
    db.ex("UPDATE events SET status='dismissed' WHERE id=? AND user_id=?", (eid, user["id"]))
    return {"ok": True}


class DraftIn(BaseModel):
    context: dict = {}


@app.post("/api/events/{eid}/draft")
def draft_from_event(eid: str, body: DraftIn, user=Depends(auth.current_user)):
    """'Draft as case': read the article (or research the event) and start generation."""
    e = db.q1("SELECT * FROM events WHERE id=? AND user_id=?", (eid, user["id"]))
    if not e:
        raise HTTPException(404, "Event not found.")
    if e["case_id"] and db.q1("SELECT id FROM cases WHERE id=?", (e["case_id"],)):
        return {"id": e["case_id"]}
    text = f"{e['title']}\n\n{e['summary'] or ''}\n\nSuggested dilemma: {e['dilemma'] or ''}"
    kind, ref = "event", db.dumps({"title": e["title"], "url": e["url"]})
    try:
        r = ingest.from_url(e["url"])
        if len(r["text"]) > 1500:
            text, kind, ref = r["text"], "url", r["ref"]
    except ingest.IngestError:
        pass  # the job will research the event with web search instead
    ctx = {"industry": e["industry"] or ""}
    ctx.update({k: v for k, v in body.context.items() if v})
    cid = db.new_id()
    t = db.now()
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_ref,source_text,context_json,created_at,updated_at)
             VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (cid, user["id"], e["title"][:200], "queued", kind, ref, text, db.dumps(ctx), t, t))
    db.ex("UPDATE events SET status='drafted', case_id=? WHERE id=?", (cid, eid))
    jobs.submit(cid)
    return {"id": cid}


# ============================================================ notifications

@app.get("/api/notifications")
def notifications(user=Depends(auth.current_user)):
    return db.q("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 100", (user["id"],))


@app.post("/api/notifications/read")
def mark_read(user=Depends(auth.current_user)):
    db.ex("UPDATE notifications SET read=1 WHERE user_id=?", (user["id"],))
    return {"ok": True}


# ============================================================ front end

app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


@app.get("/health")
def health():
    return {"ok": True}
