"""Background case generation so the professor can close the tab and come back.

One case is written at a time. Each finished stage is saved in case_stages, so trying again (or a
restart) continues from the first unfinished one. When the AI services are at their limit or down,
the case is set aside with an explanation and a time, and picked up again by a timer; the worker is
free in the meantime.
"""
import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import ai, config, db, demo, llm, mailer, research, settings

log = logging.getLogger("casewright.jobs")
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="casegen")

MIN_WAIT = 30
MAX_BACKOFF = 3600
MAX_WAIT = 26 * 3600     # daily limits reset within this
MAX_WAITS = 36           # in a row without finishing a stage: more than a day of trying

_lock = threading.Lock()
_queued: set[str] = set()
_timers: dict[str, threading.Timer] = {}
_waits: dict[str, int] = {}


class _Gone(Exception):
    """The case was deleted while it was being written."""


class _Disabled(Exception):
    """The owner's account was disabled."""


DISABLED_MESSAGE = "This case was stopped because the account was disabled."


def _disabled(user_id: str) -> bool:
    return bool(db.q1("SELECT 1 AS x FROM users WHERE id=? AND disabled=1", (user_id,)))


def _set(case_id: str, **fields) -> None:
    fields["updated_at"] = db.now()
    cols = ", ".join(f"{k}=?" for k in fields)
    db.ex(f"UPDATE cases SET {cols} WHERE id=?", (*fields.values(), case_id))


def _checkpoints(case_id: str) -> dict:
    return {r["stage"]: {"output": db.loads(r["output_json"]), "provider": r["provider"], "model": r["model"]}
            for r in db.q("SELECT * FROM case_stages WHERE case_id=?", (case_id,))}


def _save_checkpoint(case_id: str, stage: str, output, who: dict) -> None:
    with db.tx() as c:
        if not c.q1("SELECT id FROM cases WHERE id=?", (case_id,)):
            raise _Gone
        c.execute("""INSERT INTO case_stages (case_id,stage,output_json,provider,model,created_at)
                     VALUES (?,?,?,?,?,?) ON CONFLICT (case_id,stage) DO UPDATE SET output_json=excluded.output_json,
                     provider=excluded.provider, model=excluded.model, created_at=excluded.created_at""",
                  (case_id, stage, db.dumps(output), who.get("provider", ""), who.get("model", ""), db.now()))
    _waits.pop(case_id, None)  # progress was made


def _wait_and_retry(case_id: str, error: llm.AIError) -> bool:
    """Set the case aside until the AI services may work again. False if it has waited too often."""
    n = _waits.get(case_id, 0)
    if n >= MAX_WAITS:
        return False
    _waits[case_id] = n + 1
    delay = min(max(error.retry_after or 0, min(MIN_WAIT * 2 ** min(n, 10), MAX_BACKOFF)), MAX_WAIT)
    at = db.now() + delay
    why = ("The AI service has reached its usage limit." if error.kind == "rate_limit"
           else "The AI service is not responding.")
    _set(case_id, retry_at=at,
         notice=f"{why} Writing will continue by itself at about "
                f"{time.strftime('%H:%M UTC on %d %b', time.gmtime(at))}. Finished sections are saved; "
                "you can close this page.")
    _later(case_id, delay)
    return True


def _later(case_id: str, delay: float) -> None:
    timer = threading.Timer(delay, _enqueue, (case_id,))
    timer.daemon = True
    with _lock:
        old = _timers.pop(case_id, None)
        if old:
            old.cancel()
        _timers[case_id] = timer
    timer.start()


def _cancel_timer(case_id: str) -> None:
    with _lock:
        timer = _timers.pop(case_id, None)
    if timer:
        timer.cancel()


def run_case(case_id: str) -> None:
    case = db.q1("SELECT * FROM cases WHERE id=?", (case_id,))
    if not case or case["status"] not in ("queued", "running"):
        _waits.pop(case_id, None)
        return
    if _disabled(case["user_id"]):
        _fail(case_id, DISABLED_MESSAGE)
        return
    with llm.attribution(user_id=case["user_id"], case_id=case_id):
        _write(case_id, case)


def _write(case_id: str, case: dict) -> None:
    ctx = db.loads(case["context_json"], {})
    analysis = ctx.pop("_analysis", None)
    _set(case_id, status="running", error="", notice="", retry_at=None)

    def on_stage(key, label, pct):
        if not db.q1("SELECT id FROM cases WHERE id=?", (case_id,)):
            raise _Gone
        if _disabled(case["user_id"]):
            raise _Disabled
        _set(case_id, stage=label, progress=pct, notice="", retry_at=None)

    try:
        source = case["source_text"] or ""
        demo_run = settings.demo_mode()
        if case["source_kind"] == "event" and len(source) < 1500:
            on_stage("research", "Researching the news event", 5)
            if not demo_run:
                ev = db.loads(case["source_ref"] or "", {}) or {}
                source = research.research_event(ev.get("title", case["title"]), ev.get("url", ""), source)
                _set(case_id, source_text=source)
        if demo_run:
            pkg = demo.package(source, ctx, on_stage)
        else:
            pkg = ai.generate_package(source, ctx, on_stage, analysis=analysis,
                                      checkpoints=_checkpoints(case_id),
                                      on_checkpoint=lambda *a: _save_checkpoint(case_id, *a))
        title = pkg.get("blueprint", {}).get("title") or case["title"]
        pj = db.dumps(pkg)
        with db.tx() as c:
            if not c.q1("SELECT id FROM cases WHERE id=?", (case_id,)):
                raise _Gone
            _set(case_id, status="ready", stage="Done", progress=100, package_json=pj, title=title,
                 context_json=db.dumps(pkg.get("context", ctx)), notice="", retry_at=None)
            c.execute("INSERT INTO case_versions (case_id,package_json,note,created_at) VALUES (?,?,?,?)",
                      (case_id, pj, "First draft generated", db.now()))
            c.execute("DELETE FROM case_stages WHERE case_id=?", (case_id,))  # a later retry rewrites
        _waits.pop(case_id, None)
    except _Gone:
        db.ex("DELETE FROM case_stages WHERE case_id=?", (case_id,))
        _waits.pop(case_id, None)
        return
    except _Disabled:
        _fail(case_id, DISABLED_MESSAGE)  # finished stages are kept for Try again
        return
    except llm.AIError as e:
        if e.kind in ("rate_limit", "unavailable") and _wait_and_retry(case_id, e):
            return
        _fail(case_id, str(e))
        return
    except Exception:
        log.error("Case %s failed: %s", case_id, traceback.format_exc())
        _fail(case_id, "Something went wrong while writing the case. Please click Try again.")
        return

    try:  # the case is saved: a mail problem must not mark it as failed
        user = db.q1("SELECT * FROM users WHERE id=? AND disabled=0", (case["user_id"],))
        if user:
            mailer.notify(user, f"Your case is ready: {title}",
                          f"Your case \"{title}\" is ready to review.\n\nOpen it: {config.BASE_URL}/#/case/{case_id}",
                          link=f"#/case/{case_id}")
    except Exception as e:
        log.error("Case %s: notification failed: %s", case_id, e.__class__.__name__)


def _fail(case_id: str, message: str) -> None:
    _waits.pop(case_id, None)
    _set(case_id, status="failed", error=message, stage="Stopped", notice="", retry_at=None)


def _enqueue(case_id: str) -> None:
    _cancel_timer(case_id)
    with _lock:
        if case_id in _queued:
            return
        _queued.add(case_id)
    _pool.submit(_run_queued, case_id)


def _run_queued(case_id: str) -> None:
    with _lock:
        _queued.discard(case_id)
    try:
        run_case(case_id)
    except Exception:
        log.error("Case %s could not be run: %s", case_id, traceback.format_exc())


def submit(case_id: str) -> None:
    _waits.pop(case_id, None)
    _set(case_id, status="queued", stage="Waiting to start", progress=0, error="", notice="", retry_at=None)
    _enqueue(case_id)


def resume_interrupted() -> None:
    """Restart cases that were mid-generation when the server stopped or the host went to sleep.
    A case that was waiting for a limit keeps waiting until its time."""
    for c in db.q("SELECT id, retry_at FROM cases WHERE status IN ('queued','running') ORDER BY created_at"):
        delay = (c["retry_at"] or 0) - db.now()
        if delay > 0:
            _later(c["id"], min(delay, MAX_WAIT))
        else:
            _enqueue(c["id"])
