"""Background case generation so the professor can close the tab and come back."""
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import ai, config, db, demo, mailer, settings

log = logging.getLogger("casewright.jobs")
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="casegen")


def _set(case_id: str, **fields) -> None:
    fields["updated_at"] = db.now()
    cols = ", ".join(f"{k}=?" for k in fields)
    db.ex(f"UPDATE cases SET {cols} WHERE id=?", (*fields.values(), case_id))


def run_case(case_id: str) -> None:
    case = db.q1("SELECT * FROM cases WHERE id=?", (case_id,))
    if not case:
        return
    ctx = db.loads(case["context_json"], {})
    analysis = ctx.pop("_analysis", None)
    _set(case_id, status="running", error="", progress=2, stage="Starting")

    def on_stage(key, label, pct):
        _set(case_id, stage=label, progress=pct)

    try:
        source = case["source_text"] or ""
        if case["source_kind"] == "event" and len(source) < 1500:
            on_stage("research", "Researching the news event", 5)
            if not settings.demo_mode():
                ev = db.loads(case["source_ref"] or "", {}) or {}
                source = ai.research_event(ev.get("title", case["title"]), ev.get("url", ""), source)
                _set(case_id, source_text=source)
        if settings.demo_mode():
            pkg = demo.package(source, ctx, on_stage)
        else:
            pkg = ai.generate_package(source, ctx, on_stage, analysis=analysis)
        title = pkg.get("blueprint", {}).get("title") or case["title"]
        pj = db.dumps(pkg)
        _set(case_id, status="ready", stage="Done", progress=100, package_json=pj, title=title,
             context_json=db.dumps(pkg.get("context", ctx)))
        db.ex("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
              (case_id, pj, "First draft generated", db.now()))
        user = db.q1("SELECT * FROM users WHERE id=?", (case["user_id"],))
        if user:
            mailer.notify(user, f"Your case is ready: {title}",
                          f"Your case \"{title}\" is ready to review.\n\nOpen it: {config.BASE_URL}/#/case/{case_id}",
                          link=f"#/case/{case_id}")
    except ai.AIError as e:
        _set(case_id, status="failed", error=str(e), stage="Stopped")
    except Exception as e:
        log.error("Case %s failed: %s", case_id, traceback.format_exc())
        _set(case_id, status="failed", error="Something went wrong while writing the case. Please click Try again.",
             stage="Stopped")


def submit(case_id: str) -> None:
    db.ex("UPDATE cases SET status='queued', stage='Waiting to start', progress=0 WHERE id=?", (case_id,))
    _pool.submit(run_case, case_id)


def resume_interrupted() -> None:
    """Restart cases that were mid-generation when the server stopped."""
    for c in db.q("SELECT id FROM cases WHERE status IN ('queued','running')"):
        submit(c["id"])
