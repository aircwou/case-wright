"""Method 2: watchlists, case ideas (events) and the notification inbox."""
from fastapi import APIRouter, Depends, HTTPException

from .. import auth, db, ingest, jobs, limits, llm, monitor, security

router = APIRouter()

# The scheduled scan has no usage limit, so the number of watchlists it works through is capped.
MAX_WATCHLISTS = 10


def _clean_list(xs):
    return [x.strip() for x in xs if x and x.strip()][:20]


def _watch_out(w):
    return {**w, "industries": db.loads(w["industries"], []), "keywords": db.loads(w["keywords"], []),
            "regions": db.loads(w["regions"], []), "feeds": db.loads(w["feeds"], []), "active": bool(w["active"]),
            "new_events": db.q1("SELECT COUNT(*) n FROM events WHERE watchlist_id=? AND status='new'", (w["id"],))["n"]}


@router.get("/api/watchlists")
def list_watch(user=Depends(auth.current_user)):
    return [_watch_out(w) for w in db.q("SELECT * FROM watchlists WHERE user_id=? ORDER BY created_at", (user["id"],))]


@router.post("/api/watchlists")
def create_watch(body: limits.WatchIn, user=Depends(auth.current_user)):
    if not body.industries and not body.keywords:
        raise HTTPException(400, "Add at least one industry or keyword to watch.")
    feeds = [f for f in _clean_list(body.feeds) if f.startswith(("http://", "https://"))]
    wid = db.new_id()
    with db.tx(lock=f"quota:watchlist:{user['id']}"):
        if db.q1("SELECT COUNT(*) n FROM watchlists WHERE user_id=?", (user["id"],))["n"] >= MAX_WATCHLISTS:
            raise HTTPException(400, f"You can have up to {MAX_WATCHLISTS} watchlists. Delete one to add another.")
        db.ex("""INSERT INTO watchlists (id,user_id,name,industries,keywords,regions,feeds,min_score,active,created_at)
                 VALUES (?,?,?,?,?,?,?,?,?,?)""",
              (wid, user["id"], body.name, db.dumps(_clean_list(body.industries)),
               db.dumps(_clean_list(body.keywords)), db.dumps(_clean_list(body.regions)), db.dumps(feeds),
               body.min_score, int(body.active), db.now()))
    return {"id": wid}


@router.put("/api/watchlists/{wid}")
def update_watch(wid: str, body: limits.WatchIn, user=Depends(auth.current_user)):
    if not db.q1("SELECT id FROM watchlists WHERE id=? AND user_id=?", (wid, user["id"])):
        raise HTTPException(404, "Watchlist not found.")
    feeds = [f for f in _clean_list(body.feeds) if f.startswith(("http://", "https://"))]
    db.ex("""UPDATE watchlists SET name=?, industries=?, keywords=?, regions=?, feeds=?, min_score=?, active=? WHERE id=?""",
          (body.name, db.dumps(_clean_list(body.industries)), db.dumps(_clean_list(body.keywords)),
           db.dumps(_clean_list(body.regions)), db.dumps(feeds), body.min_score, int(body.active), wid))
    return {"ok": True}


@router.delete("/api/watchlists/{wid}")
def delete_watch(wid: str, user=Depends(auth.current_user)):
    db.ex("DELETE FROM watchlists WHERE id=? AND user_id=?", (wid, user["id"]))
    db.ex("DELETE FROM events WHERE watchlist_id=? AND user_id=? AND status!='drafted'", (wid, user["id"]))
    return {"ok": True}


@router.post("/api/watchlists/{wid}/scan")
def scan_now(wid: str, user=Depends(auth.current_user)):
    w = db.q1("SELECT * FROM watchlists WHERE id=? AND user_id=?", (wid, user["id"]))
    if not w:
        raise HTTPException(404, "Watchlist not found.")
    with security.slow_slot("read", user["id"]):
        with security.quota("scan", user["id"]):
            pass
        try:
            with llm.attribution(user_id=user["id"]):
                flagged = monitor.scan_watchlist(w)
        except monitor.FeedError as e:
            raise HTTPException(502, str(e))
    return {"flagged": len(flagged)}


@router.get("/api/events")
def list_events(status: str = "new", user=Depends(auth.current_user)):
    return db.q("""SELECT e.*, w.name watchlist FROM events e LEFT JOIN watchlists w ON w.id=e.watchlist_id
                   WHERE e.user_id=? AND e.status=? ORDER BY e.score DESC, e.created_at DESC LIMIT 200""",
                (user["id"], status))


@router.post("/api/topics/suggest")
def suggest(body: limits.TopicIn, user=Depends(auth.current_user)):
    """Start from a topic: read the latest news about it and suggest three case ideas to write."""
    with security.slow_slot("read", user["id"]):
        with security.quota("source_read", user["id"]):
            pass  # counted before the work, whether or not it finds anything
        try:
            with llm.attribution(user_id=user["id"]):
                found = monitor.suggest_ideas(body.topic.strip(), body.region.strip())
        except monitor.FeedError as e:
            raise HTTPException(502, str(e))
    return {"ideas": found}


@router.post("/api/events/{eid}/dismiss")
def dismiss(eid: str, user=Depends(auth.current_user)):
    db.ex("UPDATE events SET status='dismissed' WHERE id=? AND user_id=?", (eid, user["id"]))
    return {"ok": True}


@router.post("/api/events/{eid}/draft")
def draft_from_event(eid: str, body: limits.DraftIn, user=Depends(auth.current_user)):
    """'Draft as case': read the article (or research the event) and start generation."""
    e = db.q1("SELECT * FROM events WHERE id=? AND user_id=?", (eid, user["id"]))
    if not e:
        raise HTTPException(404, "Event not found.")
    if e["case_id"] and db.q1("SELECT id FROM cases WHERE id=?", (e["case_id"],)):
        return {"id": e["case_id"]}
    security.check_quota("case", user["id"])  # refuse before fetching anything
    text = f"{e['title']}\n\n{e['summary'] or ''}\n\nSuggested dilemma: {e['dilemma'] or ''}"
    kind, ref = "event", db.dumps({"title": e["title"], "url": e["url"]})
    with security.slow_slot("read", user["id"]):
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
    with db.tx(lock="quota:case"):
        # The article took a while to read: another request may have drafted this event meanwhile.
        now_event = db.q1("SELECT case_id FROM events WHERE id=?", (eid,))
        if now_event and now_event["case_id"] and db.q1("SELECT id FROM cases WHERE id=?", (now_event["case_id"],)):
            return {"id": now_event["case_id"]}
        with security.quota("case", user["id"]):
            db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_ref,source_text,context_json,
                     created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                  (cid, user["id"], e["title"][:200], "queued", kind, ref, text, db.dumps(ctx), t, t))
            db.ex("UPDATE events SET status='drafted', case_id=? WHERE id=?", (cid, eid))
    jobs.submit(cid)
    return {"id": cid}


# ============================================================ notifications

@router.get("/api/notifications")
def notifications(user=Depends(auth.current_user)):
    return db.q("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 100", (user["id"],))


@router.post("/api/notifications/read")
def mark_read(user=Depends(auth.current_user)):
    db.ex("UPDATE notifications SET read=1 WHERE user_id=?", (user["id"],))
    return {"ok": True}
