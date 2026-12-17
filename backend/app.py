"""Casewright web server: JSON API + the single-page front end."""
import html
import logging
from contextlib import asynccontextmanager

from fastapi import Cookie, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.middleware.gzip import GZipMiddleware

from .live import arena_session, quiz
from .accounts import auth
from . import config
from .core import crypto, db
from .sources import fetch, ingest, monitor
from .cases import jobs
from .web import assets, limits, security
from .ai_services import llm
from .routes import accounts, admin, arena, cases, cron, quiz as quiz_routes, watch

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
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)   # last added = outermost: it packs what the others return


@app.exception_handler(ingest.IngestError)
async def _ingest_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(fetch.FetchError)
async def _fetch_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(llm.AIError)
async def _ai_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(arena_session.Unavailable)
async def _arena_unavailable(_, e):
    return JSONResponse({"detail": str(e)}, status_code=503)


@app.exception_handler(quiz.QuizError)
async def _quiz_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=e.status)


@app.exception_handler(crypto.SecretError)
async def _secret_err(_, e):
    return JSONResponse({"detail": str(e)}, status_code=500)


def _printable(value):
    """Text that can always be sent back (a lone surrogate cannot be encoded)."""
    return value.encode("utf-8", "replace").decode() if isinstance(value, str) else value


@app.exception_handler(RequestValidationError)
async def _invalid(_, e):
    # Where and what, but never the input itself: it may hold a password, or text that cannot be encoded.
    return JSONResponse({"detail": [{"type": err.get("type", ""), "loc": [_printable(x) for x in err.get("loc", ())],
                                     "msg": _printable(str(err.get("msg", "")))[:300]}
                                    for err in e.errors()[:20]]}, status_code=422)


@app.exception_handler(UnicodeEncodeError)
async def _unencodable(_, e):
    return JSONResponse({"detail": "The text contains characters that can't be used."}, status_code=400)


for module in (accounts, cases, watch, admin, cron, arena, quiz_routes):
    app.include_router(module.router)


# ============================================================ front end

app.mount("/static", assets.FastStatic(directory=FRONTEND), name="static")


def _landing() -> HTMLResponse:
    """The public landing page: no sign-in, no API calls. Search engines and link previews need
    absolute addresses, so the public address is filled in here."""
    page = assets.page("landing.html").replace("{{FORWARD}}", assets.LANDING_FORWARD)
    return HTMLResponse(page.replace("{{BASE_URL}}", html.escape(config.BASE_URL)))


@app.get("/")
def index(cw_session: str | None = Cookie(default=None)):
    """The app for someone who is signed in, the landing page for everyone else. Links of the form
    /#/... reach here without the part after #; landing.js sends those on to /app."""
    signed_in = bool(cw_session) and auth.session_for(cw_session) is not None
    resp = HTMLResponse(assets.page("index.html")) if signed_in else _landing()
    resp.headers["Cache-Control"] = "no-cache"  # the answer changes on sign-in and sign-out
    resp.headers["Vary"] = "Cookie"
    return resp


@app.get("/app")
def application():
    return HTMLResponse(assets.page("index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/assets/{name}", include_in_schema=False)
def merged_asset(name: str):
    """The merged scripts and stylesheets of the pages (see web/assets.py). The name is a hash of the content."""
    hit = assets.bundle(name)
    if not hit:
        return PlainTextResponse("Not found", status_code=404)
    return Response(hit[0], media_type=hit[1], headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/welcome")
def welcome():
    """The landing page, also for someone who is signed in."""
    return _landing()


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return f"User-agent: *\nDisallow: /api/\nDisallow: /admin\n\nSitemap: {config.BASE_URL}/sitemap.xml\n"


@app.get("/sitemap.xml")
def sitemap():
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           f"  <url><loc>{html.escape(config.BASE_URL)}/</loc></url>\n"
           "</urlset>\n")
    return Response(xml, media_type="application/xml")


@app.get("/health")
async def health():  # async on purpose: it must answer even when every worker thread is busy
    return {"ok": True}
