# Casewright: How the Code Is Organised

For people who change the code. Installation and operation are in [DEPLOYMENT.md](DEPLOYMENT.md).

One FastAPI process serves the API and the front end. Case writing and the news scheduler run inside it, so run
exactly one process.

## Backend (`backend/`)

`app.py` (start-up, pages, static files), `config.py` (environment settings) and `admin_cli.py` stay at the top.

| Folder | What it holds |
|---|---|
| `routes/` | HTTP endpoints only |
| `core/` | `db` and `migrations`, admin-changeable `settings`, `crypto`, `usage`, `mailer` |
| `accounts/` | `auth`, `invites`, `totp` |
| `web/` | `security` (headers, origin check, rate limits, audit), `limits` (input sizes) |
| `ai_services/` | `llm` (the only route to a model), `providers/` adapters, `provider_store`, `budgets`, `pacing` |
| `sources/` | `fetch` (the only safe way to request a user's address), `ingest`, `research`, `monitor` |
| `cases/` | `case_store`, `jobs` (writing worker), `ai` (prompts), `materials`, `schemas`, `evidence`, `export`, `demo` |
| `live/` | `session` (shared by both games), `workers`, `quiz`, `arena` (rules), `arena_session`, `arena_play` (student actions), `arena_host` (instructor actions) |

## Front end (`frontend/`)

Plain HTML, CSS and JavaScript with no build step. The content security policy allows no inline scripts.

| Folder | What it holds |
|---|---|
| `pages/` | `index.html`, `admin.html`, `landing.html` |
| `shared/` | Design tokens, shared components, fonts, icons, `ui.js`, `theme-init.js` |
| `app/` | The signed-in app, one script per screen; `main.js` has the router and loads last |
| `arena/`, `quiz/` | The two class games |
| `admin/` | The admin panel; `main.js` loads last |
| `landing/` | The public page |

Scripts are plain (not modules) and share one global scope: names must be unique, and each page's `<script>`
order matters. The look follows [AIRC-THEME-PROMPT.md](AIRC-THEME-PROMPT.md).

## How a case is written

`routes/cases.py` creates the case → `cases/jobs.py` picks it up → `ai.generate_package` runs the stages → each stage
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
* A new setting goes in `core/settings.py` (changeable while running) or `config.py` and `.env.example`.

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
