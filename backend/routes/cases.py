"""Method 1: sources, cases, versions, sharing and Word export."""
import re
import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from .. import ai, auth, config, db, demo, export, ingest, jobs, limits, security, settings

router = APIRouter()


def _analysis(text: str, hint: dict) -> dict:
    return demo.analysis(text, hint) if settings.demo_mode() else ai.analyze_source(text, hint)


@router.post("/api/sources/read")
def read_source(kind: str = Form(...), url: str = Form(""), text: str = Form(""),
                      file: UploadFile | None = File(None), analyze: bool = Form(True),
                      user=Depends(auth.current_user)):
    """Step 2 + 3: read the source and suggest the teaching context.

    A plain function on purpose: reading and analysing block, so they must run in a worker thread."""
    with security.quota("source_read", user["id"]):
        pass  # counted before the work, whether or not the reading succeeds
    with ai.attribution(user_id=user["id"]):
        result = ingest.read_source(kind, url, text, file.filename if file else None, file.file if file else None)
        if analyze:
            result["analysis"] = _analysis(result["text"], {})
    return result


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
    if full:
        out["package"] = db.loads(c["package_json"])
        out["source_text"] = c["source_text"]
    return out


@router.get("/api/cases")
def list_cases(user=Depends(auth.current_user)):
    rows = db.q("SELECT * FROM cases WHERE user_id=? ORDER BY updated_at DESC", (user["id"],))
    return [_case_out(r, full=False) for r in rows]


@router.get("/api/cases/{cid}")
def get_case(cid: str, user=Depends(auth.current_user)):
    return _case_out(_own_case(cid, user))


@router.put("/api/cases/{cid}")
def save_case(cid: str, body: limits.SaveIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    if c["status"] != "ready":
        raise HTTPException(400, "This case is still being written.")
    pj = db.dumps(body.package)
    blueprint = body.package.get("blueprint")
    title = body.title or (blueprint.get("title") if isinstance(blueprint, dict) else "") or c["title"]
    title = str(title)[:200]
    db.ex("UPDATE cases SET package_json=?, title=?, updated_at=? WHERE id=?", (pj, title, db.now(), cid))
    db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
          (cid, pj, body.note[:200], db.now()))
    return {"ok": True}


@router.post("/api/cases/{cid}/refine")
def refine(cid: str, body: limits.RefineIn, user=Depends(auth.current_user)):
    """Ask the AI to rewrite one part of the case following a plain-language instruction."""
    c = _own_case(cid, user)
    pkg = db.loads(c["package_json"], {})
    if body.part not in ai.PART_SCHEMAS or body.part not in pkg:
        raise HTTPException(400, "Choose a part of the case to revise.")
    with security.quota("refine", user["id"]):
        pass
    if settings.demo_mode():
        new = pkg[body.part]
    else:
        with ai.attribution(user_id=user["id"], case_id=cid):
            new = ai.refine_part(body.part, pkg[body.part], body.instruction, pkg)
    pkg[body.part] = new
    if body.part == "blueprint" and new.get("title"):
        db.ex("UPDATE cases SET title=? WHERE id=?", (new["title"], cid))
    pj = db.dumps(pkg)
    db.ex("UPDATE cases SET package_json=?, updated_at=? WHERE id=?", (pj, db.now(), cid))
    db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
          (cid, pj, f"AI revision of {body.part}: {body.instruction[:120]}", db.now()))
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
    db.ex("DELETE FROM case_versions WHERE case_id=?", (cid,))
    db.ex("DELETE FROM case_stages WHERE case_id=?", (cid,))
    db.ex("DELETE FROM cases WHERE id=?", (cid,))
    db.ex("UPDATE events SET status='new', case_id=NULL WHERE case_id=?", (cid,))
    return {"ok": True}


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
    db.ex("UPDATE cases SET package_json=?, updated_at=? WHERE id=?", (v["package_json"], db.now(), cid))
    db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
          (cid, v["package_json"], f"Restored version from {v['note']}"[:200], db.now()))
    return {"ok": True}


@router.post("/api/cases/{cid}/share")
def share(cid: str, body: limits.ShareIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    token = (c["share_token"] or secrets.token_urlsafe(12)) if body.enabled else None
    db.ex("UPDATE cases SET share_token=?, share_teaching_note=? WHERE id=?",
          (token, int(body.include_teaching_note), cid))
    return {"share_url": f"{config.BASE_URL}/#/s/{token}" if token else None}


@router.get("/api/shared/{token}")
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


@router.get("/api/cases/{cid}/export")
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
