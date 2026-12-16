"""AI providers: adapters, failover, checkpoints, waiting and event research. All replies are fake."""
import json

import httpx
import pytest

from backend.cases import ai, demo, jobs, schemas
from backend import config
from backend.core import db, settings
from backend.sources import fetch, ingest, monitor, research
from backend.ai_services import llm, provider_store, providers, pacing
from backend.ai_services.providers import openai_compat

KEY = "sk-test-0123456789abcdef"
SCHEMA = schemas.obj({"answer": schemas.S, "n": schemas.I})
GOOD = {"answer": "yes", "n": 1}


def completion(data=GOOD, finish="stop", model="served-model"):
    content = data if isinstance(data, str) else json.dumps(data)
    return httpx.Response(200, json={"model": model, "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                                     "choices": [{"finish_reason": finish, "message": {"content": content}}]})


def error(status, message="SECRET-BODY", headers=None):
    return httpx.Response(status, json={"error": {"code": status, "message": message}}, headers=headers)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for table in ("ai_providers", "usage", "case_stages", "cases", "settings"):
        db.ex(f"DELETE FROM {table}" + (" WHERE key NOT LIKE '\\_%' ESCAPE '\\'" if table == "settings" else ""))
    settings.update({"demo_mode": "off"})
    jobs._waits.clear()
    monkeypatch.setattr(jobs.mailer, "notify", lambda *a, **k: None)
    yield
    for cid in list(jobs._timers):
        jobs._cancel_timer(cid)


@pytest.fixture
def wire(monkeypatch):
    """Fake HTTP: wire.replies maps a model name to a list of responses (the last one repeats)."""
    class Wire:
        replies: dict = {}
        sent: list = []

        def handle(self, request):
            body = json.loads(request.content)
            self.sent.append((str(request.url), body, request.headers.get("authorization")))
            queue = self.replies[body["model"]]
            reply = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(reply, Exception):
                raise reply
            return reply

    w = Wire()
    w.replies, w.sent = {}, []
    monkeypatch.setattr(openai_compat, "transport", httpx.MockTransport(w.handle))
    return w


def add(kind, model, priority=0, screening=None, **extra):
    return provider_store.create_provider({"kind": kind, "api_key": KEY, "model_writing": model,
                                           "writing_priority": priority, "screening_priority": screening, **extra})


def usage_rows():
    return db.q("SELECT * FROM usage ORDER BY id")


def call(**kw):
    return llm.call_json("system", "user", SCHEMA, **kw)


# --------------------------------------------------------------------------- adapter

def test_request_shape_and_usage(wire):
    add("openrouter", "m1", max_output_tokens=500)
    wire.replies["m1"] = [completion()]
    with llm.attribution(user_id="u1", case_id="c1"):
        assert call() == GOOD
    url, body, auth = wire.sent[0]
    assert url == "https://openrouter.ai/api/v1/chat/completions" and auth == f"Bearer {KEY}"
    assert body["response_format"]["json_schema"] == {"name": "reply", "strict": True, "schema": SCHEMA}
    assert body["provider"] == {"require_parameters": True} and body["max_tokens"] == 500
    assert "thinking" not in body and "reasoning_effort" not in body
    row = usage_rows()[0]
    assert (row["kind"], row["user_id"], row["case_id"], row["model"], row["input_tokens"], row["ok"]) == \
        ("ai_call", "u1", "c1", "served-model", 11, 1)


def test_invalid_reply_is_retried_once_with_the_problem(wire):
    add("gemini", "g")
    wire.replies["g"] = [completion({"answer": "x"}), completion('```json\n{"answer":"yes","n":1.0,"extra":2}\n```')]
    assert call() == GOOD
    assert "reply.n is missing" in wire.sent[1][1]["messages"][1]["content"]
    assert "provider" not in wire.sent[0][1]
    assert [r["ok"] for r in usage_rows()] == [0, 1]


def test_two_invalid_replies_fail(wire):
    add("gemini", "g")
    wire.replies["g"] = [completion("not json SECRET-BODY")]
    with pytest.raises(llm.AIError) as e:
        call()
    assert e.value.kind == "bad_output" and len(wire.sent) == 2 and "SECRET-BODY" not in str(e.value)


def test_falls_back_to_plain_json_when_schema_unsupported(wire):
    add("openrouter", "m1")
    wire.replies["m1"] = [error(404, "No endpoints found that support the requested parameters"),
                          completion("Here you go: " + json.dumps(GOOD))]
    assert call() == GOOD
    second = wire.sent[1][1]
    assert "response_format" not in second and "provider" not in second
    assert "JSON Schema" in second["messages"][0]["content"]


@pytest.mark.parametrize("reply,kind", [
    (error(401), "auth"), (error(400, "API key not valid"), "auth"), (error(429), "rate_limit"),
    (error(413), "too_large"), (error(400, "maximum context length exceeded"), "too_large"),
    (error(503), "unavailable"), (error(302), "config"), (httpx.ConnectError("boom"), "unavailable"),
    (completion(finish="content_filter"), "refused"), (completion(finish="length"), "bad_output"),
    (httpx.Response(200, json={"error": {"code": 429, "message": "SECRET-BODY"}}), "rate_limit"),
])
def test_errors_are_classified_without_leaking(wire, reply, kind):
    add("groq", "m")
    cfg = provider_store.config_for(provider_store.list_providers()[0]["id"])
    wire.replies["m"] = [reply]
    with pytest.raises(providers.ProviderError) as e:
        providers.get_adapter(cfg).complete_json("s", "u", SCHEMA)
    assert e.value.kind == kind
    assert KEY not in str(e.value) and "SECRET-BODY" not in str(e.value)
    assert wire.sent[0][1]["max_completion_tokens"] == openai_compat.GROQ_DEFAULT_OUTPUT


def test_retry_hints():
    now = openai_compat.time.time()
    hint = openai_compat._retry_after
    assert hint(httpx.Headers({"retry-after": "12"}), None) == 12
    assert 50 < hint(httpx.Headers({"x-ratelimit-reset": str(int((now + 60) * 1000))}), None) <= 60
    assert hint(httpx.Headers(), [{"error": {"details": [{"retryDelay": "37s"}]}}]) == 37
    assert hint(httpx.Headers(), None) is None


def test_custom_address_is_checked_before_sending(wire, monkeypatch):
    def refuse(url, *, require_https=False):
        assert require_https
        raise fetch.FetchError("That address points to a private network and can't be read.")
    monkeypatch.setattr(fetch, "check_url", refuse)
    add("custom", "m", base_url="https://internal.example/v1")
    with pytest.raises(llm.AIError, match="private network"):
        call()
    assert wire.sent == []


def test_connection_test(wire):
    p = add("openrouter", "m1")
    wire.replies["m1"] = [completion({"ok": True})]
    out = providers.test_connection(provider_store.config_for(p["id"]))
    assert out["ok"] and out["model"] == "served-model" and out["error"] == ""
    wire.replies["m1"] = [error(401)]
    out = providers.test_connection(provider_store.config_for(p["id"]))
    assert not out["ok"] and "key" in out["error"] and KEY not in repr(out)
    assert set(out) == {"ok", "error", "model", "latency_ms"}


def test_anthropic_adapter(monkeypatch):
    import anthropic
    seen = {}

    class Block:
        type, text = "text", json.dumps(GOOD)

    class Message:
        stop_reason, content, model, usage = "end_turn", [Block()], "claude-x", None

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            return Message()

    class Client(Stream):
        def __init__(self, **options):
            seen.update(options)
            self.beta = self.messages = self

        def stream(self, **kw):
            seen.update(kw)
            return Stream()

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    add("anthropic", "claude-x")
    assert call(effort="low") == GOOD
    assert seen["api_key"] == KEY and seen["base_url"] == "https://api.anthropic.com"
    assert seen["output_config"]["effort"] == "low" and not seen["http_client"].follow_redirects


# --------------------------------------------------------------------------- chain

def test_failover_in_order_and_changes_apply_at_once(wire):
    first, second = add("openrouter", "m1", 0), add("gemini", "g", 1)
    wire.replies.update(m1=[error(429)], g=[completion()])
    assert call() == GOOD
    assert [b["model"] for _, b, _ in wire.sent] == ["m1", "g"]
    assert [r["ok"] for r in usage_rows()] == [0, 1]
    provider_store.set_order("writing", [second["id"], first["id"]])
    wire.sent.clear()
    call()
    assert [b["model"] for _, b, _ in wire.sent] == ["g"]


def test_all_limited_is_waitable(wire):
    add("openrouter", "m1", 0)
    add("gemini", "g", 1)
    wire.replies.update(m1=[error(429, headers={"retry-after": "90"})], g=[error(503)])
    with pytest.raises(llm.AIError) as e:
        call()
    assert (e.value.kind, e.value.retry_after) == ("rate_limit", 90)


def test_screening_chain_and_groq_never_writes(wire):
    add("groq", "gq", priority=0, screening=0)
    with pytest.raises(llm.AIError, match="administrator"):
        call()
    add("openrouter", "m1", 1)
    wire.replies.update(gq=[completion()], m1=[completion()])
    call()
    call(task="screening")
    assert [b["model"] for _, b, _ in wire.sent] == ["m1", "gq"]
    assert llm.public_info() == {"model": "m1", "providers": ["OpenRouter", "Groq"]}


def test_screening_uses_writing_chain_only_without_a_screening_provider(wire):
    add("openrouter", "m1")
    wire.replies["m1"] = [completion()]
    assert call(task="screening") == GOOD


def test_screening_waits_out_a_short_limit(wire, monkeypatch):
    slept = []
    monkeypatch.setattr(ai.time, "sleep", lambda s: (slept.append(s), pacing._blocked.clear()))  # time passes
    add("groq", "gq", priority=None, screening=0)
    wire.replies["gq"] = [error(429, headers={"retry-after": "5"}), completion({"items": []})]
    assert ai.screen_events([{"title": "x"}], [], []) == [] and slept == [6]


def test_no_provider_and_env_credentials(monkeypatch):
    with pytest.raises(llm.AIError) as e:
        call()
    assert e.value.kind == "config" and "administrator" in str(e.value)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key")
    assert [(c.kind, c.model) for c in llm._chain("writing")] == [("anthropic", config.MODEL)]
    assert llm.public_info()["providers"] == ["Anthropic"]


def test_too_large_providers_are_skipped(wire):
    add("openrouter", "m1", 0, max_input_chars=1000)
    add("gemini", "g", 1)
    wire.replies["g"] = [completion()]
    llm.call_json("s", "x" * 2000, SCHEMA)
    assert [b["model"] for _, b, _ in wire.sent] == ["g"]


# --------------------------------------------------------------------------- jobs

def make_case(source="A source. " * 20, kind="text", ref=""):
    cid = db.new_id()
    db.ex("""INSERT INTO cases (id,user_id,title,status,source_kind,source_ref,source_text,context_json,created_at,updated_at)
             VALUES (?,?,?,?,?,?,?,?,?,?)""",
          (cid, "u1", "T", "queued", kind, ref, source, "{}", db.now(), db.now()))
    return cid


def case(cid):
    return db.q1("SELECT * FROM cases WHERE id=?", (cid,))


def fill(schema):
    kind = schema["type"]
    if kind == "object":
        return {k: fill(v) for k, v in schema["properties"].items()}
    if kind == "array":
        return [fill(schema["items"])]
    return {"integer": 1, "boolean": True}.get(kind, "text")


@pytest.fixture
def model(monkeypatch):
    """Replace call_json: model.fail_on[n] is raised on the n-th call."""
    class Model:
        def __init__(self):
            self.schemas, self.users, self.fail_on = [], [], {}

        def __call__(self, system, user, schema, **kw):
            self.schemas.append(schema)
            self.users.append(user)
            if len(self.schemas) in self.fail_on:
                raise self.fail_on[len(self.schemas)]
            llm.answered_by.set({"provider": "Fake", "model": "fake-1"})
            return fill(schema)

    m = Model()
    monkeypatch.setattr(llm, "call_json", m)
    return m


def test_limit_waits_then_resumes_from_checkpoints(model, monkeypatch):
    later = []
    monkeypatch.setattr(jobs, "_later", lambda cid, delay: later.append((cid, delay)))
    cid = make_case()
    model.fail_on[3] = llm.AIError("limited", "rate_limit", 600)
    jobs.run_case(cid)
    c = case(cid)
    assert c["status"] == "running" and c["stage"] == ai.STAGES[2][1]
    assert "usage limit" in c["notice"] and c["retry_at"] > db.now() + 500 and later == [(cid, 600)]
    assert [r["stage"] for r in db.q("SELECT stage FROM case_stages ORDER BY created_at")] == ["analysis", "blueprint"]

    # after a restart the case keeps waiting until its time
    queued = []
    monkeypatch.setattr(jobs, "_enqueue", queued.append)
    jobs.resume_interrupted()
    assert queued == [] and later[-1][0] == cid
    db.ex("UPDATE cases SET retry_at=? WHERE id=?", (db.now() - 1, cid))
    jobs.resume_interrupted()
    assert queued == [cid]

    jobs.run_case(cid)
    c = case(cid)
    assert (c["status"], c["notice"], c["retry_at"]) == ("ready", "", None)
    assert len(model.schemas) == 7  # three before the limit, four after
    pkg = db.loads(c["package_json"])
    assert pkg["models"]["analysis"] == {"provider": "Fake", "model": "fake-1"} and len(pkg["models"]) == 6
    assert pkg["notices"] == [] and db.q("SELECT * FROM case_stages") == []


def test_failure_keeps_checkpoints_and_try_again_resumes(model, monkeypatch):
    monkeypatch.setattr(jobs, "_enqueue", lambda cid: None)
    cid = make_case()
    model.fail_on[4] = llm.AIError("The AI declined.", "refused")
    jobs.run_case(cid)
    assert case(cid)["status"] == "failed" and case(cid)["error"] == "The AI declined."
    jobs.submit(cid)
    jobs.run_case(cid)
    assert case(cid)["status"] == "ready" and len(model.schemas) == 7


def test_gives_up_after_many_waits(model, monkeypatch):
    monkeypatch.setattr(jobs, "_later", lambda *a: None)
    cid = make_case()
    jobs._waits[cid] = jobs.MAX_WAITS
    model.fail_on[1] = llm.AIError("Still limited.", "rate_limit")
    jobs.run_case(cid)
    assert case(cid)["status"] == "failed" and case(cid)["error"] == "Still limited."


def test_long_source_is_summarised_with_a_notice(model):
    add("openrouter", "m1", max_input_chars=4000)
    cid = make_case("word " * 1000)  # 5,000 characters against room for 2,000
    jobs.run_case(cid)
    pkg = db.loads(case(cid)["package_json"])
    assert "summarised" in pkg["notices"][0]
    assert model.schemas[:3] == [schemas.SUMMARY_SCHEMA] * 3 and len(model.schemas) == 9
    assert "word word word" not in model.users[3]


def test_deleted_case_stops(monkeypatch):
    cid = make_case()

    def delete(*a, **k):
        db.ex("DELETE FROM cases WHERE id=?", (cid,))
        return fill(schemas.ANALYSIS_SCHEMA)

    monkeypatch.setattr(llm, "call_json", delete)
    jobs.run_case(cid)
    assert case(cid) is None and db.q("SELECT * FROM case_stages") == []


def test_real_mode_without_a_provider_gives_a_clear_error():
    cid = make_case()
    jobs.run_case(cid)
    assert case(cid)["status"] == "failed" and "administrator" in case(cid)["error"]


def test_demo_mode_still_writes(monkeypatch):
    settings.update({"demo_mode": "on"})
    monkeypatch.setattr(demo.time, "sleep", lambda s: None)
    cid = make_case()
    jobs.run_case(cid)
    assert case(cid)["status"] == "ready"


# --------------------------------------------------------------------------- research

def unreadable(url):
    raise ingest.IngestError("paywall")


def test_research_uses_article_and_related_items(monkeypatch):
    monkeypatch.setattr(ingest, "from_url", lambda url: {"text": "Fact. " * 300, "title": "t", "ref": url})
    monkeypatch.setattr(monitor, "related_items", lambda title, limit=8: [
        {"title": "Rival report", "summary": "Rival says sales fell.", "source": "Paper", "published": "today",
         "url": "https://example.org/a"}])
    out = research.research_event("Big news", "https://example.org/n", "short")
    assert "Fact. Fact." in out and "Rival says sales fell." in out and "https://example.org/a" in out
    assert len(out) >= 1500


def test_research_fails_clearly_when_thin(monkeypatch):
    monkeypatch.setattr(ingest, "from_url", unreadable)
    monkeypatch.setattr(monitor, "related_items", lambda title, limit=8: [
        {"title": "Headline " * 20, "summary": "Headline " * 20 + "Paper", "source": "", "published": "", "url": ""}
        for _ in range(8)])
    with pytest.raises(llm.AIError, match="enough readable information"):
        research.research_event("Big news", "https://example.org/n", "short")
    cid = make_case("short", kind="event", ref=db.dumps({"title": "Big news", "url": "https://example.org/n"}))
    jobs.run_case(cid)
    assert case(cid)["status"] == "failed" and "enough readable" in case(cid)["error"]
