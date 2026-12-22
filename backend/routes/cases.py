"""Method 1: sources, cases, versions, sharing and Word export."""
import re
import secrets
import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from ..cases import ai, case_store, demo, evidence, export, jobs, materials
from ..accounts import auth
from .. import config
from ..core import db, settings
from ..sources import ingest, research
from ..web import limits, security
from ..ai_services import llm
from .access import own_case as _own_case

router = APIRouter()

# Storage limits, so that saving over and over cannot fill a small database.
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
        case_store.insert_queued(cid, user["id"], title, body.source_kind, body.source_ref, body.source_text, ctx)
        for kind in dict.fromkeys(body.materials):  # over a limit: the case is not created either
            with security.quota("material", user["id"]):
                db.ex("INSERT INTO case_materials (case_id,kind,status,created_at,updated_at) VALUES (?,?,?,?,?)",
                      (cid, kind, "pending", t, t))
    jobs.submit(cid)
    return {"id": cid}


def _case_out(c: dict, full=True) -> dict:
    out = {k: c[k] for k in ("id", "title", "status", "stage", "progress", "error", "source_kind", "source_ref",
                             "created_at", "updated_at", "share_teaching_note", "notice")}
    out["context"] = {k: v for k, v in db.loads(c["context_json"], {}).items() if not k.startswith("_")}
    out["share_url"] = f"{config.BASE_URL}/#/s/{c['share_token']}" if c["share_token"] else None
    out["share_cards"] = c["share_cards"]
    out["share_infographic"] = c["share_infographic"]
    out["share_snapshot"] = c["share_snapshot"]
    out["reviewed_at"] = db.loads(c["context_json"], {}).get("_reviewed")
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


@router.put("/api/cases/{cid}")
def save_case(cid: str, body: limits.SaveIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    if c["status"] != "ready":
        raise HTTPException(400, "This case is still being written.")
    security.rate_limit(f"save:{user['id']}", SAVES_PER_10_MINUTES, 600)
    pj = db.dumps(body.package)
    blueprint = body.package.get("blueprint")
    title = body.title or (blueprint.get("title") if isinstance(blueprint, dict) else "") or c["title"]
    case_store.store_package(user["id"], cid, pj, body.note, str(title)[:200])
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
        case_store.store_package(user["id"], cid, db.dumps(latest), f"AI revision of {body.part}: {body.instruction[:120]}",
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
    case_store.delete(cid)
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
    case_store.store_package(user["id"], cid, v["package_json"], f"Restored version from {v['note']}")
    return {"ok": True}


@router.post("/api/cases/{cid}/share")
def share(cid: str, body: limits.ShareIn, user=Depends(auth.current_user)):
    c = _own_case(cid, user)
    token = (c["share_token"] or secrets.token_urlsafe(12)) if body.enabled else None
    db.ex("UPDATE cases SET share_token=?, share_teaching_note=?, share_cards=?, share_infographic=?, share_snapshot=? WHERE id=?",
          (token, int(body.include_teaching_note), int(body.include_cards), int(body.include_infographic),
           int(body.include_snapshot), cid))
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
    if c["share_snapshot"]:
        overview = _material_content(c["id"], "snapshot")
        if overview:
            out["snapshot"] = overview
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
            "content": db.loads(r["content_json"]), "can_undo": bool(r.get("previous_json")),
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
        if case_store.stored_chars(user["id"]) >= case_store.MAX_STORED_CHARS:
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


MATERIAL_LISTS = {"cards": ("cards",), "classroom": ("quiz", "activities")}


@router.delete("/api/cases/{cid}/materials/{kind}/items/{name}/{index}")
def remove_material_item(cid: str, kind: str, name: str, index: int, user=Depends(auth.current_user)):
    """Take one study card, quiz question or activity out of a material. The material before is kept for Undo."""
    _own_case(cid, user)
    if name not in MATERIAL_LISTS.get(kind, ()):
        raise HTTPException(404, "That part cannot be removed.")
    with db.tx(lock="quota:material"):
        row = db.q1("SELECT status, content_json FROM case_materials WHERE case_id=? AND kind=?", (cid, kind))
        content = db.loads(row["content_json"]) if row else None
        items = (content or {}).get(name)
        if not isinstance(items, list) or not 0 <= index < len(items):
            raise HTTPException(404, "That item is no longer there. Refresh the page.")
        if len(items) <= 1:
            raise HTTPException(400, "A material needs at least one of these. Regenerate it instead.")
        before = row["content_json"]
        del items[index]
        db.ex("UPDATE case_materials SET content_json=?, previous_json=?, updated_at=? WHERE case_id=? AND kind=?",
              (db.dumps(content), before, db.now(), cid, kind))
    return {"ok": True}


@router.post("/api/cases/{cid}/materials/{kind}/undo")
def undo_material(cid: str, kind: str, user=Depends(auth.current_user)):
    """Bring back the version of a material from before its last change (and make that change the new undo)."""
    _own_case(cid, user)
    if kind not in materials.KINDS:
        raise HTTPException(404, "Unknown material.")
    with db.tx(lock="quota:material"):
        row = db.q1("SELECT status, content_json, previous_json FROM case_materials WHERE case_id=? AND kind=?", (cid, kind))
        if not row or not row["previous_json"]:
            raise HTTPException(400, "There is nothing to undo.")
        if row["status"] in ("queued", "running"):
            raise HTTPException(409, "It is being written now. Try again when it has finished.")
        db.ex("UPDATE case_materials SET content_json=?, previous_json=?, updated_at=? WHERE case_id=? AND kind=?",
              (row["previous_json"], row["content_json"], db.now(), cid, kind))
    return {"ok": True}


@router.post("/api/cases/{cid}/reviewed")
def mark_reviewed(cid: str, body: limits.ReviewedIn, user=Depends(auth.current_user)):
    """The professor's own note that they have read the AI draft. It changes nothing for students."""
    c = _own_case(cid, user)
    ctx = db.loads(c["context_json"], {})
    if body.reviewed:
        ctx["_reviewed"] = db.now()
    else:
        ctx.pop("_reviewed", None)
    db.ex("UPDATE cases SET context_json=? WHERE id=?", (db.dumps(ctx), cid))
    return {"reviewed_at": ctx.get("_reviewed")}


# --------------------------------------------------------------------------- anonymous totals for a student link

def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _shared_case(token: str) -> dict:
    c = db.q1("""SELECT c.id FROM cases c JOIN users u ON u.id=c.user_id
                 WHERE c.share_token=? AND c.status='ready' AND u.disabled=0""", (token,))
    if not c:
        raise HTTPException(404, "This case link is no longer active.")
    return c


@router.post("/api/shared/{token}/hit")
def shared_hit(token: str, body: limits.HitIn):
    """Count one page being opened. Only a total per case, day and page is kept: no cookie, address or name."""
    c = _shared_case(token)
    security.rate_limit(f"hit:{c['id']}", 3000, 3600)
    db.ex("""INSERT INTO share_hits (case_id,day,page,n) VALUES (?,?,?,1)
             ON CONFLICT (case_id,day,page) DO UPDATE SET n = share_hits.n + 1""", (c["id"], _today(), body.page))
    return {"ok": True}


@router.post("/api/shared/{token}/clear")
def shared_clear(token: str, body: limits.ClearIn):
    """A student's answer to "Was this clear?", kept only as a count."""
    c = _shared_case(token)
    security.rate_limit(f"clear:{c['id']}", 300, 3600)
    db.ex("""INSERT INTO share_clear (case_id,day,clear,n) VALUES (?,?,?,1)
             ON CONFLICT (case_id,day,clear) DO UPDATE SET n = share_clear.n + 1""", (c["id"], _today(), int(body.clear)))
    return {"ok": True}


@router.get("/api/cases/{cid}/usage")
def link_usage(cid: str, user=Depends(auth.current_user)):
    """Totals for the professor: opens per day for two weeks, pages opened, and "was this clear?" answers."""
    _own_case(cid, user)
    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 13 * 86400))
    hits = db.q("SELECT day, page, n FROM share_hits WHERE case_id=? AND day>=?", (cid, since))
    clear = db.q("SELECT clear, n FROM share_clear WHERE case_id=?", (cid,))
    days: dict[str, int] = {}
    pages: dict[str, int] = {}
    for h in hits:
        if h["page"] == "open":
            days[h["day"]] = days.get(h["day"], 0) + h["n"]
        else:
            pages[h["page"]] = pages.get(h["page"], 0) + h["n"]
    return {"days": [{"day": d, "opens": days[d]} for d in sorted(days)], "pages": pages,
            "opens": sum(days.values()), "clear_yes": sum(x["n"] for x in clear if x["clear"]),
            "clear_no": sum(x["n"] for x in clear if not x["clear"])}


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
              "roleplay": "-role-play", "classroom": "-classroom", "snapshot": "-overview"}.get(part, "")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{slug}{suffix}.docx"'})
