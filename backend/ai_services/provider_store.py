"""AI provider records. Read at call time, so changes apply to the next AI call.

API keys are write-only: they are encrypted at rest, and only chain() / config_for() (used to
make AI calls) ever hold a decrypted key. Every other function returns the public form.
"""
import logging
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .. import config
from ..core import crypto, db, settings

log = logging.getLogger("casewright.providers")

TASKS = ("writing", "screening")

# Only "custom" lets the administrator choose the address.
PRESETS = {
    "openrouter": {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1"},
    "gemini": {"name": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai"},
    "groq": {"name": "Groq", "base_url": "https://api.groq.com/openai/v1"},
    "anthropic": {"name": "Anthropic (paid)", "base_url": "https://api.anthropic.com"},
    "custom": {"name": "Custom (OpenAI-compatible)", "base_url": ""},
}


@dataclass(frozen=True)
class ProviderConfig:
    """Everything an adapter needs. Never log, serialise or return this object."""
    id: str
    name: str
    kind: str
    base_url: str
    model: str
    api_key: str = field(repr=False)
    max_input_chars: int | None = None
    max_output_tokens: int | None = None


def presets() -> list[dict]:
    return [{"kind": k, **v} for k, v in PRESETS.items()]


def _public(r: dict) -> dict:
    out = {k: r[k] for k in ("id", "name", "kind", "base_url", "model_writing", "model_screening", "writing_priority",
                             "screening_priority", "key_last4", "max_input_chars", "max_output_tokens",
                             "last_test_at", "last_test_error", "created_at", "updated_at")}
    out["daily_limit"] = settings.get("provider_budgets").get(r["id"])
    out["enabled"] = bool(r["enabled"])
    out["has_key"] = bool(r["api_key_enc"])
    out["last_test_ok"] = None if r["last_test_ok"] is None else bool(r["last_test_ok"])
    return out


def list_providers() -> list[dict]:
    return [_public(r) for r in db.q("SELECT * FROM ai_providers ORDER BY created_at, id")]


def get_provider(pid: str) -> dict | None:
    r = db.q1("SELECT * FROM ai_providers WHERE id=?", (pid,))
    return _public(r) if r else None


def _context(pid: str, base_url: str) -> str:
    return f"provider:{pid}:{base_url}"


def _check_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment or len(url) > 300:
        raise ValueError("A custom provider address must be a plain https:// address.")
    return url


def _text(data, key, default, limit, required=False) -> str:
    v = data.get(key, default)
    v = "" if v is None else str(v).strip()
    if len(v) > limit or any(ch < " " for ch in v):
        raise ValueError(f"{key} is too long or contains control characters.")
    if required and not v:
        raise ValueError(f"{key} is required.")
    return v


def _opt_int(data, key, current, lo, hi):
    v = data.get(key, current)
    if v is None:
        return None
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise ValueError(f"{key} must be a whole number between {lo} and {hi}, or empty.")
    return v


_FIELDS = {"name", "kind", "base_url", "api_key", "model_writing", "model_screening", "writing_priority",
           "screening_priority", "enabled", "max_input_chars", "max_output_tokens"}


def _validated(data: dict, current: dict) -> dict:
    unknown = set(data) - _FIELDS
    if unknown:
        raise ValueError(f"Unknown field: {sorted(unknown)[0][:60]}")
    kind = current.get("kind") or data.get("kind")
    if kind not in PRESETS:
        raise ValueError("Choose a provider type.")
    if current and data.get("kind", kind) != kind:
        raise ValueError("The provider type can't be changed. Add a new provider instead.")
    if kind == "custom":
        base_url = _check_url(data.get("base_url", current.get("base_url")))
    else:
        base_url = PRESETS[kind]["base_url"]  # fixed, so a stored key cannot be redirected
    return {
        "name": _text(data, "name", current.get("name") or PRESETS[kind]["name"], 80, required=True),
        "kind": kind,
        "base_url": base_url,
        "model_writing": _text(data, "model_writing", current.get("model_writing"), 200),
        "model_screening": _text(data, "model_screening", current.get("model_screening"), 200),
        "writing_priority": _opt_int(data, "writing_priority", current.get("writing_priority"), 0, 1000),
        "screening_priority": _opt_int(data, "screening_priority", current.get("screening_priority"), 0, 1000),
        "enabled": int(bool(data.get("enabled", current.get("enabled", 1)))),
        "max_input_chars": _opt_int(data, "max_input_chars", current.get("max_input_chars"), 1000, 2_000_000),
        "max_output_tokens": _opt_int(data, "max_output_tokens", current.get("max_output_tokens"), 256, 200_000),
    }


def _key_value(raw) -> str:
    key = str(raw).strip()
    if len(key) > 500 or any(not "!" <= ch <= "~" for ch in key):
        raise ValueError("That API key contains spaces or unusual characters. Copy it again.")
    return key


def _last4(key: str) -> str:
    return key[-4:] if len(key) >= 12 else ""


def _save_limit(pid: str, limit: int | None) -> None:
    budgets = settings.get("provider_budgets")
    budgets.pop(pid, None)
    if limit is not None:
        budgets[pid] = limit
    settings.update({"provider_budgets": budgets})


def _copied_key(source_id: str, kind: str, base_url: str) -> str:
    """The key of another provider, for a new entry of the same service (one entry per model, one key).
    It stays on the server. It is only handed to the same service at the same address, so reusing it
    cannot send it anywhere new."""
    r = db.q1("SELECT * FROM ai_providers WHERE id=?", (source_id,))
    if not r or not r["api_key_enc"] or r["kind"] != kind or r["base_url"] != base_url:
        raise ValueError("That saved key can't be used for this service. Enter a key instead.")
    try:
        return crypto.decrypt(r["api_key_enc"], _context(r["id"], r["base_url"]))
    except crypto.SecretError:
        raise ValueError("That saved key can't be read. Enter the key again.")


def create_provider(data: dict) -> dict:
    """use_key_from: the id of a provider whose key the new one should use (instead of api_key)."""
    data = dict(data)
    limit = _opt_int(data, "daily_limit", None, 1, 1_000_000)
    data.pop("daily_limit", None)
    source = data.pop("use_key_from", None)
    if source and data.get("api_key"):
        raise ValueError("Use either a saved key or a new key, not both.")
    row = _validated(data, {})
    pid, t = db.new_id(), db.now()
    key = _copied_key(str(source), row["kind"], row["base_url"]) if source else _key_value(data.get("api_key") or "")
    row.update(id=pid, api_key_enc=crypto.encrypt(key, _context(pid, row["base_url"])) if key else None,
               key_last4=_last4(key), created_at=t, updated_at=t)
    db.ex(f"INSERT INTO ai_providers ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    if limit is not None:
        _save_limit(pid, limit)
    return get_provider(pid)


def update_provider(pid: str, data: dict) -> dict:
    """api_key absent or None keeps the stored key; "" removes it; any other value replaces it.
    Changing the address of a provider that has a key requires entering the key again.
    daily_limit absent keeps the limit; None removes it."""
    data = dict(data)
    set_limit = "daily_limit" in data
    limit = _opt_int(data, "daily_limit", None, 1, 1_000_000)
    data.pop("daily_limit", None)
    with db.tx() as c:
        cur = c.q1("SELECT * FROM ai_providers WHERE id=?", (pid,))
        if not cur:
            raise KeyError(pid)
        row = _validated(data, cur)
        new_key = data.get("api_key")
        if new_key is not None:
            key = _key_value(new_key)
            row.update(api_key_enc=crypto.encrypt(key, _context(pid, row["base_url"])) if key else None,
                       key_last4=_last4(key))
        elif cur["api_key_enc"] and row["base_url"] != cur["base_url"]:
            raise ValueError("Enter the API key again when you change the provider address.")
        if new_key is not None or row["base_url"] != cur["base_url"]:
            row.update(last_test_at=None, last_test_ok=None, last_test_error="")
        row["updated_at"] = db.now()
        c.execute(f"UPDATE ai_providers SET {', '.join(k + '=?' for k in row)} WHERE id=?", (*row.values(), pid))
    if set_limit:
        _save_limit(pid, limit)
    return get_provider(pid)


def delete_provider(pid: str) -> bool:
    if not db.ex("DELETE FROM ai_providers WHERE id=?", (pid,)):
        return False
    _save_limit(pid, None)
    routes = settings.get("job_routes")
    settings.update({"job_routes": {job: [i for i in ids if i != pid] for job, ids in routes.items()}})
    return True


def _set_job_order(job: str, ids: list[str], actor_id: str) -> None:
    kinds = {r["id"]: r["kind"] for r in db.q("SELECT id, kind FROM ai_providers")}
    if len(set(ids)) != len(ids) or not set(ids) <= set(kinds):
        raise ValueError("The provider list contains an unknown or repeated provider.")
    if any(kinds[i] == "groq" for i in ids):
        raise ValueError("Groq is only used for news screening.")
    settings.update({"job_routes": {**settings.get("job_routes"), job: ids}}, actor_id)


def set_order(task: str, ids: list[str], actor_id: str = "") -> None:
    """Make `ids` the ordered list for a task or a case-writing job. For writing and screening,
    providers not listed stop being used; for a job, an empty list means "use the writing order"."""
    if task in settings.JOBS:
        return _set_job_order(task, ids, actor_id)
    if task not in TASKS:
        raise ValueError("task must be writing, screening or one of: " + ", ".join(settings.JOBS))
    column = f"{task}_priority"
    with db.tx() as c:
        known = {r["id"] for r in c.q("SELECT id FROM ai_providers")}
        if len(set(ids)) != len(ids) or not set(ids) <= known:
            raise ValueError("The provider list contains an unknown or repeated provider.")
        c.execute(f"UPDATE ai_providers SET {column}=NULL")
        for n, pid in enumerate(ids):
            c.execute(f"UPDATE ai_providers SET {column}=?, updated_at=? WHERE id=?", (n, db.now(), pid))


def _config(r: dict, task: str) -> ProviderConfig:
    key = crypto.decrypt(r["api_key_enc"], _context(r["id"], r["base_url"])) if r["api_key_enc"] else ""
    model = r[f"model_{task}"] or r["model_writing"]
    if not model and r["kind"] == "anthropic":
        model = config.SCREEN_MODEL if task == "screening" else config.MODEL
    return ProviderConfig(id=r["id"], name=r["name"], kind=r["kind"], base_url=r["base_url"], model=model,
                          api_key=key, max_input_chars=r["max_input_chars"], max_output_tokens=r["max_output_tokens"])


def _usable_rows(task: str) -> list[dict]:
    if task not in TASKS:
        raise ValueError("task must be writing or screening")
    return db.q(f"""SELECT * FROM ai_providers WHERE enabled=1 AND api_key_enc IS NOT NULL
                    AND {task}_priority IS NOT NULL ORDER BY {task}_priority, created_at, id""")


def has_usable(task: str = "writing") -> bool:
    """Whether some provider can really do the task: it needs a model, and Groq never writes cases."""
    return any((r["kind"] == "anthropic" or r[f"model_{task}"] or r["model_writing"])
               and not (task == "writing" and r["kind"] == "groq") for r in _usable_rows(task))


def _configs(rows: list[dict], task: str) -> list[ProviderConfig]:
    out = []
    for r in rows:
        try:
            out.append(_config(r, task))
        except crypto.SecretError as e:
            log.error("Provider %s (%s): %s", r["name"], r["id"], e)
    return out


def chain(task: str) -> list[ProviderConfig]:
    """Providers to try, in order, with decrypted keys. Unreadable keys are skipped and logged."""
    return _configs(_usable_rows(task), task)


def chain_of(ids: list[str]) -> list[ProviderConfig]:
    """The case-writing form of these providers, in this order, leaving out any that are switched
    off, removed, without a key or without a writing model."""
    rows = {r["id"]: r for r in db.q("SELECT * FROM ai_providers WHERE enabled=1 AND api_key_enc IS NOT NULL")}
    return [c for c in _configs([rows[i] for i in ids if i in rows], "writing") if c.model]


def sharing_account(pid: str) -> list[str]:
    """Ids of the providers that use the same key at the same address, this one included. A service
    counts its limits per account, however many entries (one per model) share it."""
    accounts = {}
    for r in db.q("SELECT id, base_url, api_key_enc FROM ai_providers WHERE api_key_enc IS NOT NULL"):
        try:
            accounts[r["id"]] = (r["base_url"], crypto.decrypt(r["api_key_enc"], _context(r["id"], r["base_url"])))
        except crypto.SecretError:
            pass
    if pid not in accounts:
        return [pid]
    return [i for i, account in accounts.items() if account == accounts[pid]]


def config_for(pid: str, task: str = "writing") -> ProviderConfig:
    """One provider with its key, enabled or not (for "Test connection")."""
    r = db.q1("SELECT * FROM ai_providers WHERE id=?", (pid,))
    if not r:
        raise KeyError(pid)
    return _config(r, task)


def record_test(pid: str, ok: bool, error: str = "") -> None:
    db.ex("UPDATE ai_providers SET last_test_at=?, last_test_ok=?, last_test_error=? WHERE id=?",
          (db.now(), int(ok), (error or "")[:300], pid))
