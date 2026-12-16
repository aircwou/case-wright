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
* Six-stage AI generation: analysis → blueprint → narrative → stakeholders and exhibits → teaching note → quality review
* Review and edit in place, or "Improve with AI" with a plain-language instruction; full version history with restore
* Share a student link (no login; teaching note hidden), download Word files, print or save as PDF
* Optional learning materials from any case: study cards (can be shared with students), role-play and classroom activities
* **Live quiz**: a Kahoot-style quiz of 5 to 20 questions written from any case (you edit them), played live on students' phones with a join code, a projector screen, speed and streak scoring, a leaderboard and a podium
* **Case Arena**: a live class game made from any case, for up to 100 students playing on their phones (no account), with a projector view, AI scoring against a published rubric, instructor override, rankings and a debrief

**Method 2: Case-Worthy Event Monitor**
* Watchlists of industries, keywords/companies, regions and extra RSS feeds
* Automatic scan every 6 hours; the AI scores every new story 0 to 100 for case-worthiness and names the dilemma
* Email digest plus in-app Inbox; **Draft as case** reads the article (or gathers related reports) and writes the case

**Administration**
* Admin panel with two-factor sign-in: AI providers and keys (changeable while running), invitations, users, usage limits, audit log
* Providers: OpenRouter, Google Gemini, Groq (news screening), other OpenAI-compatible services, or Anthropic
* Optional provider order for each step of case writing, and daily request limits that switch to the next provider

**Your material goes to third parties.** Sources are sent to the AI services the administrator configures. Do not
upload confidential or personal data. AI output can be wrong: review every case before teaching it.

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env    # set CASEWRIGHT_SECRET; without an AI provider the app runs in demo mode
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
python -m backend.admin_cli create-admin --email you@university.edu   # in a second terminal
```

Open http://localhost:8000; the admin panel is at http://localhost:8000/admin. Registration is by invitation
unless you change it.

## Documentation

* [User guide](docs/USER_GUIDE.md): for professors
* [Marketing and SEO notes](docs/MARKETING.md): the landing page, search terms, launch copy
* [Working procedure](docs/WORKING_PROCEDURE.md): step-by-step SOP and checklists
* [Setup and deployment](docs/DEPLOYMENT.md): installation, free hosting, settings, email, backups, API
* [Code organisation](docs/ARCHITECTURE.md): for developers
* The same guide is built into the app under **Help**.

## Stack

Python 3.10+, FastAPI, SQLite or PostgreSQL, APScheduler, plain JavaScript/HTML/CSS front end with no build step.
