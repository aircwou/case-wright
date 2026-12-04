"""Settings an administrator can change while the app is running.

Values are read from the database on every call, so a change applies at once.
A value that was never saved falls back to its default (some defaults come from the environment).
"""
import os
import re

from . import config, db

REGISTRATION_MODES = ("invite", "domain", "open", "closed")
DEMO_MODES = ("auto", "on", "off")


def _choice(options):
    def check(v):
        if v not in options:
            raise ValueError(f"must be one of: {', '.join(options)}")
        return v
    return check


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


def _registration_default():
    v = os.getenv("CASEWRIGHT_REGISTRATION", "").strip().lower()
    return v if v in REGISTRATION_MODES else "invite"


# name: (default, validator)
SPEC = {
    "registration_mode": (_registration_default, _choice(REGISTRATION_MODES)),
    "allowed_email_domains": (lambda: [], _domains),
    "demo_mode": (lambda: "auto", _choice(DEMO_MODES)),
    # Usage limits, counted over a rolling 24 hours. 0 blocks the action.
    "limit_cases_per_user_day": (lambda: 5, _count),
    "limit_cases_global_day": (lambda: 20, _count),
    "limit_active_cases_per_user": (lambda: 2, _count),
    "limit_refines_per_user_day": (lambda: 20, _count),
    "limit_refines_global_day": (lambda: 100, _count),
    "limit_scans_per_user_day": (lambda: 5, _count),
    "limit_scans_global_day": (lambda: 30, _count),
    "limit_source_reads_per_user_day": (lambda: 30, _count),
    "limit_source_reads_global_day": (lambda: 100, _count),
}


def get(name: str):
    default, _ = SPEC[name]  # KeyError for unknown names: a programming error
    row = db.q1("SELECT value FROM settings WHERE key=?", (name,))
    value = db.loads(row["value"], default()) if row else default()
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
    from . import provider_store
    return not (provider_store.has_usable("writing") or config.has_ai_credentials())
