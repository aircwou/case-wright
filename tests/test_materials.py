"""Optional learning materials: both workflows, failures, duplicates, access, and the fixes made with them."""
import io
import json
import time

import docx
import pytest

from backend.cases import ai, demo, jobs, materials
from backend.accounts import auth
from backend.core import db, migrations, settings
from backend.ai_services import llm, providers

SOURCE = "A retail company must decide how to win back loyal shoppers before its board meets in three weeks. " * 3


@pytest.fixture(autouse=True)
def generous_limits():
    settings.update({k: 1000 for k in settings.SPEC if k.startswith("limit_")} | {"demo_mode": "on"})


def wait(c, cid, ready=lambda case, made: case["status"] in ("ready", "failed")
         and not any(m and m["status"] in ("queued", "running") for m in made.values())):
    for _ in range(200):
        case = c.get(f"/api/cases/{cid}").json()
        made = c.get(f"/api/cases/{cid}/materials").json()
        if ready(case, made):
            return case, made
        time.sleep(0.05)
    raise AssertionError("did not finish")


def new_case(c, **extra):
    r = c.post("/api/cases", json={"source_kind": "text", "source_text": SOURCE, **extra})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def statuses(made):
    return {k: m and m["status"] for k, m in made.items()}


@pytest.fixture
def ready_case(user_client):
    cid = new_case(user_client)
    wait(user_client, cid)
    return cid


# --------------------------------------------------------------------------- the two workflows

def test_nothing_is_made_unless_asked(user_client):
    cid = new_case(user_client)
    case, made = wait(user_client, cid)
    assert case["status"] == "ready" and case["materials"] == []
    assert made == dict.fromkeys(materials.KINDS)


@pytest.mark.parametrize("kinds", [["cards"], ["roleplay"], ["classroom"], ["cards", "roleplay", "classroom"]])
def test_new_case_with_materials(user_client, kinds):
    cid = new_case(user_client, materials=kinds)
    case, made = wait(user_client, cid, lambda case, made: all(made[k] and made[k]["status"] == "ready" for k in kinds))
    assert sorted(case["materials"]) == sorted(kinds)
    assert [k for k, m in made.items() if m] == [k for k in materials.KINDS if k in kinds]
    assert all(m["content"] and not m["outdated"] for m in made.values() if m)


def test_case_list_says_what_has_been_made(user_client, ready_case):
    assert user_client.get("/api/cases").json()[0]["made"] == []
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["cards"]})
    wait(user_client, ready_case)
    assert user_client.get("/api/cases").json()[0]["made"] == ["cards"]


def test_unknown_kind_is_refused(user_client, ready_case):
    for body in ({"kinds": ["poster"]}, {"kinds": []}):
        assert user_client.post(f"/api/cases/{ready_case}/materials", json=body).status_code == 422


def test_existing_case_one_at_a_time_and_unchanged(user_client, ready_case):
    before = user_client.get(f"/api/cases/{ready_case}").json()
    for kind in materials.KINDS:
        r = user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": [kind]})
        assert r.status_code == 200, r.text
        wait(user_client, ready_case)
    after = user_client.get(f"/api/cases/{ready_case}").json()
    assert after["package"] == before["package"] and after["updated_at"] == before["updated_at"]
    assert statuses(wait(user_client, ready_case)[1]) == dict.fromkeys(materials.KINDS, "ready")


def test_duplicates_and_regeneration(user_client, ready_case, monkeypatch):
    monkeypatch.setattr(jobs, "_enqueue", lambda key: None)  # stays queued
    post = lambda **body: user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["cards"], **body})
    used = lambda: db.q1("SELECT COUNT(*) n FROM usage WHERE kind='material' AND user_id=?", (user_client.user_id,))["n"]
    assert post().status_code == 200 and post().status_code == 200
    assert used() == 1
    jobs.run_material(ready_case, "cards")
    first = user_client.get(f"/api/cases/{ready_case}/materials").json()["cards"]
    assert post().status_code == 409 and used() == 1  # never replaced without being asked
    assert post(replace=True).status_code == 200 and used() == 2
    again = user_client.get(f"/api/cases/{ready_case}/materials").json()["cards"]
    assert again["status"] == "queued" and again["content"] == first["content"]
    assert db.q1("SELECT COUNT(*) n FROM case_materials WHERE case_id=?", (ready_case,))["n"] == 1


def test_a_case_still_being_written_is_refused(user_client, monkeypatch):
    monkeypatch.setattr(jobs, "_enqueue", lambda key: None)
    cid = new_case(user_client)
    assert user_client.post(f"/api/cases/{cid}/materials", json={"kinds": ["cards"]}).status_code == 400


def test_materials_wait_for_a_failed_case(user_client, monkeypatch):
    def broken(*a):
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(demo, "package", broken)
        cid = new_case(user_client, materials=["cards"])
        case, made = wait(user_client, cid)
    assert case["status"] == "failed" and statuses(made)["cards"] == "pending"
    assert user_client.post(f"/api/cases/{cid}/retry").status_code == 200
    wait(user_client, cid, lambda case, made: made["cards"]["status"] == "ready")


# --------------------------------------------------------------------------- failures and limits

def test_one_failure_leaves_the_others_and_the_old_version(user_client, ready_case, monkeypatch):
    url = f"/api/cases/{ready_case}/materials"
    user_client.post(url, json={"kinds": ["cards"]})
    good = wait(user_client, ready_case)[1]["cards"]["content"]
    real = demo.materials

    def flaky(kind, pkg):
        if kind == "cards":
            raise llm.AIError("The AI sent something unusable.", "bad_output")
        return real(kind, pkg)

    monkeypatch.setattr(demo, "materials", flaky)
    user_client.post(url, json={"kinds": ["cards", "roleplay"], "replace": True})
    made = wait(user_client, ready_case)[1]
    assert made["cards"]["status"] == "failed" and "unusable" in made["cards"]["error"]
    assert made["cards"]["content"] == good and made["roleplay"]["status"] == "ready"


def test_a_rate_limit_waits_and_resumes(user_client, ready_case, monkeypatch):
    later = []
    monkeypatch.setattr(jobs, "_later", lambda key, delay: later.append((key, delay)))
    monkeypatch.setattr(jobs, "_enqueue", lambda key: None)
    real = demo.materials

    def limited(kind, pkg):
        raise llm.AIError("busy", "rate_limit", retry_after=120)

    monkeypatch.setattr(demo, "materials", limited)
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["cards"]})
    jobs.run_material(ready_case, "cards")
    row = db.q1("SELECT * FROM case_materials WHERE case_id=?", (ready_case,))
    assert row["status"] == "queued" and row["retry_at"] > db.now() and "usage limit" in row["notice"]
    assert later == [(f"{ready_case}/cards", 120)]
    jobs.resume_interrupted()  # after a restart it still waits
    assert later[-1][0] == f"{ready_case}/cards"
    monkeypatch.setattr(demo, "materials", real)
    jobs._run_queued(f"{ready_case}/cards")
    assert db.q1("SELECT status FROM case_materials WHERE case_id=?", (ready_case,))["status"] == "ready"


def test_quota_refuses_without_creating_anything(user_client):
    settings.update({"limit_materials_per_user_day": 2})
    r = user_client.post("/api/cases", json={"source_kind": "text", "source_text": SOURCE,
                                             "materials": ["cards", "roleplay", "classroom"]})
    assert r.status_code == 429 and "learning materials" in r.json()["detail"]
    assert user_client.get("/api/cases").json() == []
    assert db.q1("SELECT COUNT(*) n FROM usage WHERE user_id=?", (user_client.user_id,))["n"] == 0


# --------------------------------------------------------------------------- access, sharing, export

def test_only_the_owner(user_client, ready_case, make_user):
    user_client.cookies.set("cw_session", auth.create_session(make_user(f"{db.new_id()}@uni.edu")))
    assert user_client.get(f"/api/cases/{ready_case}/materials").status_code == 404
    assert user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["cards"]}).status_code == 404
    assert user_client.get(f"/api/cases/{ready_case}/export?part=cards").status_code == 404


def test_share_gives_students_cards_only_when_ticked(user_client, ready_case):
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": list(materials.KINDS)})
    wait(user_client, ready_case)

    def shared(**options):
        r = user_client.post(f"/api/cases/{ready_case}/share", json={"enabled": True, **options})
        return user_client.get("/api/shared/" + r.json()["share_url"].split("/s/")[1]).json()

    assert "cards" not in shared()
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["infographic"]})
    wait(user_client, ready_case)
    assert "infographic" not in shared()
    assert shared(include_infographic=True)["infographic"]["panels"]
    out = shared(include_cards=True)
    assert len(out["cards"]) >= materials.MIN_CARDS
    assert "private_brief" not in json.dumps(out) and "quiz" not in out


def test_export_outdated_and_delete(user_client, ready_case):
    url = f"/api/cases/{ready_case}"
    assert user_client.get(url + "/export?part=cards").status_code == 400
    user_client.post(url + "/materials", json={"kinds": list(materials.KINDS)})
    wait(user_client, ready_case)
    for kind in materials.KINDS:
        r = user_client.get(f"{url}/export?part={kind}")
        assert r.status_code == 200
        assert docx.Document(io.BytesIO(r.content)).paragraphs
    package = user_client.get(url).json()["package"]
    package["narrative"]["opening"] = "A new opening."
    assert user_client.put(url, json={"package": package}).status_code == 200
    assert all(m["outdated"] for m in user_client.get(url + "/materials").json().values())
    assert user_client.delete(url).status_code == 200
    assert db.q("SELECT * FROM case_materials WHERE case_id=?", (ready_case,)) == []


def test_a_version_2_database_is_upgraded():
    import sqlite3
    raw = sqlite3.connect(":memory:", isolation_level=None)
    raw.row_factory = sqlite3.Row
    c = db.Conn(raw, False)
    for script in (migrations.BASELINE, migrations.FOUNDATION):
        for sql in migrations.statements(script, "sqlite"):
            c.execute(sql)
    c.execute("INSERT INTO cases (id,user_id,title,status,created_at,updated_at) VALUES ('a','u','Old','ready',1,1)")
    for sql in migrations.statements(migrations.MATERIALS, "sqlite"):
        c.execute(sql)
    assert c.q1("SELECT title, share_cards FROM cases") == {"title": "Old", "share_cards": 0}


# --------------------------------------------------------------------------- the real generator, with a fake model

PACKAGE = demo.package(SOURCE, {}, None)


class FakeAdapter(providers.base.Adapter):
    replies: list = []

    def _send(self, system, user, schema, **kw):
        self.prompts.append(user)
        return providers.base.Reply(json.dumps(self.replies.pop(0)), "fake-model")


@pytest.fixture
def model(monkeypatch):
    """model(reply, ...): the AI answers with these in turn. Returns the prompts it was sent."""
    def use(*replies):
        FakeAdapter.replies, FakeAdapter.prompts = list(replies), []
        cfg = llm.provider_store.ProviderConfig(id="", name="Fake", kind="custom", base_url="https://x", model="m",
                                                api_key="k")
        monkeypatch.setattr(llm, "_chain", lambda task, job="": [cfg])
        monkeypatch.setattr(providers, "get_adapter", FakeAdapter)
        return FakeAdapter.prompts
    return use


def panel(kind, *items):
    return {"type": kind, "title": kind, "items": [{"label": a, "value": b, "detail": c} for a, b, c in items]}


def test_infographic_keeps_only_numbers_from_the_case():
    known = materials._numbers("Sales of 1,20,000 in 2024 and 150 in 2025; 40 stores.")
    data = {"panels": [
        panel("chart", ("2024", "1,20,000", ""), ("2025", "150", ""), ("2026", "999", ""), ("x", "many", "")),
        panel("figures", ("Stores", "40", ""), ("Invented", "73%", "")),
        panel("options", ("Cut prices", "", "Hurts margin"), ("Deliver", "", "New skills")),
        panel("options", ("Again", "", ""), ("Twice", "", "")),
        panel("poster", ("a", "", ""), ("b", "", ""))]}
    kept = materials.panels(data, known)
    assert [p["type"] for p in kept] == ["chart", "options"]  # "figures" is left with one item
    assert [x["value"] for x in kept[0]["items"]] == ["120000", "150"]
    head = {"title": "t", "question": "q", "takeaway": "t"}
    data["panels"].append(panel("timeline", ("2024", "", "Began"), ("2025", "", "Grew")))
    assert materials.problems("infographic", {**head, **data}, [], known) == []
    assert materials.problems("infographic", {**head, "panels": data["panels"][1:2]}, [], known)


def test_infographic_blocks_for_the_students_task():
    data = {"panels": [panel("problem", ("The dilemma", "", "Grow or protect margin?")),
                       panel("task", ("Your challenge", "", "Take the CEO's position.")),
                       panel("constraints", ("Money", "", "Limited"))]}
    kept = materials.panels(data, set())
    assert [p["type"] for p in kept] == ["problem", "task"]  # one item is enough for a statement, not for a list


def test_infographic_uses_the_visual_job_without_the_teaching_note(monkeypatch):
    seen = {}

    def fake(system, user, schema, *, job, check, **kw):
        data = {"title": "t", "question": "q", "takeaway": "t", "panels": [
            panel("options", ("A", "", "x"), ("B", "", "y")), panel("stakeholders", ("C", "", "x"), ("D", "", "y")),
            panel("problem", ("Dilemma", "", "x"))]}
        seen.update(job=job, user=user, problems=check(data))
        return data

    monkeypatch.setattr(llm, "call_json", fake)
    assert len(materials.generate("infographic", PACKAGE, {})["panels"]) == 3
    assert seen["job"] == "visual" and seen["problems"] == [] and "model_answer" not in seen["user"]


def test_snapshot_keeps_only_numbers_from_the_case_and_never_the_teaching_note(model):
    reply = demo.materials("snapshot", PACKAGE)
    for f in reply["facts"]:
        f["value"] = ""  # the demo's sample numbers are not in this test case
    reply["facts"] += [{"fact": "Sales fell 73% last year.", "value": "73%", "basis": "Opening"},
                       {"fact": "Stores closed.", "value": "", "basis": "nowhere"}]
    prompts = model(reply)
    out = materials.generate("snapshot", PACKAGE, {})
    assert "73%" not in json.dumps(out) and len(out["facts"]) == 5
    assert out["facts"][-1]["basis"] == "" and "model_answer" not in prompts[0]
    assert materials.problems("snapshot", reply, [], None) == []


def test_numbers_in_the_free_text_must_come_from_the_case():
    good = demo.materials("snapshot", PACKAGE)
    known = materials._numbers("Sales were 120 in 2025.")
    assert not any("not in the case" in x for x in materials.problems("snapshot", good, ["Opening"], None))
    bad = dict(good, situation="Sales fell 73% last year.")
    assert any("not in the case" in x for x in materials.problems("snapshot", bad, ["Opening"], known))
    ok = dict(good, situation="Sales were 120 in 2025.", before_class=["Why?"])
    assert not any("not in the case" in x for x in materials.problems("snapshot", ok, ["Opening"], known))


def test_snapshot_with_too_few_facts_is_refused():
    bad = demo.materials("snapshot", PACKAGE)
    bad["facts"] = bad["facts"][:2]
    assert materials.problems("snapshot", bad, ["Opening"], None)


def test_snapshot_is_shared_only_when_ticked_and_exports(user_client, ready_case):
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["snapshot"]})
    wait(user_client, ready_case)

    def shared(**options):
        r = user_client.post(f"/api/cases/{ready_case}/share", json={"enabled": True, **options})
        return user_client.get("/api/shared/" + r.json()["share_url"].split("/s/")[1]).json()

    assert "snapshot" not in shared()
    out = shared(include_snapshot=True)
    assert out["snapshot"]["facts"] and "model_answer" not in json.dumps(out)
    assert user_client.get(f"/api/cases/{ready_case}").json()["share_snapshot"] == 1
    r = user_client.get(f"/api/cases/{ready_case}/export?part=snapshot")
    assert r.status_code == 200 and "overview" in r.headers["content-disposition"]


@pytest.mark.parametrize("kind", ["cards", "roleplay", "classroom"])
def test_generate_accepts_a_good_reply(model, kind):
    prompts = model(demo.materials(kind, PACKAGE))
    out = materials.generate(kind, PACKAGE, {"length": "short"})
    assert out and len(prompts) == 1
    assert ("<case>" in prompts[0]) and ("model_answer" in prompts[0]) == (kind != "cards")
    assert kind == "cards" or "45 minutes" in prompts[0]


@pytest.mark.parametrize("kind,spoil", [
    ("cards", lambda d: d["cards"].clear()),
    ("cards", lambda d: d["cards"][0].update(type="poem")),
    ("cards", lambda d: [c.update(basis="somewhere else") for c in d["cards"]]),
    ("roleplay", lambda d: d["roles"].pop()),
    ("roleplay", lambda d: d["roles"][0].update(private_brief=" ")),
    ("classroom", lambda d: d["quiz"][0].update(answer=3)),
    ("classroom", lambda d: d["activities"][0].update(minutes=0)),
    ("classroom", lambda d: d.pop("quiz")),
])
def test_an_unusable_reply_is_asked_again_then_refused(model, kind, spoil):
    bad = demo.materials(kind, PACKAGE)
    spoil(bad)
    prompts = model(bad, bad)
    with pytest.raises(llm.AIError) as e:
        materials.generate(kind, PACKAGE, {})
    assert e.value.kind == "bad_output" and len(prompts) == 2 and "could not be used" in prompts[1]


def test_references_and_types_are_spelled_one_way(model):
    reply = demo.materials("cards", PACKAGE)
    reply["cards"][0].update(type="Critical Thinking", basis="exhibit 2: key metrics")
    reply["cards"][1].update(basis="nowhere")
    model(reply)
    cards = materials.generate("cards", PACKAGE, {})["cards"]
    assert (cards[0]["type"], cards[0]["basis"], cards[1]["basis"]) == ("critical_thinking", "Exhibit 2", "")


# --------------------------------------------------------------------------- fixes made with the feature

def test_short_cases_get_a_45_minute_teaching_note(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "call_json", lambda system, user, schema, **kw: seen.append(user) or {})
    ai.write_teaching_note({}, {}, {}, {"length": "short"})
    ai.write_teaching_note({}, {}, {}, {})
    assert "a 45-minute class" in seen[0] and "adding up to 45" in seen[0] and "a 80-minute" not in seen[0]
    assert "80-minute class" in seen[1]


def test_empty_case_parts_are_refused():
    for part in ai.REQUIRED:
        assert ai.empty_parts(part, PACKAGE[part]) == []
    blank = {"opening": " ", "sections": [{"heading": "h", "body": ""}], "closing": "c"}
    assert ai.empty_parts("narrative", blank) == ["reply.opening is empty", "reply.sections[0].body is empty"]


def test_revision_keeps_edits_saved_while_it_ran(user_client, ready_case, monkeypatch):
    url = f"/api/cases/{ready_case}"
    settings.update({"demo_mode": "off"})

    def slow(part, current, instruction, package):
        edited = json.loads(json.dumps(package))
        edited["teaching_note"]["synopsis"] = "Saved while the AI was working"
        assert user_client.put(url, json={"package": edited}).status_code == 200
        return {**current, "opening": "Revised"}

    monkeypatch.setattr(ai, "refine_part", slow)
    assert user_client.post(url + "/refine", json={"part": "narrative", "instruction": "Revise"}).status_code == 200
    package = user_client.get(url).json()["package"]
    assert package["narrative"]["opening"] == "Revised"
    assert package["teaching_note"]["synopsis"] == "Saved while the AI was working"


# --------------------------------------------------------------------------- review, undo and anonymous link totals

def test_remove_an_item_then_undo(user_client, ready_case):
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["cards", "classroom"]})
    wait(user_client, ready_case)
    before = user_client.get(f"/api/cases/{ready_case}/materials").json()
    n = len(before["cards"]["content"]["cards"])
    assert user_client.delete(f"/api/cases/{ready_case}/materials/cards/items/cards/0").status_code == 200
    after = user_client.get(f"/api/cases/{ready_case}/materials").json()["cards"]
    assert len(after["content"]["cards"]) == n - 1 and after["can_undo"]
    assert user_client.post(f"/api/cases/{ready_case}/materials/cards/undo").status_code == 200
    assert len(user_client.get(f"/api/cases/{ready_case}/materials").json()["cards"]["content"]["cards"]) == n
    assert user_client.delete(f"/api/cases/{ready_case}/materials/cards/items/cards/999").status_code == 404
    assert user_client.delete(f"/api/cases/{ready_case}/materials/cards/items/secrets/0").status_code == 404
    assert user_client.post(f"/api/cases/{ready_case}/materials/roleplay/undo").status_code == 400


def test_regenerating_keeps_the_last_version_for_undo(user_client, ready_case):
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["snapshot"]})
    wait(user_client, ready_case)
    assert not user_client.get(f"/api/cases/{ready_case}/materials").json()["snapshot"]["can_undo"]
    user_client.post(f"/api/cases/{ready_case}/materials", json={"kinds": ["snapshot"], "replace": True})
    wait(user_client, ready_case)
    assert user_client.get(f"/api/cases/{ready_case}/materials").json()["snapshot"]["can_undo"]


def test_mark_a_case_reviewed(user_client, ready_case):
    assert user_client.get(f"/api/cases/{ready_case}").json()["reviewed_at"] is None
    assert user_client.post(f"/api/cases/{ready_case}/reviewed", json={"reviewed": True}).json()["reviewed_at"]
    assert user_client.get(f"/api/cases/{ready_case}").json()["reviewed_at"]
    user_client.post(f"/api/cases/{ready_case}/reviewed", json={"reviewed": False})
    assert user_client.get(f"/api/cases/{ready_case}").json()["reviewed_at"] is None


def test_link_totals_are_anonymous_and_only_for_the_owner(user_client, ready_case, client):
    r = user_client.post(f"/api/cases/{ready_case}/share", json={"enabled": True})
    token = r.json()["share_url"].split("/s/")[1]
    for page in ("open", "open", "case"):
        assert client.post(f"/api/shared/{token}/hit", json={"page": page}).status_code == 200
    assert client.post(f"/api/shared/{token}/clear", json={"clear": True}).status_code == 200
    assert client.post(f"/api/shared/{token}/hit", json={"page": "../../etc"}).status_code == 422
    assert client.post("/api/shared/nope/hit", json={"page": "open"}).status_code == 404
    usage = user_client.get(f"/api/cases/{ready_case}/usage").json()
    assert usage["opens"] == 2 and usage["pages"] == {"case": 1} and usage["clear_yes"] == 1 and usage["clear_no"] == 0
    assert set(usage) == {"days", "pages", "opens", "clear_yes", "clear_no"}  # no identifiers of any kind
    client.cookies.clear()  # the same client was signed in: now it is a stranger
    assert client.get(f"/api/cases/{ready_case}/usage").status_code in (401, 403)
