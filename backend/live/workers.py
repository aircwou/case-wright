"""Background pools for the class games. Case writing has its own queue in jobs.py."""
from __future__ import annotations

import logging
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .. import config

log = logging.getLogger("casewright.jobs")

# Case Arena has its own pools: a game plan must not wait behind case writing, and a class of 100 answers
# must not be scored one at a time.
_task_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="arena-task")
_eval_pool = ThreadPoolExecutor(max_workers=max(1, config.ARENA_EVAL_WORKERS), thread_name_prefix="arena-eval")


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
