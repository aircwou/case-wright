# Casewright: Setup and Deployment

Casewright is one Python web service (FastAPI) that also serves the JavaScript front end.
Data lives in a single SQLite file under `data/`. No separate database server or build step is needed.

## 1. Requirements

* Python 3.10 or newer
* An Anthropic API key for real case generation (without it the app runs in **demo mode** with sample content)
* Outbound internet access to `api.anthropic.com`, news sites, and `news.google.com` (for the Event Monitor)
* Optional: an SMTP mailbox for email alerts

## 2. Run on your own computer (10 minutes)

```bash
cd casewright
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
# edit .env: set ANTHROPIC_API_KEY and CASEWRIGHT_SECRET
python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 and create an account.

Get an API key at https://console.anthropic.com (Settings → API keys).

## 3. Run with Docker

```bash
cp .env.example .env      # then edit it
docker compose up -d --build
```

The app listens on port 8000. The `./data` folder is mounted as a volume so cases survive restarts.

## 4. Put it on the internet

Any host that runs a Docker container or a Python process works: a university VM, AWS Lightsail/EC2,
Azure App Service, Google Cloud Run (with a persistent volume), Render or Railway (add a persistent disk mounted at `/app/data`).

1. Set `CASEWRIGHT_BASE_URL` to the public address, for example `https://cases.youruniversity.edu`.
   It is used in emails and student share links.
2. Serve it over HTTPS. On a VM, the simplest is Caddy:
   ```
   cases.youruniversity.edu {
       reverse_proxy localhost:8000
   }
   ```
3. Run a **single** app process (one container or one `uvicorn` worker). The Event Monitor scheduler and background
   case writing run inside that process; several workers would scan the news several times.
4. Keep it running with Docker's `restart: unless-stopped` (already in `docker-compose.yml`) or a systemd service:
   ```ini
   [Unit]
   Description=Casewright
   After=network.target
   [Service]
   WorkingDirectory=/opt/casewright
   ExecStart=/opt/casewright/.venv/bin/uvicorn backend.app:app --host 127.0.0.1 --port 8000
   Restart=always
   [Install]
   WantedBy=multi-user.target
   ```

## 5. Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | (none) | Enables real AI generation. Without it: demo mode |
| `CASEWRIGHT_MODEL` | `claude-opus-5-5` | Model for case writing |
| `CASEWRIGHT_SCREEN_MODEL` | same as above | Model for scoring news items. `claude-sonnet-5-5` or `claude-haiku-5-5` lowers monitor cost |
| `CASEWRIGHT_SECRET` | dev value | Set a long random string |
| `CASEWRIGHT_BASE_URL` | `http://localhost:8000` | Public address used in emails and links |
| `CASEWRIGHT_DB` | `./data/casewright.db` | Database file |
| `CASEWRIGHT_SCAN_HOURS` | `6` | Event Monitor interval |
| `CASEWRIGHT_DEMO_MODE` | auto | `1` forces demo mode (training), `0` forces real mode |
| `CASEWRIGHT_MAX_UPLOAD_MB` | `25` | Upload size limit |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS` | (none) | Email alerts. Gmail/Google Workspace: `smtp.gmail.com`, port 587, an app password |

## 6. Voice recordings

* **Speak now** (live dictation) works in Chrome and Edge with no server setup.
* **Uploaded audio files** (mp3, m4a, wav…) are transcribed on the server with the open-source
  `faster-whisper` model. Install it with `pip install faster-whisper` (about 500 MB download on first use).
  Without it, Casewright asks the professor to use dictation or typed text instead.

## 7. How the AI pipeline works

Each case is written in six Claude calls, each returning schema-validated JSON (structured outputs):

1. **Source analysis**: facts, every figure with its source wording, actors, tensions, suggested context, case-worthiness score
2. **Blueprint**: protagonist, decision question, 2 to 4 options with pros/cons, learning objectives, frameworks, outline
3. **Narrative**: opening, body sections, closing, at the chosen length and language
4. **Stakeholders and exhibits**: 4 to 7 stakeholders, 3 to 5 internally consistent tables, invented values labelled
5. **Teaching note**: synopsis, assignment questions, 80-minute session plan, model answers, board plan, rubric
6. **Quality review**: nine editorial checks, source fidelity, list of illustrative elements, suggestions

The **Draft as case** button on a monitored news item first tries to read the article. If the site blocks it,
Claude's web search and web fetch tools assemble a sourced dossier from reputable reports.

Calls use adaptive thinking and streaming, and the server-side refusal fallback (`fallbacks: "default"`).
Rough cost per full case with Claude Opus 5.5 is in the order of US$0.50 to US$1.50, depending on source and
case length (an estimate; check actual usage in the Anthropic Console).

## 8. Backups and updates

* Back up the `data/` folder daily (it holds the database and uploads). SQLite runs in WAL mode; copying the
  folder while the app is idle, or using `sqlite3 data/casewright.db ".backup backup.db"`, is safe.
* To update: stop the app, replace the code, `pip install -r requirements.txt`, start it again.
  Tables are created automatically.

## 9. Tests

```bash
pip install pytest
python -m pytest -q tests
```

The tests run in demo mode with the network mocked, and drive the real six-stage pipeline with a fake Claude
to check every stage's wiring and every JSON schema.

## 10. API overview

All endpoints are under `/api` and use a session cookie (or `Authorization: Bearer <token>`).

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/register`, `/api/auth/login`, `/api/auth/logout` | Accounts |
| GET/PATCH | `/api/me` | Profile and email alert preference |
| POST | `/api/sources/read` | Read a URL / file / text / voice and suggest context |
| POST/GET | `/api/cases`, `/api/cases/{id}` | Start generation, list, open |
| PUT | `/api/cases/{id}` | Save edits (creates a version) |
| POST | `/api/cases/{id}/refine` | AI revision of one part from a plain-language instruction |
| GET/POST | `/api/cases/{id}/versions`, `.../versions/{vid}/restore` | History |
| POST | `/api/cases/{id}/share` | Student link on/off |
| GET | `/api/shared/{token}` | Public student view |
| GET | `/api/cases/{id}/export?part=case\|tn\|all` | Word export |
| CRUD | `/api/watchlists`, POST `/api/watchlists/{id}/scan` | Event Monitor |
| GET/POST | `/api/events`, `/api/events/{id}/draft`, `/api/events/{id}/dismiss` | Case ideas |
| GET/POST | `/api/notifications`, `/api/notifications/read` | Inbox |
