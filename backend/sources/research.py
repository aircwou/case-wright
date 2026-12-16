"""Gathering source material about a monitored news event. No AI model is involved."""
import logging

from . import ingest, monitor
from ..ai_services import llm

log = logging.getLogger("casewright.research")

MIN_ARTICLE_CHARS = 800
MIN_RELATED_CHARS = 1500   # of summaries that say more than their headline
MIN_DOSSIER_CHARS = 1500   # the job treats anything shorter as not yet researched
MAX_ARTICLE_CHARS = 60_000


def research_event(title: str, url: str, summary: str) -> str:
    """Build a source dossier for a monitored news event from the article itself and matching
    news-feed items. No model is involved, so nothing can be filled in from a model's memory."""
    article = ""
    if url:
        try:
            article = ingest.from_url(url)["text"].strip()[:MAX_ARTICLE_CHARS]
        except ingest.IngestError as e:
            log.info("Event article could not be read: %s", e)
    try:
        related = monitor.related_items(title)
    except Exception as e:
        log.warning("Related news search failed: %s", e.__class__.__name__)
        related = []

    reports, substance = [], 0
    for item in related:
        head, text = (item.get("title") or "").strip(), (item.get("summary") or "").strip()
        if text and head.lower() not in text.lower():
            substance += len(text)
        elif text.lower().startswith(head.lower()):
            text = text[len(head):].strip()
        where = ", ".join(x for x in (item.get("source"), item.get("published")) if x)
        reports.append(f"- {head}" + (f" ({where})" if where else "") + (f"\n  {text}" if text else "")
                       + (f"\n  {item['url']}" if item.get("url") else ""))

    thin = llm.AIError("There isn't enough readable information about this event to write a case from. "
                   "Open the article yourself, then start a new case by pasting its text or uploading a PDF.")
    if len(article) < MIN_ARTICLE_CHARS and substance < MIN_RELATED_CHARS:
        raise thin
    sections = [f"News event: {title}\nLink: {url}", f"Feed summary:\n{summary}" if summary else ""]
    if article:
        sections.append(f"Article text:\n{article}")
    if reports:
        sections.append("Related news items:\n" + "\n".join(reports))
    dossier = "\n\n".join(s for s in sections if s)
    if len(dossier) < MIN_DOSSIER_CHARS:
        raise thin
    return dossier
