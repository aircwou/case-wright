# Casewright: How the Code Is Organised

For people who change the code. Installation and operation are in [DEPLOYMENT.md](DEPLOYMENT.md).

One FastAPI process serves the API and the front end. Case writing and the news scheduler run inside it, so run
exactly one process.

## Backend (`backend/`)

| File | What it holds |
|---|---|
| `app.py` | Start-up, error handlers, static files |
| `config.py` | Settings read from the environment at start |
| `settings.py` | Settings an administrator changes while the app runs |
| `routes/` | HTTP endpoints: `accounts`, `cases`, `watch` (Event Monitor), `admin`, `cron`, `quiz` |
| `quiz.py` | Live quiz: scoring and ranking rules, question writing and checking, game state, host/projector/player views |
| **Case writing** | |
| `jobs.py` | The background worker: saves each finished stage, waits and resumes |
| `ai.py` | What the AI is asked: prompts, the six stages, long sources, news screening |
| `materials.py` | Optional learning materials: prompts, content checks |
| `schemas.py` | The JSON shapes the AI must return |
| `research.py` | Source material for a news event (no AI) |
| `demo.py` | Sample content for demo mode |
| **AI providers** | |
| `llm.py` | The only route to a model: provider order, failover, waiting |
| `providers/` | One adapter per kind of service, and reply validation |
| `provider_store.py` | Provider records, keys and order |
| `budgets.py` | Daily request limits |
| `pacing.py` | Spacing calls and resting a limited provider |
| **Sources and output** | |
| `ingest.py` | Reading links, files, text and audio |
| `fetch.py` | The only safe way to request an address supplied by a user or feed |
| `monitor.py` | News feeds, scoring and the scheduler |
| `export.py` | Word files |
| `mailer.py` | Email and the in-app inbox |
| **Accounts and safety** | |
| `auth.py`, `invites.py`, `totp.py` | Sign-in, sessions, invitations, two-factor codes |
| `security.py` | Headers, origin check, rate limits, audit log, access dependencies |
| `limits.py` | Size limits on input |
| `usage.py` | Usage records |
| `crypto.py` | Encryption of stored secrets |
| `admin_cli.py` | Command line tool for administrators |
| **Database** | |
| `db.py`, `migrations.py` | SQLite or PostgreSQL access; numbered schema changes |

## Front end (`frontend/`)

Plain HTML, CSS and JavaScript with no build step. `index.html`, `app.js`, `help.js` and `styles.css` are the
app (`materials.js` holds the learning materials views); `admin.html`, `admin.js` and `admin.css` are the admin panel. The content security policy allows no inline
scripts.

The look follows [AIRC-THEME-PROMPT.md](AIRC-THEME-PROMPT.md): tokens and components are in `styles.css`,
`theme.js` runs the phone navigation, and `fonts.css` serves the fonts in `fonts/` from this site.

## How a case is written

`routes/cases.py` creates the case → `jobs.py` picks it up → `ai.generate_package` runs the stages → each stage
calls `llm.call_json` → an adapter in `providers/` talks to the service. A finished stage is stored, so a retry
or a restart continues from there. When every provider is limited, the job is set aside and resumed later.

Learning materials are rows in `case_materials`, one per case and kind, each its own job on the same worker. They
are kept out of `package_json` so that saving, revising and versioning a case do not touch them.

## Rules to keep

* Call models only through `llm.call_json`, and pass the `job` so the right provider order applies.
* Request user-supplied addresses only through `fetch.py`.
* Never return, log or put in an error message an API key. Only `provider_store` decrypts them.
* Every `/api/admin` route except sign-in depends on `security.require_admin` or `require_recent_auth`.
* Escape everything from users, feeds or models before it reaches HTML.
* Change the database only by adding a migration; never edit an old one.
* A new setting goes in `settings.py` (changeable while running) or `config.py` and `.env.example`.

## Adding things

* **A case-writing step order:** add the job to `settings.JOBS` and pass `job=` where it calls the model.
* **A provider service with an OpenAI-style API:** add it to `provider_store.PRESETS`.
* **A dependency:** edit `requirements.txt` and regenerate `requirements.lock` with the command at its top.

## Tests

`python -m pytest -q tests` (after `pip install -r requirements-dev.txt`). Each test file gets an empty database
and makes no real AI, email or network calls. To run against PostgreSQL, set `TEST_DATABASE_URL`.

| File | Covers |
|---|---|
| `test_app.py` | Main flows end to end |
| `test_materials.py` | Learning materials: both workflows, failures, access, sharing |
| `test_foundation.py` | Database, migrations, settings, secrets |
| `test_accounts.py`, `test_admin.py` | Accounts, limits, admin panel |
| `test_providers.py`, `test_routing.py`, `test_pacing.py` | Adapters, failover, order, limits |
| `test_network.py` | Safe requests and source reading |
| `test_frontend.py` | Front-end behaviour (needs Node.js) |
| `test_hardening.py` | Regressions for security and robustness fixes |
