"""Settings an administrator can change while the app is running.

All saved values are read together and kept for a few seconds (one database round trip instead of
one per setting). A change made here applies at once; one made in another process within
CACHE_SECONDS later.
A value that was never saved falls back to its default (some defaults come from the environment).
"""
import os
import re
import time

from .. import config
from . import db

REGISTRATION_MODES = ("invite", "domain", "open", "closed")
DEMO_MODES = ("auto", "on", "off")
# The steps of case writing that can each have their own provider order.
JOBS = {
    "reading": "Reading the source",
    "planning": "Planning the case",
    "drafting": "Case text and teaching note",
    "exhibits": "Stakeholders and exhibits",
    "checking": "Quality check",
    "visual": "Visuals (infographics)",
    "arena": "Case Arena (game design, scoring and debrief)",
}


def _choice(options):
    def check(v):
        if v not in options:
            raise ValueError(f"must be one of: {', '.join(options)}")
        return v
    return check


def _flag(v):
    if not isinstance(v, bool):
        raise ValueError("must be true or false")
    return v


def _count(v):
    if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 1_000_000:
        raise ValueError("must be a whole number between 0 and 1000000")
    return v


def _domains(v):
    if not isinstance(v, list) or len(v) > 100:
        raise ValueError("must be a list of at most 100 domains")
    out = []
    for d in v:
        d = str(d).strip().lower().lstrip("@")
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d):
            raise ValueError(f"'{d[:100]}' is not a domain such as university.edu")
        out.append(d)
    return out


# These two avoid all(), which this module redefines below.
def _job_routes(v):
    if not isinstance(v, dict) or set(v) - set(JOBS):
        raise ValueError(f"must map these jobs to provider lists: {', '.join(JOBS)}")
    for ids in v.values():
        if (not isinstance(ids, list) or len(ids) > 100 or any(not isinstance(i, str) or len(i) > 64 for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("each job needs a list of providers without repeats")
    return {job: ids for job, ids in v.items() if ids}


def _provider_budgets(v):
    if (not isinstance(v, dict) or len(v) > 200 or any(len(str(k)) > 64 for k in v)
            or any(not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 1_000_000 for n in v.values())):
        raise ValueError("must map providers to a daily limit between 1 and 1000000")
    return v


def _registration_default():
    v = os.getenv("CASEWRIGHT_REGISTRATION", "").strip().lower()
    return v if v in REGISTRATION_MODES else "invite"


# name: (default, validator)
SPEC = {
    "registration_mode": (_registration_default, _choice(REGISTRATION_MODES)),
    "allowed_email_domains": (lambda: [], _domains),
    "demo_mode": (lambda: "auto", _choice(DEMO_MODES)),
    # Off: no email is sent (invitations, temporary passwords, alerts). The in-app inbox still works.
    "email_enabled": (lambda: True, _flag),
    # Which providers each job tries first (by id); the case writing order is the backup.
    "job_routes": (lambda: {}, _job_routes),
    # Requests a provider may be sent in a rolling 24 hours (by id). No entry: no limit.
    "provider_budgets": (lambda: {}, _provider_budgets),
    # Usage limits, counted over a rolling 24 hours. 0 blocks the action.
    "limit_cases_per_user_day": (lambda: 5, _count),
    "limit_cases_global_day": (lambda: 20, _count),
    "limit_active_cases_per_user": (lambda: 2, _count),
    "limit_refines_per_user_day": (lambda: 20, _count),
    "limit_refines_global_day": (lambda: 100, _count),
    # One per learning material generated (study cards, role-play or classroom materials).
    "limit_materials_per_user_day": (lambda: 15, _count),
    "limit_materials_global_day": (lambda: 60, _count),
    # One per Case Arena game plan designed on request (the plan drafted automatically with each case is not counted).
    "limit_arena_per_user_day": (lambda: 10, _count),
    "limit_arena_global_day": (lambda: 40, _count),
    # One per live quiz written (and per single question rewritten).
    "limit_quiz_per_user_day": (lambda: 30, _count),
    "limit_quiz_global_day": (lambda: 120, _count),
    "limit_scans_per_user_day": (lambda: 5, _count),
    "limit_scans_global_day": (lambda: 30, _count),
    "limit_source_reads_per_user_day": (lambda: 30, _count),
    "limit_source_reads_global_day": (lambda: 100, _count),
}


CACHE_SECONDS = 10
_cache: tuple[float, dict] | None = None


def clear_cache() -> None:
    global _cache
    _cache = None


db.on_reset(clear_cache)


def _saved() -> dict:
    """Every saved value, as stored text."""
    global _cache
    cache = _cache
    if cache is None or time.monotonic() - cache[0] > CACHE_SECONDS:
        cache = (time.monotonic(), {r["key"]: r["value"] for r in db.q("SELECT key, value FROM settings")})
        _cache = cache
    return cache[1]


def get(name: str):
    default, _ = SPEC[name]  # KeyError for unknown names: a programming error
    raw = _saved().get(name)
    value = db.loads(raw, default()) if raw is not None else default()
    if name == "registration_mode" and value == "domain" and not config.domain_registration_allowed():
        return "invite"  # a saved or default "domain" must not open registration by itself
    return value


def all() -> dict:
    return {name: get(name) for name in SPEC}


def update(changes: dict, actor_id: str = "") -> dict:
    """Validate every change, then save them together. Raises ValueError with a plain message."""
    clean = {}
    for name, value in changes.items():
        if name not in SPEC:
            raise ValueError(f"Unknown setting: {str(name)[:60]}")
        try:
            clean[name] = SPEC[name][1](value)
        except ValueError as e:
            raise ValueError(f"{name}: {e}")
    with db.tx() as c:
        for name, value in clean.items():
            c.execute("""INSERT INTO settings (key,value,updated_at,updated_by) VALUES (?,?,?,?)
                         ON CONFLICT (key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at,
                         updated_by=excluded.updated_by""", (name, db.dumps(value), db.now(), actor_id))
    clear_cache()
    return all()


def demo_mode() -> bool:
    """Demo mode returns sample content instead of calling an AI service.

    Order: the admin setting ("on"/"off"), then CASEWRIGHT_DEMO_MODE ("1"/"0"), then automatic:
    demo only when there is neither a usable writing provider nor Anthropic credentials.
    """
    mode = get("demo_mode")
    if mode != "auto":
        return mode == "on"
    flag = os.getenv("CASEWRIGHT_DEMO_MODE")
    if flag:
        return flag == "1"
    from ..ai_services import provider_store
    return not (provider_store.has_usable("writing") or config.has_ai_credentials())
