"""Case-Worthy Event Monitor.

Every few hours (6 by default) it reads news feeds for each professor's watchlist,
asks Claude to score each new item for case-worthiness, stores the promising ones,
and emails a digest. The professor clicks "Draft as case" to start Method 1 with
the article as the source.
"""
import html
import io
import logging
import re
import threading
import time
from contextlib import contextmanager
from urllib.parse import quote_plus, urlsplit

import feedparser
from bs4 import BeautifulSoup

from ..cases import ai, demo
from .. import config
from ..core import db, mailer, settings
from . import fetch
from ..ai_services import llm

log = logging.getLogger("casewright.monitor")
_scan_lock = threading.Lock()

MAX_ITEMS_PER_WATCHLIST = 40
MAX_FEED_BYTES = 5_000_000
MAX_LINK = 2000  # PostgreSQL cannot index much longer values
FEED_TIMEOUT = 20
# Time limits, so that slow feeds cannot hold the scan lock and delay everyone else.
WATCHLIST_SECONDS = 180
USER_SECONDS = 420  # all of one user's watchlists in a scheduled scan

_budget = threading.local()


@contextmanager
def _time_limit(seconds: float):
    """Fetching and screening inside this block should stop after `seconds` (or an outer, earlier limit)."""
    outer = getattr(_budget, "end", None)
    end = time.monotonic() + seconds
    _budget.end = end if outer is None else min(end, outer)
    try:
        yield
    finally:
        _budget.end = outer


def _time_left() -> float | None:
    end = getattr(_budget, "end", None)
    return None if end is None else end - time.monotonic()


def google_news_feed(query: str, region: str = "", recent: bool = True) -> str:
    region = (region or "").lower()
    loc = {"india": ("en-IN", "IN"), "united states": ("en-US", "US"), "usa": ("en-US", "US"),
           "united kingdom": ("en-GB", "GB"), "uk": ("en-GB", "GB"), "singapore": ("en-SG", "SG"),
           "australia": ("en-AU", "AU"), "canada": ("en-CA", "CA")}.get(region, ("en", "US"))
    return (f"https://news.google.com/rss/search?q={quote_plus(query + (' when:2d' if recent else ''))}"
            f"&hl={loc[0]}&gl={loc[1]}&ceid={loc[1]}:{loc[0].split('-')[0]}")


def feeds_for(w: dict) -> list[str]:
    industries = db.loads(w["industries"], [])
    keywords = db.loads(w["keywords"], [])
    regions = db.loads(w["regions"], []) or [""]
    urls = []
    for kw in keywords or [""]:
        for ind in industries or [""]:
            q = " ".join(x for x in (f'"{kw}"' if kw else "", ind) if x)
            if q:
                for r in regions[:2]:
                    urls.append(google_news_feed(q, r))
    urls += db.loads(w["feeds"], [])
    return urls[:12]


class FeedError(Exception):
    pass


def _web_link(link) -> bool:
    """Only ordinary web links are stored: they are shown to users as clickable."""
    if not isinstance(link, str) or len(link.encode("utf-8", errors="replace")) > MAX_LINK:
        return False
    if any(ch <= " " or ch == "\x7f" for ch in link):
        return False
    try:
        p = urlsplit(link)
        return p.scheme.lower() in ("http", "https") and bool(p.hostname)
    except ValueError:
        return False


def fetch_items(urls: list[str]) -> list[dict]:
    seen, items, failures = set(), [], 0
    for n, u in enumerate(urls):
        left = _time_left()
        if left is not None and left <= 0:
            log.warning("Out of time: %s feeds not read", len(urls) - n)
            failures += len(urls) - n
            break
        try:
            # safe_fetch allows three times its timeout for the whole request
            r = fetch.safe_fetch(u, headers={"User-Agent": "Mozilla/5.0 (compatible; CasewrightMonitor/1.0)"},
                                 timeout=FEED_TIMEOUT if left is None else min(FEED_TIMEOUT, left / 3),
                                 max_bytes=MAX_FEED_BYTES)
            if r.status >= 400:
                raise fetch.FetchError(f"error {r.status}")
            # A stream, never bytes or text: feedparser would treat those as a file name or address.
            f = feedparser.parse(io.BytesIO(r.content))
        except Exception as e:
            log.warning("Feed failed %s: %s", u, e)
            failures += 1
            continue
        for e in f.entries[:25]:
            link = (e.get("link") or "").strip()
            title = html.unescape(e.get("title", "")).strip()[:500]
            if not title or not _web_link(link) or link in seen:
                continue
            seen.add(link)
            src = ""
            if e.get("source"):
                src = e["source"].get("title", "")
            summary = html.unescape(e.get("summary", ""))[:20_000]
            summary = BeautifulSoup(summary, "html.parser").get_text(" ", strip=True)
            items.append({"url": link, "title": title, "summary": summary[:800], "source": src[:200],
                          "published": e.get("published", "")[:100]})
    if urls and failures == len(urls):
        raise FeedError("Casewright couldn't reach the news feeds. Please check the server's internet access and try again later.")
    return items


def scan_watchlist(w: dict) -> list[dict]:
    with _time_limit(WATCHLIST_SECONDS):
        return _scan_watchlist(w)


def _scan_watchlist(w: dict) -> list[dict]:
    user = db.q1("SELECT * FROM users WHERE id=? AND disabled=0", (w["user_id"],))
    if not user:
        return []
    items = fetch_items(feeds_for(w))
    known = {r["url"] for r in db.q("SELECT url FROM events WHERE user_id=?", (w["user_id"],))}
    fresh = [i for i in items if i["url"] not in known][:MAX_ITEMS_PER_WATCHLIST]
    if not fresh:
        db.ex("UPDATE watchlists SET last_scan=? WHERE id=?", (db.now(), w["id"]))
        return []
    industries, keywords = db.loads(w["industries"], []), db.loads(w["keywords"], [])
    verdicts = []
    for start in range(0, len(fresh), 20):
        if start and _time_left() <= 0:
            break  # the rest stay unseen and are screened next time
        batch = fresh[start:start + 20]
        if settings.demo_mode():
            v = demo.screen(batch, industries, keywords)
        else:
            v = ai.screen_events(batch, industries, keywords)
        seen_indexes = set()  # a model may repeat an item: only its first verdict counts
        for x in v:
            if 0 <= x["index"] < len(batch) and x["index"] not in seen_indexes:
                seen_indexes.add(x["index"])
                verdicts.append((batch[x["index"]], x))
    flagged = []
    with db.tx() as c:
        for item, v in verdicts:
            if v["score"] < w["min_score"]:
                # remember it so we don't re-screen, but hide it
                status = "dismissed"
            else:
                status = "new"
            eid = db.new_id()
            added = c.execute("""INSERT OR IGNORE INTO events (id,user_id,watchlist_id,url,title,summary,source,published,score,
                         rationale,dilemma,industry,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (eid, w["user_id"], w["id"], item["url"], item["title"], item["summary"], item["source"],
                       item["published"], int(v["score"]), v["rationale"], v["dilemma"], v["industry"], status,
                       db.now())).rowcount
            if status == "new" and added:
                flagged.append({**item, **v, "id": eid})
        c.execute("UPDATE watchlists SET last_scan=? WHERE id=?", (db.now(), w["id"]))
    if flagged:
        send_digest(user, w, flagged)
    return flagged


def send_digest(user: dict, w: dict, flagged: list[dict]) -> None:
    flagged = sorted(flagged, key=lambda x: -x["score"])
    link = f"{config.BASE_URL}/#/monitor"
    lines = [f"Hello {user['name']},", "",
             f"Casewright found {len(flagged)} potential case{'s' if len(flagged) != 1 else ''} for your watchlist \"{w['name']}\":", ""]
    for f in flagged[:10]:
        lines += [f"• [{f['score']}/100] {f['title']}", f"  Dilemma: {f['dilemma']}", f"  {f['url']}", ""]
    lines += [f"Open Casewright and click \"Draft as case\" on any item: {link}"]
    rows = "".join(
        f"<tr><td style='padding:8px;font-weight:bold;color:#5055ff'>{f['score']}</td>"
        f"<td style='padding:8px'><a href='{html.escape(f['url'])}'>{html.escape(f['title'])}</a>"
        f"<br><span style='color:#667085'>{html.escape(f['dilemma'])}</span></td></tr>" for f in flagged[:10])
    body_html = (f"<div style='font-family:Poppins,Arial,sans-serif;max-width:640px'><h2>New case-worthy events</h2>"
                 f"<p>Hello {html.escape(user['name'])}, Casewright found {len(flagged)} potential case(s) for "
                 f"<b>{html.escape(w['name'])}</b>.</p><table>{rows}</table>"
                 f"<p><a href='{link}' style='background:#5055ff;color:#fff;padding:12px 24px;border-radius:9999px;"
                 f"text-decoration:none'>Review and draft as case</a></p></div>")
    mailer.notify(user, f"Casewright: {len(flagged)} new case idea(s) for {w['name']}", "\n".join(lines), body_html, "#/monitor")


def scan_all() -> dict:
    if not _scan_lock.acquire(blocking=False):
        return {"skipped": "scan already running"}
    try:
        log_id = db.insert("INSERT INTO scan_log (started_at) VALUES (?)", (db.now(),))
        flagged = 0
        err = ""
        spent: dict[str, float] = {}
        # Longest unscanned first, so that anything left out for lack of time goes first next time.
        for w in db.q("""SELECT w.* FROM watchlists w JOIN users u ON u.id=w.user_id
                         WHERE w.active=1 AND u.disabled=0 ORDER BY COALESCE(w.last_scan, 0), w.id"""):
            left = USER_SECONDS - spent.get(w["user_id"], 0)
            if left <= 0:
                log.warning("Watchlist %s left for the next scan: its owner's time is used up", w["id"])
                continue
            started = time.monotonic()
            try:
                with _time_limit(left), llm.attribution(user_id=w["user_id"]):
                    f = scan_watchlist(w)
                flagged += len(f)
            except Exception as e:
                log.exception("Watchlist %s failed", w["id"])
                err = str(e)[:300]
            finally:
                spent[w["user_id"]] = spent.get(w["user_id"], 0) + time.monotonic() - started
        db.ex("UPDATE scan_log SET finished_at=?, items_flagged=?, error=? WHERE id=?",
              (db.now(), flagged, err, log_id))
        return {"flagged": flagged, "error": err}
    finally:
        _scan_lock.release()


def scan_running() -> bool:
    return _scan_lock.locked()


_STOPWORDS = frozenset("a an and are as at be by for from has have in into is it its new of on or over says "
                       "that the their to after will with".split())


def _story_words(title: str) -> set[str]:
    return {w for w in re.findall(r"\w+", title.lower()) if len(w) > 1 and w not in _STOPWORDS}


def related_items(title: str, limit: int = 8) -> list[dict]:
    """News items about the same story as `title`, in the shape fetch_items returns.
    Used to research an event without a paid web-search tool. Returns [] if none can be found."""
    headline = re.sub(r"\s+[-|\u2013\u2014]\s+[^-|\u2013\u2014]{1,60}$", "", (title or "").strip())  # " - Publisher"
    words = _story_words(headline)
    if not words or limit <= 0:
        return []
    query = " ".join([w for w in re.findall(r"\w+", headline) if w.lower() in words][:8])
    try:
        found = fetch_items([google_news_feed(query, recent=False)])
    except FeedError:
        return []
    need = min(2, len(words))
    return [i for i in found if len(words & _story_words(f"{i['title']} {i['summary']}")) >= need][:limit]

IDEAS = 3
SAME_STORY = 0.6  # two headlines sharing this share of their words are one story told by two outlets
NEWS_FOR_IDEAS = 15


def news_for_topic(topic: str, region: str = "") -> list[dict]:
    """The latest different news stories about `topic` (two days back, or further for a quiet topic).
    Raises FeedError when the feeds cannot be reached."""
    items = fetch_items([google_news_feed(topic, region)])
    if len(items) < 8:
        seen = {x["url"] for x in items}
        items += [i for i in fetch_items([google_news_feed(topic, region, recent=False)]) if i["url"] not in seen]
    out, words = [], []
    for item in items:
        w = _story_words(item["title"])
        if w and not any(len(w & o) / min(len(w), len(o)) >= SAME_STORY for o in words):
            out.append(item)
            words.append(w)
    return out[:NEWS_FOR_IDEAS]


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def suggest_ideas(topic: str, region: str = "") -> list[dict]:
    """Up to three case ideas about `topic`, written from its latest news. Each names the news it is based on.
    Raises FeedError when the feeds cannot be reached; returns [] when there is no news about the topic."""
    items = news_for_topic(topic, region)
    if not items:
        return []
    with _time_limit(WATCHLIST_SECONDS):
        raw = demo.ideas(topic, items) if settings.demo_mode() else ai.suggest_case_ideas(topic, items)
    ideas, leads = [], set()
    for x in raw:
        lead = x.get("lead")
        if not isinstance(lead, int) or not 0 <= lead < len(items) or lead in leads:
            continue  # an idea must rest on a real item, and two ideas must not rest on the same one
        title, dilemma = _text(x.get("title"), 200), _text(x.get("dilemma"), 400)
        if not title or not dilemma:
            continue
        leads.add(lead)
        also = [i for i in dict.fromkeys(x.get("also") or []) if isinstance(i, int) and 0 <= i < len(items) and i != lead]
        based_on = [{k: items[i][k] for k in ("title", "url", "source", "published")} for i in [lead] + also[:2]]
        ideas.append({"title": title, "protagonist": _text(x.get("protagonist"), 200), "dilemma": dilemma,
                      "why": _text(x.get("why"), 400), "concepts": [_text(c, 60) for c in (x.get("concepts") or [])[:4] if c],
                      "industry": _text(x.get("industry"), 80), "based_on": based_on,
                      "summary": items[lead]["summary"]})
    return ideas[:IDEAS]


_scheduler = None


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    from apscheduler.schedulers.background import BackgroundScheduler
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(scan_all, "interval", hours=config.SCAN_HOURS, id="scan", max_instances=1,
                       coalesce=True)
    _scheduler.start()
    log.info("Event Monitor scheduled every %s hours", config.SCAN_HOURS)


def next_scan_time():
    if _scheduler is None:
        return None
    job = _scheduler.get_job("scan")
    return job.next_run_time.timestamp() if job and job.next_run_time else None
