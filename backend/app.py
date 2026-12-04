"""Casewright web server: JSON API + the single-page front end."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import ai, config, crypto, db, fetch, ingest, jobs, limits, monitor, security
from .routes import accounts, admin, cases, cron, watch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("casewright")

FRONTEND = config.ROOT / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.check_secret()  # refuses to start an unsafe production deployment
    db.init()
    if config.is_production() and db.backend() == "sqlite":
        log.warning("Using SQLite in production. On hosting without a persistent disk, set DATABASE_URL "
                    "or all data will be lost on restart.")
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    jobs.resume_interrupted()
    if not getattr(app.state, "no_scheduler", False):
        monitor.start_scheduler()
    yield


app = FastAPI(title="Casewright", version="1.0.0", lifespan=lifespan, **security.app_kwargs())
limits.install(app)
security.install(app)


@app.exception_handler(ingest.IngestError)
async def _ingest_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(fetch.FetchError)
async def _fetch_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(ai.AIError)
async def _ai_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(crypto.SecretError)
async def _secret_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=500)


for module in (accounts, cases, watch, admin, cron):
    app.include_router(module.router)


# ============================================================ front end

app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


@app.get("/health")
def health():
    return {"ok": True}
