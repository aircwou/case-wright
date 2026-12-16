"""Start from a topic: the latest news is read, three case ideas are suggested, one is picked as the source."""
import pytest

from backend.cases import ai, jobs
from backend.core import db, settings
from backend.ai_services import llm
from backend.sources import monitor, research
from backend.web import security


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    security.reset_rate_limits()
    monkeypatch.setattr(settings, "demo_mode", lambda: True)
    yield
    db.ex("DELETE FROM usage")


def news(*titles):
    return [{"url": f"https://news.example/{i}", "title": t, "summary": f"About {t}", "source": "Example Times",
             "published": "Mon, 01 Jan 2026"} for i, t in enumerate(titles)]


STORIES = ("Zepto plans to expand into smaller cities", "Zepto plans to expand into smaller cities - Mint",
           "Blinkit considers a pivot in its pricing strategy", "Swiggy weighs a merger with a rival startup",
           "Dunzo faces a crisis after investors exit", "Weather today in Mumbai")


def idea(lead, **over):
    return {"title": f"Idea {lead}", "protagonist": "CEO of a company", "dilemma": "Expand now or wait?",
            "why": "Students weigh growth against cash.", "concepts": ["Strategy"], "industry": "Retail",
            "lead": lead, "also": [], **over}


def test_ideas_need_a_signed_in_user(client):
    assert client.post("/api/topics/suggest", json={"topic": "quick commerce"}).status_code == 401
    assert client.post("/api/sources/news", json={"title": "Idea", "lead_title": "A story",
                                                  "lead_url": "https://x.example/a"}).status_code == 401


def test_three_case_ideas_are_suggested_from_different_stories(user_client, monkeypatch):
    seen = []
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: seen.append(urls) or news(*STORIES))
    r = user_client.post("/api/topics/suggest", json={"topic": "quick commerce", "region": "India"})
    assert r.status_code == 200, r.text
    ideas = r.json()["ideas"]
    assert len(ideas) == 3
    assert all(i["title"] and i["dilemma"] and i["based_on"] for i in ideas)
    assert len({i["based_on"][0]["url"] for i in ideas}) == 3             # three different stories
    assert "en-IN" in seen[0][0]                                          # the region reached the news search


def test_the_model_is_asked_for_ideas_and_a_bad_item_number_is_dropped(user_client, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", lambda: False)
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: news(*STORIES))
    asked = []
    def model(topic, items):
        asked.append((topic, len(items)))
        return [idea(0, also=[2, 99, "x"]), idea(0), idea(99), idea(2, dilemma=""), idea(3, title="Swiggy case"), "junk"][:5]
    monkeypatch.setattr(ai, "suggest_case_ideas", lambda topic, items: [x for x in model(topic, items) if isinstance(x, dict)])
    ideas = user_client.post("/api/topics/suggest", json={"topic": "quick commerce"}).json()["ideas"]
    assert asked == [("quick commerce", 5)]                 # the repeat of one story was merged before asking
    assert [i["title"] for i in ideas] == ["Idea 0", "Swiggy case"]   # a repeated lead, a missing item and a missing dilemma are dropped
    assert len(ideas[0]["based_on"]) == 2                   # the lead and the one valid related item


def test_a_topic_without_news_gives_no_ideas(user_client, monkeypatch):
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: [])
    assert user_client.post("/api/topics/suggest", json={"topic": "nothing at all"}).json() == {"ideas": []}


def test_unreachable_news_feeds_are_reported(user_client, monkeypatch):
    def down(urls):
        raise monitor.FeedError("Casewright couldn't reach the news feeds.")
    monkeypatch.setattr(monitor, "fetch_items", down)
    r = user_client.post("/api/topics/suggest", json={"topic": "quick commerce"})
    assert r.status_code == 502 and "news feeds" in r.json()["detail"]


def test_a_topic_must_be_a_reasonable_size(user_client):
    assert user_client.post("/api/topics/suggest", json={"topic": "ab"}).status_code in (400, 422)
    assert user_client.post("/api/topics/suggest", json={"topic": "x" * 500}).status_code in (400, 422)


def test_suggesting_counts_against_the_daily_reading_limit(user_client, monkeypatch):
    monkeypatch.setattr(monitor, "fetch_items", lambda urls: news("Zepto plans to expand"))
    settings.update({"limit_source_reads_per_user_day": 1})
    assert user_client.post("/api/topics/suggest", json={"topic": "quick commerce"}).status_code == 200
    assert user_client.post("/api/topics/suggest", json={"topic": "quick commerce"}).status_code == 429


def test_a_picked_idea_becomes_a_source_the_case_can_be_written_from(user_client, monkeypatch):
    dossier = "News event: Zepto plans to expand\n\n" + "Reports say the company is weighing its next step. " * 40
    asked = []
    monkeypatch.setattr(research, "research_event", lambda title, url, summary: asked.append((title, url)) or dossier)
    monkeypatch.setattr(jobs, "submit", lambda cid: db.ex("UPDATE cases SET status='queued' WHERE id=?", (cid,)))
    r = user_client.post("/api/sources/news", json={"title": "Zepto's next step", "dilemma": "Expand or hold?",
                                                    "industry": "Retail", "lead_title": "Zepto plans to expand",
                                                    "lead_url": "https://news.example/0", "lead_summary": "short"})
    assert r.status_code == 200, r.text
    src = r.json()
    assert asked == [("Zepto plans to expand", "https://news.example/0")]
    assert src["kind"] == "event" and src["title"] == "Zepto's next step" and src["analysis"]
    assert src["text"].startswith("Case idea: Zepto's next step\nThe decision to build the case on: Expand or hold?")
    assert dossier in src["text"] and src["chars"] == len(src["text"])
    made = user_client.post("/api/cases", json={"source_kind": src["kind"], "source_ref": src["ref"],
                                                "source_text": src["text"], "title": src["title"], "context": {}})
    assert made.status_code == 200, made.text


def test_an_idea_with_too_little_to_read_is_explained(user_client, monkeypatch):
    def thin(title, url, summary):
        raise llm.AIError("There isn't enough readable information about this event to write a case from.")
    monkeypatch.setattr(research, "research_event", thin)
    r = user_client.post("/api/sources/news", json={"title": "Idea", "lead_title": "A story", "lead_url": "https://news.example/0"})
    assert r.status_code == 502 and "enough readable information" in r.json()["detail"]
