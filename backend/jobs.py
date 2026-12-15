"""Background generation of cases and their learning materials, so the professor can close the tab and come back.

One case is written at a time. Each finished stage is saved in case_stages, so trying again (or a
restart) continues from the first unfinished one. When the AI services are at their limit or down,
the case is set aside with an explanation and a time, and picked up again by a timer; the worker is
free in the meantime. Learning materials use the same worker, one job each ("<case id>/<kind>"),
so that one failing leaves the others and the case alone.
"""
import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from . import ai, config, db, demo, llm, mailer, materials, research, settings

log = logging.getLogger("casewright.jobs")
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="casegen")
# Case Arena has its own pools: a game plan must not wait behind case writing, and a class of 100 answers
# must not be scored one at a time.
_task_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="arena-task")
_eval_pool = ThreadPoolExecutor(max_workers=max(1, config.ARENA_EVAL_WORKERS), thread_name_prefix="arena-eval")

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


def _wait_and_retry(key: str, error: llm.AIError, save: Callable, what: str) -> bool:
    """Set a job aside until the AI services may work again. False if it has waited too often.
    `save(retry_at, notice)` records it."""
    n = _waits.get(key, 0)
    if n >= MAX_WAITS:
        return False
    _waits[key] = n + 1
    delay = min(max(error.retry_after or 0, min(MIN_WAIT * 2 ** min(n, 10), MAX_BACKOFF)), MAX_WAIT)
    at = db.now() + delay
    why = ("The AI service has reached its usage limit." if error.kind == "rate_limit"
           else "The AI service is not responding.")
    save(at, f"{why} Writing will continue by itself at about "
             f"{time.strftime('%H:%M UTC on %d %b', time.gmtime(at))}. {what}")
    _later(key, delay)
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
            # Materials asked for with the case can start now that there is a case to make them from.
            wanted = [r["kind"] for r in c.q(
                "SELECT kind FROM case_materials WHERE case_id=? AND status='pending'", (case_id,))]
            c.execute("UPDATE case_materials SET status='queued' WHERE case_id=? AND status='pending'", (case_id,))
        _waits.pop(case_id, None)
        for kind in wanted:
            _enqueue(f"{case_id}/{kind}")
        try:  # a game plan for the class, drafted in the background; never fails the case
            from . import arena_session
            arena_session.auto_draft(case_id)
        except Exception:
            log.error("Could not draft a Case Arena game for %s: %s", case_id, traceback.format_exc())
    except _Gone:
        db.ex("DELETE FROM case_stages WHERE case_id=?", (case_id,))
        _waits.pop(case_id, None)
        return
    except _Disabled:
        _fail(case_id, DISABLED_MESSAGE)  # finished stages are kept for Try again
        return
    except llm.AIError as e:
        if e.kind in ("rate_limit", "unavailable") and _wait_and_retry(
                case_id, e, lambda at, notice: _set(case_id, retry_at=at, notice=notice),
                "Finished sections are saved; you can close this page."):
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


def _set_material(case_id: str, kind: str, **fields) -> None:
    fields["updated_at"] = db.now()
    cols = ", ".join(f"{k}=?" for k in fields)
    db.ex(f"UPDATE case_materials SET {cols} WHERE case_id=? AND kind=?", (*fields.values(), case_id, kind))


def run_material(case_id: str, kind: str) -> None:
    key = f"{case_id}/{kind}"
    row = db.q1("SELECT status FROM case_materials WHERE case_id=? AND kind=?", (case_id, kind))
    case = db.q1("SELECT * FROM cases WHERE id=?", (case_id,))
    if not row or not case or row["status"] not in ("queued", "running"):
        _waits.pop(key, None)
        return

    def fail(message: str) -> None:
        _waits.pop(key, None)
        _set_material(case_id, kind, status="failed", error=message, notice="", retry_at=None)

    if _disabled(case["user_id"]):
        fail("This was stopped because the account was disabled.")
        return
    if case["status"] != "ready":  # the case is being written again: follow it
        _set_material(case_id, kind, status="pending", notice="", retry_at=None)
        return
    _set_material(case_id, kind, status="running", error="", notice="", retry_at=None)
    try:
        package = db.loads(case["package_json"], {})
        who = {"provider": "", "model": ""}
        if settings.demo_mode():
            content = demo.materials(kind, package)
        else:
            llm.answered_by.set(None)
            with llm.attribution(user_id=case["user_id"], case_id=case_id):
                content = materials.generate(kind, package, db.loads(case["context_json"], {}))
            who = llm.answered_by.get() or who
        _set_material(case_id, kind, status="ready", content_json=db.dumps(content),
                      source_hash=materials.source_hash(package), **who)
        _waits.pop(key, None)
    except llm.AIError as e:
        if e.kind in ("rate_limit", "unavailable") and _wait_and_retry(
                key, e, lambda at, notice: _set_material(case_id, kind, status="queued", retry_at=at, notice=notice),
                "You can close this page."):
            return
        fail(str(e))
    except Exception:
        log.error("Case %s: %s could not be made: %s", case_id, kind, traceback.format_exc())
        fail("Something went wrong while writing this. Please try again.")


def submit_material(case_id: str, kind: str) -> None:
    """Start a row already marked queued."""
    _waits.pop(f"{case_id}/{kind}", None)
    _enqueue(f"{case_id}/{kind}")


def _enqueue(case_id: str) -> None:
    _cancel_timer(case_id)
    with _lock:
        if case_id in _queued:
            return
        _queued.add(case_id)
    _pool.submit(_run_queued, case_id)


def _run_queued(key: str) -> None:
    with _lock:
        _queued.discard(key)
    case_id, _, kind = key.partition("/")
    try:
        if kind:
            run_material(case_id, kind)
        else:
            run_case(case_id)
    except Exception:
        log.error("Job %s could not be run: %s", key, traceback.format_exc())


def _guarded(fn: Callable, *args) -> None:
    try:
        fn(*args)
    except Exception:
        log.error("Arena job %s failed: %s", getattr(fn, "__name__", "?"), traceback.format_exc())


def submit_task(fn: Callable, *args) -> None:
    """Run a Case Arena background task (game plan, debrief)."""
    _task_pool.submit(_guarded, fn, *args)


def submit_eval(fn: Callable, score_id: str) -> None:
    """Score one Case Arena answer on the scoring pool."""
    _eval_pool.submit(_guarded, fn, score_id)


def submit_eval_later(fn: Callable, score_id: str, delay: float) -> None:
    timer = threading.Timer(delay, submit_eval, (fn, score_id))
    timer.daemon = True
    timer.start()


def submit(case_id: str) -> None:
    _waits.pop(case_id, None)
    _set(case_id, status="queued", stage="Waiting to start", progress=0, error="", notice="", retry_at=None)
    _enqueue(case_id)


def resume_interrupted() -> None:
    """Restart cases that were mid-generation when the server stopped or the host went to sleep.
    A case that was waiting for a limit keeps waiting until its time."""
    waiting = db.q("SELECT id, retry_at FROM cases WHERE status IN ('queued','running') ORDER BY created_at")
    waiting += [{"id": f"{m['case_id']}/{m['kind']}", "retry_at": m["retry_at"]} for m in db.q(
        "SELECT case_id, kind, retry_at FROM case_materials WHERE status IN ('queued','running') "
        "ORDER BY created_at")]
    for c in waiting:
        delay = (c["retry_at"] or 0) - db.now()
        if delay > 0:
            _later(c["id"], min(delay, MAX_WAIT))
        else:
            _enqueue(c["id"])
    from . import arena_session   # games being drafted and answers waiting to be scored
    for g in db.q("SELECT id FROM arena_sessions WHERE status='generating'"):
        submit_task(arena_session.blueprint_job, g["id"], None)
    for sc in db.q("SELECT id FROM arena_scores WHERE status='pending'"):
        submit_eval(arena_session.evaluate_job, sc["id"])
    from . import quiz   # live quizzes whose questions were being written
    quiz.resume_interrupted()
