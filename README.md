# Casewright

**Teaching cases from today's news, in minutes.** Casewright helps professors turn a news article, report,
document or spoken idea into a complete, decision-focused teaching case package: case narrative, stakeholder
perspectives, quantitative exhibits, a teaching note and an editorial quality check. It also watches the news
for you and emails case-worthy events you can draft with one click.

Built for faculty with little experience of AI: three steps, big buttons, plain language, nothing to install for users.

## Features

**Method 1: Professor-initiated cases**
* Sources: web link, PDF, Word (.docx), text, audio upload, live dictation, or pasted text
* AI suggests the industry, business function, managerial role, organisational maturity and geography; the professor adjusts
* Options: student level, case length, real or disguised names, course, language, teaching emphasis
* Six-stage generation with Claude: analysis → blueprint → narrative → stakeholders and exhibits → teaching note → quality review
* Review and edit in place, or "Improve with AI" with a plain-language instruction; full version history with restore
* Share a student link (no login; teaching note hidden), download Word files, print or save as PDF

**Method 2: Case-Worthy Event Monitor**
* Watchlists of industries, keywords/companies, regions and extra RSS feeds
* Automatic scan every 6 hours; Claude scores every new story 0 to 100 for case-worthiness and names the dilemma
* Email digest plus in-app Inbox; **Draft as case** researches the event and writes the case

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env    # add ANTHROPIC_API_KEY (leave empty for demo mode)
python -m uvicorn backend.app:app --port 8000
```

Open http://localhost:8000.

## Documentation

* [User guide](docs/USER_GUIDE.md): for professors
* [Working procedure](docs/WORKING_PROCEDURE.md): step-by-step SOP and checklists
* [Setup and deployment](docs/DEPLOYMENT.md): installation, settings, hosting, API
* The same guide is built into the app under **Help**.

## Stack

Python 3.10+, FastAPI, SQLite, APScheduler, Anthropic Python SDK (Claude Opus 5.5 by default), plain JavaScript/HTML/CSS front end with no build step.
