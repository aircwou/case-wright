"""Method 1: sources, cases, versions, sharing and Word export."""
import re
import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from .. import ai, auth, config, db, demo, evidence, export, ingest, jobs, limits, llm, materials, research, security, settings
from . import arena as arena_routes

router = APIRouter()

# Storage limits, so that saving over and over cannot fill a small database.
MAX_VERSIONS = 20                  # per case: the first draft and the newest ones
MAX_STORED_CHARS = 40_000_000      # per user: current packages plus every kept version
MAX_REFINE_CHARS = 400_000         # a whole package is sent to the AI with each revision
SAVES_PER_10_MINUTES = 60


def _analysis(text: str, hint: dict) -> dict:
    return demo.analysis(text, hint) if settings.demo_mode() else llm.patiently(lambda: ai.analyze_source(text, hint))


@router.post("/api/sources/read")
def read_source(kind: str = Form(...), url: str = Form(""), text: str = Form(""),
                      file: UploadFile | None = File(None), analyze: bool = Form(True),
                      user=Depends(auth.current_user)):
    """Step 2 + 3: read the source and suggest the teaching context.

    A plain function on purpose: reading and analysing block, so they must run in a worker thread."""
    with security.slow_slot("read", user["id"]):  # refused here costs no quota
        with security.quota("source_read", user["id"]):
            pass  # counted before the work, whether or not the reading succeeds
        with llm.attribution(user_id=user["id"]):
            result = ingest.read_source(kind, url, text, file.filename if file else None,
                                        file.file if file else None)
            if analyze:
                result["analysis"] = _analysis(result["text"], {})
    return result


@router.post("/api/sources/news")
def read_picked_idea(body: limits.PickedIdeaIn, user=Depends(auth.current_user)):
    """The professor picked a suggested case idea: read the news it rests on and suggest the teaching context."""
    with security.slow_slot("read", user["id"]):
        with security.quota("source_read", user["id"]):
            pass
        with llm.attribution(user_id=user["id"]):
            news = research.research_event(body.lead_title.strip(), body.lead_url.strip(), body.lead_summary.strip())
            title = body.title.strip()
            text = f"Case idea: {title}\nThe decision to build the case on: {body.dilemma.strip()}\n\n{news}"
            hint = {"industry": body.industry.strip()} if body.industry.strip() else {}
            return {"kind": "event", "title": title, "text": text, "chars": len(text),
                    "ref": db.dumps({"title": body.lead_title.strip()[:150], "url": body.lead_url.strip()[:300]}),
                    "analysis": _analysis(text, hint)}


@router.post("/api/cases")
def create_case(body: limits.CaseIn, user=Depends(auth.current_user)):
    cid = db.new_id()
    ctx = {k: v for k, v in body.context.items() if v not in (None, "")}
    if body.analysis:
        ctx["_analysis"] = body.analysis
    title = body.title or (body.analysis or {}).get("headline") or "Untitled case"
    t = db.now()
    with security.quota("case", user["id"]):
        db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_ref,source_text,context_json,
                 created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
              (cid, user["id"], title[:200], "queued", body.source_kind, body.source_ref, body.source_text,
               db.dumps(ctx), t, t))
        for kind in dict.fromkeys(body.materials):  # over a limit: the case is not created either
            with security.quota("material", user["id"]):
                db.ex("INSERT INTO case_materials (case_id,kind,status,created_at,updated_at) VALUES (?,?,?,?,?)",
                      (cid, kind, "pending", t, t))
    jobs.submit(cid)
    return {"id": cid}


def _own_case(cid: str, user: dict) -> dict:
    c = db.q1("SELECT * FROM cases WHERE id=? AND user_id=?", (cid, user["id"]))
    if not c:
        raise HTTPException(404, "Case not found.")
    return c


def _case_out(c: dict, full=True) -> dict:
    out = {k: c[k] for k in ("id", "title", "status", "stage", "progress", "error", "source_kind", "source_ref",
                             "created_at", "updated_at", "share_teaching_note", "notice")}
    out["context"] = {k: v for k, v in db.loads(c["context_json"], {}).items() if not k.startswith("_")}
    out["share_url"] = f"{config.BASE_URL}/#/s/{c['share_token']}" if c["share_token"] else None
    out["share_cards"] = c["share_cards"]
    out["share_infographic"] = c["share_infographic"]
    if full:
        out["materials"] = [m["kind"] for m in db.q("SELECT kind FROM case_materials WHERE case_id=?", (c["id"],))]
        out["package"] = db.loads(c["package_json"])
        out["source_text"] = c["source_text"]
    return out


@router.get("/api/cases")
def list_cases(user=Depends(auth.current_user)):
    rows = db.q("SELECT * FROM cases WHERE user_id=? ORDER BY updated_at DESC", (user["id"],))
    made = db.q("""SELECT m.case_id, m.kind FROM case_materials m JOIN cases c ON c.id=m.case_id
                   WHERE c.user_id=? AND COALESCE(m.content_json,'')<>''""", (user["id"],))
    return [_case_out(r, full=False) | {"made": [m["kind"] for m in made if m["case_id"] == r["id"]]} for r in rows]


@router.get("/api/cases/{cid}")
def get_case(cid: str, user=Depends(auth.current_user)):
    return _case_out(_own_case(cid, user))


def _stored_chars(user_id: str) -> int:
    row = db.q1("""SELECT (SELECT COALESCE(SUM(LENGTH(v.package_json)),0) FROM case_versions v
                           JOIN cases c ON c.id=v.case_id WHERE c.user_id=?)
                        + (SELECT COALESCE(SUM(LENGTH(package_json)),0) FROM cases WHERE user_id=?)
                        + (SELECT COALESCE(SUM(LENGTH(m.content_json)),0) FROM case_materials m
                           JOIN cases c ON c.id=m.case_id WHERE c.user_id=?) AS n""",
                (user_id, user_id, user_id))
    return int(row["n"] or 0)


def _store_package(user_id: str, cid: str, pj: str, note: str, title: str | None = None) -> None:
    """Make `pj` the case's package and keep it as a version. Old versions are dropped to stay within
    the limits; if even then the user is over, nothing is changed (413)."""
    with db.tx(lock=f"storage:{user_id}"):
        db.ex("UPDATE cases SET package_json=?, updated_at=? WHERE id=?", (pj, db.now(), cid))
        if title is not None:
            db.ex("UPDATE cases SET title=? WHERE id=?", (title, cid))
        db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
              (cid, pj, note[:200], db.now()))
        ids = [r["id"] for r in db.q("SELECT id FROM case_versions WHERE case_id=? ORDER BY id DESC", (cid,))]
        for old in ids[MAX_VERSIONS - 1:-1]:  # keeps the newest ones and the very first
            db.ex("DELETE FROM case_versions WHERE id=?", (old,))
        excess = _stored_chars(user_id) - MAX_STORED_CHARS
        if excess <= 0:
            return
        # Then the oldest versions of any of the user's cases, never the newest one of a case.
        for r in db.q("""SELECT v.id, LENGTH(v.package_json) AS n FROM case_versions v
                         JOIN cases c ON c.id=v.case_id
                         WHERE c.user_id=? AND v.id < (SELECT MAX(m.id) FROM case_versions m WHERE m.case_id=v.case_id)
                         ORDER BY v.id""", (user_id,)):
            db.ex("DELETE FROM case_versions WHERE id=?", (r["id"],))
            excess -= r["n"]
            if excess <= 0:
                return
        raise HTTPException(413, "Your saved cases have reached the storage limit. Delete a case you no longer "
                                 "need, then try again.")


@router.put("/api/cases/{cid}")
def save_case(cid: str, body: limits.SaveIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    if c["status"] != "ready":
        raise HTTPException(400, "This case is still being written.")
    security.rate_limit(f"save:{user['id']}", SAVES_PER_10_MINUTES, 600)
    pj = db.dumps(body.package)
    blueprint = body.package.get("blueprint")
    title = body.title or (blueprint.get("title") if isinstance(blueprint, dict) else "") or c["title"]
    _store_package(user["id"], cid, pj, body.note, str(title)[:200])
    return {"ok": True}


@router.post("/api/cases/{cid}/refine")
def refine(cid: str, body: limits.RefineIn, user=Depends(auth.current_user)):
    """Ask the AI to rewrite one part of the case following a plain-language instruction."""
    c = _own_case(cid, user)
    pkg = db.loads(c["package_json"], {})
    if body.part not in ai.PART_SCHEMAS or body.part not in pkg:
        raise HTTPException(400, "Choose a part of the case to revise.")
    if len(c["package_json"]) > MAX_REFINE_CHARS:
        raise HTTPException(400, "This case is too large for an AI revision. Shorten it by hand first.")
    with security.slow_slot("revise", user["id"]):
        with security.quota("refine", user["id"]):
            pass
        if settings.demo_mode():
            new = pkg[body.part]
        else:
            with llm.attribution(user_id=user["id"], case_id=cid):
                new = llm.patiently(lambda: ai.refine_part(body.part, pkg[body.part], body.instruction, pkg))
    title = str(new["title"])[:200] if body.part == "blueprint" and new.get("title") else None
    with db.tx(lock=f"storage:{user['id']}"):
        # Read again: the AI call takes minutes, and edits saved meanwhile must not be written over.
        latest = db.loads(_own_case(cid, user)["package_json"], {})
        latest[body.part] = new
        _store_package(user["id"], cid, db.dumps(latest), f"AI revision of {body.part}: {body.instruction[:120]}",
                       title)
    return {"part": body.part, "value": new, "demo": settings.demo_mode()}


@router.post("/api/cases/{cid}/retry")
def retry(cid: str, user=Depends(auth.current_user)):
    if _own_case(cid, user)["status"] in ("queued", "running"):
        return {"ok": True}
    with db.tx(lock="quota:case"):
        # Read again under the lock, so two clicks start (and count) one attempt.
        if _own_case(cid, user)["status"] in ("queued", "running"):
            return {"ok": True}
        with security.quota("case", user["id"]):
            db.ex("UPDATE cases SET status='queued' WHERE id=?", (cid,))
    jobs.submit(cid)
    return {"ok": True}


@router.delete("/api/cases/{cid}")
def delete_case(cid: str, user=Depends(auth.current_user)):
    _own_case(cid, user)
    with db.tx() as t:
        arena_routes.purge_case(t, cid)   # the class games made from this case, with their students' answers
        t.execute("DELETE FROM case_versions WHERE case_id=?", (cid,))
        t.execute("DELETE FROM case_stages WHERE case_id=?", (cid,))
        t.execute("DELETE FROM case_materials WHERE case_id=?", (cid,))
        t.execute("DELETE FROM cases WHERE id=?", (cid,))
        t.execute("UPDATE events SET status='new', case_id=NULL WHERE case_id=?", (cid,))
    return {"ok": True}


@router.get("/api/cases/{cid}/evidence")
def case_evidence(cid: str, user=Depends(auth.current_user)):
    """The numbered evidence register (E1, E2, …) that Case Arena challenges cite."""
    c = _own_case(cid, user)
    return evidence.register(c, db.loads(c["package_json"], {}))


@router.get("/api/cases/{cid}/versions")
def versions(cid: str, user=Depends(auth.current_user)):
    _own_case(cid, user)
    return db.q("SELECT id,note,created_at FROM case_versions WHERE case_id=? ORDER BY id DESC LIMIT 50", (cid,))


@router.post("/api/cases/{cid}/versions/{vid}/restore")
def restore(cid: str, vid: int, user=Depends(auth.current_user)):
    _own_case(cid, user)
    v = db.q1("SELECT * FROM case_versions WHERE id=? AND case_id=?", (vid, cid))
    if not v:
        raise HTTPException(404, "Version not found.")
    security.rate_limit(f"save:{user['id']}", SAVES_PER_10_MINUTES, 600)
    _store_package(user["id"], cid, v["package_json"], f"Restored version from {v['note']}")
    return {"ok": True}


@router.post("/api/cases/{cid}/share")
def share(cid: str, body: limits.ShareIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    token = (c["share_token"] or secrets.token_urlsafe(12)) if body.enabled else None
    db.ex("UPDATE cases SET share_token=?, share_teaching_note=?, share_cards=?, share_infographic=? WHERE id=?",
          (token, int(body.include_teaching_note), int(body.include_cards), int(body.include_infographic), cid))
    return {"share_url": f"{config.BASE_URL}/#/s/{token}" if token else None}


@router.get("/api/shared/{token}")
def shared(token: str):
    c = db.q1("""SELECT c.* FROM cases c JOIN users u ON u.id=c.user_id
                 WHERE c.share_token=? AND u.disabled=0""", (token,))
    if not c or c["status"] != "ready":
        raise HTTPException(404, "This case link is no longer active.")
    pkg = db.loads(c["package_json"], {})
    owner = db.q1("SELECT name, institution FROM users WHERE id=?", (c["user_id"],)) or {}
    out = {"title": c["title"], "author": owner.get("name", ""), "institution": owner.get("institution", ""),
           "blueprint": {k: pkg.get("blueprint", {}).get(k) for k in ("title", "subtitle")},
           "narrative": pkg.get("narrative"), "exhibits": pkg.get("exhibits")}
    if c["share_teaching_note"]:
        out["teaching_note"] = pkg.get("teaching_note")
    if c["share_cards"]:  # role-play briefs and classroom answers are never shared
        cards = _material_content(c["id"], "cards")
        if cards:
            out["cards"] = cards["cards"]
    if c["share_infographic"]:
        drawing = _material_content(c["id"], "infographic")
        if drawing:
            out["infographic"] = drawing
    return out


# --------------------------------------------------------------------------- learning materials

def _material_content(cid: str, kind: str) -> dict | None:
    row = db.q1("SELECT content_json FROM case_materials WHERE case_id=? AND kind=?", (cid, kind))
    return db.loads(row["content_json"]) if row else None


def _materials_out(c: dict) -> dict:
    rows = {r["kind"]: r for r in db.q("SELECT * FROM case_materials WHERE case_id=?", (c["id"],))}
    current = materials.source_hash(db.loads(c["package_json"], {}))
    out = {}
    for kind in materials.KINDS:
        r = rows.get(kind)
        out[kind] = r and {
            "status": r["status"], "error": r["error"], "notice": r["notice"], "updated_at": r["updated_at"],
            "content": db.loads(r["content_json"]),
            "outdated": bool(r["content_json"]) and r["source_hash"] != current}
    return out


@router.get("/api/cases/{cid}/materials")
def get_materials(cid: str, user=Depends(auth.current_user)):
    return _materials_out(_own_case(cid, user))


@router.post("/api/cases/{cid}/materials")
def make_materials(cid: str, body: limits.MaterialsIn, user=Depends(auth.current_user)):
    """Queue the chosen materials for a finished case. The case itself is not changed."""
    start = []
    with db.tx(lock="quota:material"):  # two clicks start (and count) one attempt
        if _own_case(cid, user)["status"] != "ready":
            raise HTTPException(400, "This case is still being written.")
        if _stored_chars(user["id"]) >= MAX_STORED_CHARS:
            raise HTTPException(413, "Your saved cases have reached the storage limit. Delete a case you no longer "
                                     "need, then try again.")
        for kind in dict.fromkeys(body.kinds):
            row = db.q1("SELECT status, content_json FROM case_materials WHERE case_id=? AND kind=?", (cid, kind))
            if row and row["status"] in ("queued", "running"):
                continue
            if row and row["content_json"] and not body.replace:
                raise HTTPException(409, f"{materials.KINDS[kind]}: already made. Choose Regenerate to replace it.")
            with security.quota("material", user["id"]):
                t = db.now()
                db.ex("""INSERT INTO case_materials (case_id,kind,status,created_at,updated_at) VALUES (?,?,'queued',?,?)
                         ON CONFLICT (case_id,kind) DO UPDATE SET status='queued', error='', notice='',
                         retry_at=NULL, updated_at=excluded.updated_at""", (cid, kind, t, t))
            start.append(kind)
    for kind in start:
        jobs.submit_material(cid, kind)
    return _materials_out(_own_case(cid, user))


@router.get("/api/cases/{cid}/export")
def export_docx(cid: str, part: str = "case", user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    pkg = db.loads(c["package_json"], {})
    if not pkg:
        raise HTTPException(400, "This case isn't ready yet.")
    if part in materials.KINDS:
        content = _material_content(cid, part)
        if not content:
            raise HTTPException(400, "That material hasn't been made yet.")
        data = export.build_material_docx(c["title"], part, content)
    else:
        data = export.build_docx(c, pkg, include_case=part in ("case", "all"), include_tn=part in ("tn", "all"),
                                 author=user["name"])
    slug = re.sub(r"[^A-Za-z0-9]+", "-", c["title"]).strip("-")[:60] or "case"
    suffix = {"case": "", "tn": "-teaching-note", "all": "-full-package", "cards": "-study-cards",
              "roleplay": "-role-play", "classroom": "-classroom"}.get(part, "")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{slug}{suffix}.docx"'})
