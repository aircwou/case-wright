"""Per-job provider order and daily request limits. All replies are fake."""
import pytest

from backend.cases import ai, schemas, materials
from backend.accounts import auth
from backend.ai_services import budgets, llm, provider_store, providers
from backend import config
from backend.core import db, settings, usage
SCHEMA = schemas.obj({"answer": schemas.S})
KEY = "sk-test-0123456789abcdef"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for table in ("ai_providers", "usage", "settings"):
        db.ex(f"DELETE FROM {table}" + (" WHERE key NOT LIKE '\\_%' ESCAPE '\\'" if table == "settings" else ""))
    settings.update({"demo_mode": "off"})
    monkeypatch.setenv("CASEWRIGHT_AI_MIN_GAP", "0")


@pytest.fixture
def calls(monkeypatch):
    """Fake adapter: records the model of each request; models in `calls.failing` refuse."""
    class Calls(list):
        failing: set = set()

    made = Calls()
    made.failing = set()

    class Adapter:
        def __init__(self, cfg):
            self.cfg, self.attempts = cfg, []

        def complete_json(self, *a, **k):
            made.append(self.cfg.model)
            ok = self.cfg.model not in made.failing
            self.attempts.append(providers.base.Attempt(self.cfg.model, 0, 0, ok))
            if not ok:
                raise providers.ProviderError("rate_limit", "busy")
            return providers.base.Result({"answer": "yes"}, self.cfg.model)

    monkeypatch.setattr(providers, "get_adapter", Adapter)
    monkeypatch.setattr(llm.pacing, "rested_first", lambda chain: chain)
    return made


def add(model, priority=None, key=KEY, kind="openrouter", **extra):
    return provider_store.create_provider({"kind": kind, "name": model, "api_key": key, "model_writing": model,
                                           "writing_priority": priority, **extra})


def call(job=""):
    return llm.call_json("system", "user", SCHEMA, job=job)


def test_job_uses_its_own_order_then_the_writing_order(calls):
    add("general", priority=0)
    special = add("special")
    provider_store.set_order("drafting", [special["id"]])
    call("planning")
    call("drafting")
    assert calls == ["general", "special"]
    calls.failing.add("special")
    call("drafting")
    assert calls[2:] == ["special", "general"]
    assert llm.public_info() == {"model": "special", "providers": ["general", "special"]}


def test_switched_off_and_removed_providers_leave_the_job(calls):
    add("general", priority=0)
    special = add("special")
    provider_store.set_order("checking", [special["id"]])
    provider_store.update_provider(special["id"], {"enabled": False})
    call("checking")
    provider_store.delete_provider(special["id"])
    assert calls == ["general"] and settings.get("job_routes") == {}


def test_groq_cannot_be_given_a_case_job():
    groq = add("fast", kind="groq")
    with pytest.raises(ValueError):
        provider_store.set_order("drafting", [groq["id"]])
    settings.update({"job_routes": {"drafting": [groq["id"]]}})
    assert llm._chain("writing", "drafting") == []


def test_every_stage_names_a_known_job(monkeypatch):
    jobs = []

    def fake(system, user, schema, *, job="", **kw):
        jobs.append(job)
        raise llm.AIError("stop")

    monkeypatch.setattr(llm, "call_json", fake)
    stages = [lambda: ai.analyze_source("s"), lambda: ai.build_blueprint("s", {}, {}),
              lambda: ai.write_narrative("s", {}, {}, {}), lambda: ai.build_exhibits("s", {}, {}, {}, {}),
              lambda: ai.write_teaching_note({}, {}, {}, {}), lambda: ai.quality_review("s", {})]
    stages += [lambda part=part: ai.refine_part(part, {}, "x", {}) for part in ai.PART_SCHEMAS]
    stages += [lambda: materials.generate("infographic", {}, {})]
    for stage in stages:
        with pytest.raises(llm.AIError):
            stage()
    assert jobs == ["reading", "planning", "drafting", "exhibits", "drafting", "checking",
                    "planning", "drafting", "exhibits", "drafting", "visual"]
    assert set(jobs) == set(settings.JOBS) - {"arena"}  # Case Arena has its own job, tested in test_arena.py


def test_limit_moves_on_then_makes_the_case_wait(calls):
    add("first", priority=0, key="sk-first-0123456789", daily_limit=1)
    add("second", priority=1, key="sk-second-0123456789", daily_limit=2)
    for _ in range(3):
        call()
    assert calls == ["first", "second", "second"]
    with pytest.raises(llm.AIError) as e:
        call()
    assert e.value.kind == "rate_limit" and 86000 < e.value.retry_after <= budgets.DAY
    db.ex("UPDATE usage SET created_at=created_at-?", (budgets.DAY + 1,))
    call()
    assert calls[-1] == "first"


def test_entries_sharing_a_key_share_the_count_and_smallest_limit(calls):
    a = add("one", priority=0, daily_limit=2)
    b = add("two", priority=1)
    other = add("three", priority=2, key="sk-other-0123456789")
    calls.failing.add("one")
    call()  # "one" refuses (counted), "two" answers
    assert budgets.status(a["id"]) == budgets.status(b["id"]) == {"used_today": 2, "limit_in_force": 2}
    assert budgets.status(other["id"]) == {"used_today": 0, "limit_in_force": None}
    call()
    assert calls == ["one", "two", "three"]


def test_limit_can_be_changed_and_removed():
    p = add("m", daily_limit=5)
    assert p["daily_limit"] == 5
    assert provider_store.update_provider(p["id"], {"name": "n"})["daily_limit"] == 5
    assert provider_store.update_provider(p["id"], {"daily_limit": None})["daily_limit"] is None
    with pytest.raises(ValueError):
        provider_store.update_provider(p["id"], {"daily_limit": 0})
    with pytest.raises(ValueError):
        settings.update({"job_routes": {"nonsense": []}})


def test_source_is_cut_to_fit_the_smallest_first_provider():
    add("general", priority=0, max_input_chars=100_000)
    small = add("small", max_input_chars=20_000)
    assert ai._source_budget() == 50_000
    provider_store.set_order("checking", [small["id"]])
    assert ai._source_budget() == 10_000


def test_admin_panel_shows_and_saves_routing(admin_client):
    p = add("m", priority=0, daily_limit=40)
    usage.record(usage.AI_CALL, provider_id=p["id"], model="m")
    auth.mark_reauth(admin_client.admin_token)
    r = admin_client.put("/api/admin/providers/order", json={"task": "reading", "ids": [p["id"]]})
    assert r.status_code == 200
    got = admin_client.get("/api/admin/providers").json()
    assert got["routes"] == {"reading": [p["id"]]} and [j["id"] for j in got["jobs"]] == list(settings.JOBS)
    assert (got["providers"][0]["daily_limit"], got["providers"][0]["used_today"]) == (40, 1)
    r = admin_client.patch(f"/api/admin/providers/{p['id']}", json={"daily_limit": None})
    assert r.status_code == 200 and r.json()["daily_limit"] is None


def test_screening_only_provider_does_not_count_for_writing(monkeypatch):
    provider_store.create_provider({"kind": "groq", "api_key": "k" * 20, "model_writing": "m",
                                    "model_screening": "m", "writing_priority": 0, "screening_priority": 0})
    assert not provider_store.has_usable("writing")
    monkeypatch.setattr(config, "has_ai_credentials", lambda: True)
    assert [p.kind for p in llm._chain("writing")] == ["anthropic"]
    assert [p.kind for p in llm._chain("screening")] == ["groq"]
