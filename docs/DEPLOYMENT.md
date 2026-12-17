# Casewright: Setup and Deployment

Casewright is one Python web service (FastAPI) that also serves the JavaScript front end. There is no build step.
It stores data in a SQLite file, or in PostgreSQL when `DATABASE_URL` is set.

Provider limits and terms quoted here were read on their own websites in December 2026 and change often.
Check the linked pages before you rely on them.

## Free AI models (Google AI Studio and Groq)

`python -m backend.admin_cli setup-free-models` asks for both keys, adds one provider per free model and sets the
order. For several keys, put one per line in `keys.txt` (ignored by Git) and add `--keys-file keys.txt`; delete the
file afterwards. Extra keys raise the limits only if they belong to different Google projects or Groq organisations.
Models of equal quality take turns, and one that is at its limit is skipped. The limits are written in
`backend/ai_services/free_limits.py`; per-minute counts are kept in memory, so run one process.

## Choose a setup

| Setup | For | Data | Sections |
|---|---|---|---|
| Your own computer | Development, trying it out | SQLite file | 2, 4 |
| Your own computer plus ngrok | A short demo to a few trusted people | SQLite file | 2, 4 |
| A server with Docker and an HTTPS proxy | A steady installation | SQLite volume or PostgreSQL | 3, 4, 8 |
| Render and Neon free plans | A free hosted pilot | PostgreSQL | 5, 6 |

## Go-live checklist

- [ ] The code being deployed is the code you tested. Check the branch: hosting services deploy the repository's
      default branch unless you choose another one.
- [ ] The repository is private, and `.env`, `data/` and database files are not in it.
- [ ] `CASEWRIGHT_SECRET` is your own random value, with a copy kept apart from the server and its backups.
- [ ] The address is `https://`, and `CASEWRIGHT_BASE_URL` matches it (Render sets this itself). The landing page, `robots.txt` and `sitemap.xml` use it too.
- [ ] Start with a new, empty database. Do not copy trial or test data or accounts to the server.
- [ ] Administrator created and two-factor sign-in works (section 4).
- [ ] At least one provider passes **Test connection**, and its data terms suit your users' material.
- [ ] Demo mode is off, registration is by invitation, usage limits are set.
- [ ] The client address in the audit log is your own public address (section 5, step 7).
- [ ] One full case written from a link and one from a file, then read by a person.
- [ ] One test email, if email is on. External scheduler set up, if the host sleeps.
- [ ] A backup taken **and restored** once (section 8).

## 1. Requirements

* Python 3.10 or newer (the container uses 3.13), or Docker
* For real case generation, an account and API key with an AI provider (OpenRouter, Google Gemini, Groq for news
  screening, another OpenAI-compatible service, or Anthropic). Without one the app runs in **demo mode**
* Outbound HTTPS to your AI providers, news sites and `news.google.com`
* Optional: email, through the Resend API or an SMTP mailbox

## 2. Run on your own computer

```bash
cd casewright
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Then create an administrator (section 4) and open http://localhost:8000.

### Show it to others with ngrok

For a short demo only: the app is reachable by anyone who has the link, and only while your computer is on and
both programs run. Use a separate database with no weak or shared test passwords.

Set these in `.env` (or in the shell that starts the app), then start the app and the tunnel in two terminals:

```bash
CASEWRIGHT_SECRET=…your own value, 32 characters or more…
CASEWRIGHT_BASE_URL=https://the-address-ngrok-shows
CASEWRIGHT_TRUSTED_PROXY_HOPS=1
```

```bash
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
ngrok http 8000
```

An `https` base address switches on production mode: the app refuses to start with a weak secret, and sign-in
cookies work only over https. Do not choose a custom `ngrok` name unless your ngrok account owns it. Stop the
tunnel when the demo ends.

## 3. Run with Docker

```bash
cp .env.example .env      # set CASEWRIGHT_SECRET and CASEWRIGHT_BASE_URL
docker compose up -d --build
```

* The app listens on `127.0.0.1:8000`, so only the same machine can reach it. For other users, put an HTTPS
  reverse proxy in front and set `CASEWRIGHT_BASE_URL` to the `https://` address. With Caddy:
  ```
  cases.youruniversity.edu {
      reverse_proxy 127.0.0.1:8000
  }
  ```
  Behind one proxy, set `CASEWRIGHT_TRUSTED_PROXY_HOPS=1`.
* The container runs as an unprivileged user. Data is kept in the Docker volume `casewright-data`.
  If you used an earlier version that stored data in `./data`, copy the database into the volume once
  (see the restore command in section 8).
* Run a **single** process (one container, one worker). The scheduler and case writing run inside it.

## 4. First administrator

There is no default administrator, and signing up in the browser never creates one. Use the command line tool:

```bash
python -m backend.admin_cli create-admin --email you@university.edu --name "Your Name"
```

It creates the account (or promotes an existing one), always asks for a **new password** (also for an existing
account, because someone else may have registered that address; the account is signed out everywhere), and shows
a two-factor secret **once**. Add it to an
authenticator app. Other commands: `reset-totp --email …`, `demote --email …`, `list-admins`.

With Docker: `docker compose exec casewright python -m backend.admin_cli create-admin --email …`

For a hosted database (for example on Render's free plan, which has no shell), run the tool **on your own
computer**, with the repository and its requirements installed:

```bash
export DATABASE_URL='postgresql://…?sslmode=require'     # the same database as the server
export CASEWRIGHT_SECRET='…'                             # exactly the same value as on the server
python -m backend.admin_cli create-admin --email you@university.edu
```

Then open `/admin`, sign in with email, password and the six-digit code, and:

1. **Providers:** add each provider with its key and model name, press **Test connection**, and set the order
   for case writing and for news screening. A suggested order is OpenRouter, then Google Gemini; Groq for
   screening only. Changes apply to the next AI call, without a restart.
   * **Daily request limit** (optional, per provider): once that many requests were sent in the last 24 hours,
     the next provider is used; if there is none, cases wait. Set it a little under the service's own allowance.
     Entries that share a key share one count, and the smallest limit applies. Requests made with the same key
     outside this app are not counted.
   * **Order for each step** (optional): reading the source, planning, case text and teaching note,
     stakeholders and exhibits, and quality check can each try their own providers first. The case writing order
     remains the backup. One entry holds one model, so add an entry for each model you want to use.
   * **Many models, one key:** when you add a provider for a service that already has a saved key (for example
     several free OpenRouter models), choose **Use a key already saved** instead of pasting the key again. The key
     is copied on the server and never shown. Under **More models from this service** you can list several model
     IDs, one per line, to add them all at once. The copies are independent: changing one entry's key later does not
     change the others. A saved key is only offered for the same service at the same address.
2. **Invitations:** create invitation links for your users. Every invitation expires.
3. **Settings:** registration mode and daily usage limits.

To change your own password, use **Change password** in the panel's top bar. It asks for the current one and
signs you out on your other devices. A forgotten administrator password is reset with `create-admin` (above).

The panel asks for your password again before changing providers, settings or users and before creating an
invitation. Set your own `CASEWRIGHT_SECRET` before saving a provider key: with the development value, keys are
accepted only when you use the panel directly on the same machine (`localhost`, no proxy).

**Registration and email addresses.** Casewright does **not** verify that a person owns the address they register
with. Keep registration by invitation. Anyone can register with another person's address, which then receives
that account's notification emails. The `domain` mode (anyone with an address in an allowed domain, whether it is
theirs or not) is switched off unless you set `CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION=1`; without it, a saved or
default `domain` choice behaves as `invite`. `open` lets anyone register.

**Disabling a user** signs them out, stops their scheduled news scans, stops cases being written and switches off
their student links. Enabling them again restores scans and links; stopped cases need **Try again**.

Before you choose providers, read their data terms. Free services may keep or use what is sent to them.
[Google's Gemini API terms](https://aistudio.google.com/docs/terms) say not to submit sensitive, confidential
or personal information to unpaid services, and that only paid services may be used for apps offered to users
in the European Economic Area, Switzerland or the United Kingdom.

## 5. Free hosting: Render, Neon and an external scheduler

### What the free plans give you

[Render free web service](https://render.com/docs/free):

* Sleeps after 15 minutes without incoming traffic; waking takes about a minute.
* Files are lost on every redeploy, restart or sleep, so **SQLite must not be used there**.
* 750 free instance hours per workspace per month. No shell and no one-off jobs. It may be restarted at any time.
* Outbound SMTP ports 25, 465 and 587 are blocked: use the email API (section 7).
* Render's free PostgreSQL expires 30 days after creation. Do not use it for Casewright.

[Neon free plan](https://neon.com/pricing): 1 GB of storage and 100 compute-hours per project per month,
database sleeps after 5 minutes without use, 6 hours of change history, 5 GB of data transfer. It is not a
trial. Running out of compute or transfer pauses the database until the next month.

### Steps

1. **Neon:** create a project in the same region as the Render service. `render.yaml` uses Singapore
   (`region: singapore`), which is Neon's `ap-southeast-1`; if you pick another Neon region, change the
   Render region to match. A distant database makes every page several seconds slower, because each
   request makes a number of queries. Copy the connection string; it should end with `sslmode=require`.
2. **Secret:** generate one and store it somewhere safe, outside Render:
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`
3. **Render:** push the repository to your Git host, then *New → Blueprint* and select it. `render.yaml`
   creates one free web service. Enter `DATABASE_URL` and `CASEWRIGHT_SECRET` when asked. `CRON_TOKEN` is
   generated for you. The service listens on the port Render provides and is health-checked at `/health`.
   Render sets the public address; set `CASEWRIGHT_BASE_URL` only if you use your own domain.
4. **Administrator:** run the command in section 4 from your own computer.
5. **Email** (optional): add `RESEND_API_KEY` and `EMAIL_FROM` in the Render dashboard.
6. **Scheduler:** set up section 6.
7. **Check the client address setting.** `render.yaml` sets `CASEWRIGHT_TRUSTED_PROXY_HOPS=1`. Sign in to the
   admin panel and look at the address in the audit log. It should be your own public IP address. If it is an
   internal or hosting-network address, raise the value by one, redeploy and check again. Do not set it higher
   than needed. If it is wrong, all users can share one address, so a few wrong passwords from anyone can block
   sign-in for everyone. The log warns when the setting and the forwarded headers obviously disagree.

A sleeping service does no work. A case that was being written when it went to sleep continues when the service
wakes; keeping the progress page open keeps it awake.

## 6. Scheduled news scans

The built-in scheduler scans every `CASEWRIGHT_SCAN_HOURS` hours **while the app is running**. On hosting that
sleeps, call the scan endpoint from outside:

```
POST https://your-app.onrender.com/api/cron/scan
X-Cron-Token: <CRON_TOKEN>
```

It answers `202` and scans in the background. A watchlist gets at most about 3 minutes and one user's
watchlists about 7 minutes per scan; anything left over is done first next time. The endpoint is off unless `CRON_TOKEN` has at least 16 characters.
The first request to a sleeping service takes about a minute, so allow a generous timeout.

**GitHub Actions** (add as `.github/workflows/scan.yml`, with repository secrets `CASEWRIGHT_URL` and
`CRON_TOKEN`):

```yaml
name: casewright-scan
on:
  schedule:
    - cron: "17 */6 * * *"
  workflow_dispatch:
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - run: >
          curl --fail --max-time 180 --retry 3 --retry-delay 30 --retry-all-errors
          -X POST -H "X-Cron-Token: $CRON_TOKEN" "$CASEWRIGHT_URL/api/cron/scan"
        env:
          CRON_TOKEN: ${{ secrets.CRON_TOKEN }}
          CASEWRIGHT_URL: ${{ secrets.CASEWRIGHT_URL }}
```

Scheduled workflows can start late, and GitHub may switch them off in inactive repositories.

**cron-job.org** or a similar service also works, but its default request timeout is reported as 30 seconds,
shorter than a cold start. Create two jobs: `GET /health` to wake the app, and the `POST` above a few minutes
later with the header.

## 7. Email

Without email, every message still appears in the in-app Inbox.

**Email API (Resend)**, required where SMTP ports are blocked:

```
RESEND_API_KEY=re_…
EMAIL_FROM=Casewright <casewright@your-verified-domain.example>
```

Verify your own domain in Resend. Without one, its test sender can
[only email your own Resend account address](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain).
The free plan has [daily and monthly limits](https://resend.com/docs/knowledge-base/account-quotas-and-limits)
(100 a day and 3,000 a month when checked).

**SMTP:** `SMTP_HOST`, `SMTP_PORT` (587 with STARTTLS, or 465), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`,
`SMTP_TLS`. The server's certificate is checked. Gmail needs an app password.

If `RESEND_API_KEY` is set it is used; otherwise SMTP.

## 8. Backups, restore and the secret

**Keep a copy of `CASEWRIGHT_SECRET` separately from the database backups.** It encrypts stored AI keys and
two-factor secrets. If it is lost or changed, enter the provider keys again and run `reset-totp` for each
administrator.

**PostgreSQL** (Neon's 6-hour history is not a backup plan). Use client tools at least as new as the server:

```bash
pg_dump "$DATABASE_URL" --format=custom --file=casewright-$(date +%F).dump
pg_restore --clean --if-exists --no-owner --dbname="$DATABASE_URL" casewright-YYYY-MM-DD.dump
```

Stop the app before restoring, and test a restore into an empty database from time to time.

**SQLite without Docker:** `sqlite3 data/casewright.db ".backup backup.db"`

**SQLite with Docker:**

```bash
# back up
docker compose exec casewright python -c "import sqlite3; s=sqlite3.connect('/app/data/casewright.db'); d=sqlite3.connect('/app/data/backup.db'); s.backup(d); d.close()"
docker compose cp casewright:/app/data/backup.db ./backup.db
# restore (backup.db in the current folder)
docker compose stop casewright
docker compose run --rm --no-deps -v "$PWD:/restore:ro" casewright sh -c "rm -f /app/data/casewright.db-wal /app/data/casewright.db-shm && cp /restore/backup.db /app/data/casewright.db"
docker compose up -d
```

**Updates:** back up first. Docker: `docker compose up -d --build`. Otherwise stop the app, replace the code,
`pip install -r requirements.txt`, start it. The database is upgraded at start. There is no tool to move data
from SQLite to PostgreSQL.

## 9. Settings (environment variables or `.env`)

| Setting | Default | Meaning |
|---|---|---|
| `CASEWRIGHT_SECRET` | development value | Encrypts keys and two-factor secrets. In production: your own, at least 32 characters, or the app does not start |
| `CASEWRIGHT_BASE_URL` | Render's address, else `http://localhost:8000` | Public address, used in emails and links |
| `CASEWRIGHT_ENV` | automatic | `production` or `development`. Automatic: production if the address is https or on Render |
| `DATABASE_URL` | (none) | PostgreSQL address. Add `?sslmode=require` for hosted databases |
| `CASEWRIGHT_DB` | `./data/casewright.db` | SQLite file |
| `CASEWRIGHT_UPLOADS` | `./data/uploads` | Temporary upload folder |
| `CASEWRIGHT_REGISTRATION` | `invite` | `invite`, `domain`, `open` or `closed`, until an administrator saves a choice |
| `CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION` | (off) | `1` allows the `domain` mode. Addresses are not verified (section 4) |
| `CASEWRIGHT_DEMO_MODE` | automatic | `1` sample cases, `0` real AI. Automatic: demo until a provider is set up. The admin setting overrides it |
| `CASEWRIGHT_TRUSTED_PROXY_HOPS` | `0` | Reverse proxies whose `X-Forwarded-For` entry is trusted |
| `CRON_TOKEN` | (none) | Enables `/api/cron/scan` (at least 16 characters) |
| `CASEWRIGHT_SCAN_HOURS` | `6` | Event Monitor interval |
| `CASEWRIGHT_MAX_UPLOAD_MB` | `25` | Upload size limit |
| `CASEWRIGHT_ARENA_SESSION_HOURS` | `6` | How long a Case Arena game stays joinable, counted from when it is opened |
| `CASEWRIGHT_ARENA_MAX_PLAYERS` | `100` | Most students in one Case Arena game |
| `CASEWRIGHT_ARENA_MAX_TEAMS` | `100` | Most teams (or individual players) in one game |
| `CASEWRIGHT_ARENA_EVAL_WORKERS` | `8` | Answers scored at the same time (own pool, separate from case writing). Lower it if your AI provider's rate limit is small |
| `CASEWRIGHT_ARENA_AUTO_DRAFT` | `1` | `0` stops drafting a game plan automatically for every new case. Each draft is one more AI request per case |
| `CASEWRIGHT_ARENA_MAX_EVALS_PER_GAME` | `2000` | AI scorings (including re-scorings) one game may use; after that, answers are scored by hand |
| `CASEWRIGHT_ARENA_MAX_ANSWERS_PER_ROUND` | `6` | Official answers (revisions) one team or student may send in a round |
| `ANTHROPIC_API_KEY`, `CASEWRIGHT_MODEL`, `CASEWRIGHT_SCREEN_MODEL` | | Optional paid Anthropic access from the environment |
| `RESEND_API_KEY`, `EMAIL_FROM` | | Email through the Resend API |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS` | | Email through SMTP |
| `CASEWRIGHT_AI_MIN_GAP` | 6 for `:free` models, else 0 | Minimum seconds between AI calls on one account |
| `PORT` | `8000` | Port the container listens on (set by hosts such as Render) |

Usage limits (rolling 24 hours) are set in the admin panel. Defaults: 5 cases per user and 20 in total,
2 cases in progress per user, 20 revisions per user and 100 in total, 15 learning materials per user and 60 in total, 5 manual scans per user and 30 in total,
30 source readings per user and 100 in total.

Fixed limits protect a small server:

* At most 4 source readings and news checks run at once, and 4 AI revisions, one of each per user. Further
  requests are refused (`429` for the same user, `503` otherwise) instead of queuing.
* Each case keeps its first draft and its 19 newest versions. A user's cases and versions hold at most about
  40 million characters; the oldest versions are dropped first. Saves and restores: 60 per 10 minutes.
* Word files: 5 MB of text markup and 300,000 elements; only the main text is read.
* Sign-in: 8 attempts per address and account in 15 minutes, 40 per address, and 100 failures per account over
  all addresses (an address that signed in to that account recently is exempt). The admin panel has no
  account-wide password limit, so strangers cannot lock an administrator out; wrong two-factor codes after a
  correct password are limited to 8 per 15 minutes. IPv6 addresses are counted per `/64`. These counters are
  held in memory and start again when the app restarts or wakes from sleep.

## 10. Voice recordings

* Live dictation works in Chrome and Edge with no server setup.
* Uploaded audio files are transcribed on the server only if the optional `faster-whisper` package is installed
  (`pip install faster-whisper`). It is not in the container image and needs more memory than small free plans offer.

## 11. How case writing works

Each case is written in six AI calls, each returning JSON that is checked against a schema: source analysis,
blueprint, narrative, stakeholders and exhibits, teaching note, quality review. Finished stages are saved, so a
retry continues where it stopped. If a provider is busy or over its limit, the next one in your order is tried,
or the case waits and says so. Free tiers have low daily limits, and quality varies between models: try a few and
read the results.

Optional learning materials (study cards, role-play, classroom materials) are one further call each, made after the
case is ready, from the case rather than the source. They use the drafting step's provider order and the same worker,
so they wait their turn with cases.

For news items whose article can't be read, Casewright gathers related news reports. If there is not enough
material, it says so instead of writing the case.

**Case Arena**: one call drafts the game blueprint (rounds, twists, puzzles, roles, shocks) from the student
material only; the instructor edits and approves it before teams can join. Each submission is scored by one call
against the round's rubric (the team's answer is passed as quoted data, never as instructions). Scores are clamped to
the rubric, unknown evidence ids are dropped, and feedback that overlaps the teaching note (7-word match) is held for
the instructor. Instructor overrides add a new score row; the original is kept and the change is logged with the
rubric version. Deadlines are kept by the server (2-second grace); resubmissions are idempotent by a client key.

Live updates use the WebSocket `/ws/arena/{sid}`, which only announces a new revision number; each client then
fetches the view it is allowed to see (instructor, projector or team), with 4-second polling as a fallback. Team
access uses signed tokens stored hashed; rejoining needs the team PIN (30 failed PINs in 5 minutes are refused).
The projector link carries its own read-only key. QR codes are drawn server-side with `segno`.

The game plan, answer scoring and debrief use the AI job named *Case Arena* in the admin panel, so they can be routed
to a different provider from case writing. Free-tier providers have daily request limits: a class of 100 can use a
large part of one. When a provider is at its limit, a scoring waits and retries a few times; if it still fails, the
answer shows as *failed* and the instructor scores it by hand or clicks *Re-evaluate* later. Designing a game on
request counts against the "Case Arena games" limits (admin panel, Settings); the plan drafted automatically with a
case does not. Rows for a game (students' names, answers, scores) are deleted with the game or with its case.

Live updates need WebSockets, which Render and `uvicorn[standard]` support. If a proxy blocks them, every screen falls
back to polling every 4 seconds; the console shows "Live" when the socket works and "Reconnecting…" when it does not.

## 12. Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q tests
```

Tests use temporary databases and make no real AI or email calls. Set `TEST_DATABASE_URL` to also run them
against PostgreSQL.

To change a dependency, edit `requirements.txt` and regenerate the lock file with the command at the top of it.

## 13. API overview

Endpoints are under `/api`. The web app signs in with a session cookie. Errors are `{"detail": "message"}`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/status` | Public: demo mode, AI services in use, registration mode |
| POST | `/api/auth/register`, `/api/auth/login`, `/api/auth/logout` | Accounts |
| POST | `/api/auth/password` | Change password |
| GET/PATCH | `/api/me` | Profile and email alert preference |
| POST | `/api/sources/read` | Read a URL / file / text / voice and suggest context |
| POST/GET | `/api/cases`, `/api/cases/{id}` | Start generation, list, open |
| PUT/DELETE | `/api/cases/{id}` | Save edits (creates a version), delete |
| POST | `/api/cases/{id}/retry`, `/api/cases/{id}/refine` | Try again; AI revision of one part |
| GET/POST | `/api/cases/{id}/versions`, `.../versions/{vid}/restore` | History |
| GET/POST | `/api/cases/{id}/materials` | Learning materials: status and content; generate or regenerate |
| GET | `/api/arena/meta` | Modes, forms, presets, power-ups and limits |
| GET | `/api/arena/sessions` | All your games with status, students and current leader |
| GET | `/api/arena/sessions/{sid}/rankings` | Every student or team ranked, with members and per-round quality (instructor only) |
| GET/POST | `/api/cases/{id}/arena` | List / create Case Arena games for a case (`{"preset"}` or custom rounds) |
| GET/DELETE | `/api/arena/sessions/{sid}` | Instructor view of a game / delete it |
| PUT | `/api/arena/sessions/{sid}/blueprint` | Save the game plan (`{"blueprint", "rev"}`; 409 if `rev` is stale) |
| POST | `/api/arena/sessions/{sid}/apply-preset`, `.../regenerate`, `.../open` | Change preset, redraft, open to teams |
| POST | `/api/arena/sessions/{sid}/action` | Game control (`start`, `release`, `pause`, `resume`, `extend`, `lock`, `reveal`, `end`, …) |
| POST | `/api/arena/sessions/{sid}/override`, `.../bonus`, `.../reevaluate`, `.../scores/{id}/approve` | Instructor scoring |
| POST | `/api/arena/sessions/{sid}/debrief` | Rebuild the debrief |
| GET | `/api/arena/sessions/{sid}/export.csv?kind=results\|audit` | Results or audit CSV |
| GET | `/api/arena/sessions/{sid}/qr.svg` | Join QR code |
| GET/POST/DELETE | `/api/arena/presets` | Your saved game presets |
| GET | `/api/arena/screen/{sid}?k=` | Projector view (read-only key) |
| GET | `/api/arena/lookup/{code}`, POST `/api/arena/join` | Team join (no account) |
| GET/PUT/POST | `/api/arena/play/state`, `.../draft`, `.../submit`, `.../puzzle`, `.../powerup`, `.../vote` | Team play (team token) |
| WS | `/ws/arena/{sid}` | Revision announcements (`?k=`, `?t=` or instructor cookie) |
| GET | `/api/cases/{id}/evidence` | Numbered evidence register (E1, E2…) cited by Case Arena |
| POST | `/api/cases/{id}/share` | Student link on/off, with or without study cards |
| GET | `/api/shared/{token}` | Public student view |
| GET | `/api/cases/{id}/export?part=case\|tn\|all\|cards\|roleplay\|classroom` | Word export |
| CRUD | `/api/watchlists`, POST `/api/watchlists/{id}/scan` | Event Monitor |
| GET/POST | `/api/events`, `/api/events/{id}/draft`, `/api/events/{id}/dismiss` | Case ideas |
| GET/POST | `/api/notifications`, `/api/notifications/read` | Inbox |
| POST | `/api/cron/scan` | External scheduler (`X-Cron-Token`) |
| various | `/api/admin/…` | Administrator panel |
| GET | `/health` | Health check |

## 14. Troubleshooting

| What you see | Likely cause and fix |
|---|---|
| The app does not start and mentions `CASEWRIGHT_SECRET` | Production mode with a missing or short secret. Set your own value of at least 32 characters |
| Cases are sample text | Demo mode: add a provider with a model and key, switch it on, put it in the writing order, and check **Settings → Demo mode** |
| A case stays on "waiting" | A provider is limited or unavailable, or its daily limit is reached. See **Usage** in the admin panel; add a backup provider or wait |
| Test connection fails | Wrong key or model name, or the free model was withdrawn. Copy both again from the provider's site |
| "A stored secret can't be read" | `CASEWRIGHT_SECRET` changed. Restore the old value, or enter provider keys again and run `reset-totp` |
| Cannot save a provider key | The development secret is in use and you are not on `localhost`. Set your own secret and restart |
| Sign-in does not stick | The address is `http://` while the app is in production mode. Use `https://` |
| A few wrong passwords block everyone | `CASEWRIGHT_TRUSTED_PROXY_HOPS` is wrong (section 5, step 7) |
| ngrok shows "endpoint is offline" or a 502 page | The tunnel or the app is not running, or the tunnel points to another port |
| No email arrives | Check `RESEND_API_KEY` and `EMAIL_FROM`, or the SMTP settings; SMTP is blocked on Render's free plan |

## 15. Going back to the previous version

1. Take a backup first (section 8).
2. Deploy the previous commit (with Docker, check it out and run `docker compose up -d --build`).
3. The database is only upgraded forwards. If the older version cannot use it, restore the backup taken before
   the update; changes made since then are lost.
4. If a key may have been exposed, revoke it on the provider's site and add a new one in the admin panel.
