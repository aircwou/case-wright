"""Central configuration, read from environment variables (and an optional .env file).

Only deployment settings live here. Settings an administrator can change while the app is
running are in settings.py (database), and AI providers and keys are in provider_store.py.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()

MODEL = os.getenv("CASEWRIGHT_MODEL", "claude-opus-5-5")
SCREEN_MODEL = os.getenv("CASEWRIGHT_SCREEN_MODEL", MODEL)
DEFAULT_SECRET = "dev-secret-change-me"
# Values published in this repository; never acceptable in production.
PUBLIC_SECRETS = {DEFAULT_SECRET, "change-me-to-a-long-random-string"}
MIN_SECRET_LENGTH = 32
SECRET = os.getenv("CASEWRIGHT_SECRET") or DEFAULT_SECRET
# Render sets RENDER_EXTERNAL_URL to the public https address of the service.
BASE_URL = (os.getenv("CASEWRIGHT_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL")
            or "http://localhost:8000").rstrip("/")
# A postgres:// or postgresql:// address. Empty means SQLite at DB_PATH.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_PATH = os.getenv("CASEWRIGHT_DB", str(ROOT / "data" / "casewright.db"))
SCAN_HOURS = float(os.getenv("CASEWRIGHT_SCAN_HOURS", "6"))
UPLOAD_DIR = Path(os.getenv("CASEWRIGHT_UPLOADS", str(ROOT / "data" / "uploads")))
MAX_UPLOAD_MB = int(os.getenv("CASEWRIGHT_MAX_UPLOAD_MB", "25"))

# Case Arena: live class games made from a finished case (see backend/arena.py).
ARENA_SESSION_HOURS = float(os.getenv("CASEWRIGHT_ARENA_SESSION_HOURS", "6"))   # a game stays joinable this long once opened
ARENA_MAX_PLAYERS = int(os.getenv("CASEWRIGHT_ARENA_MAX_PLAYERS", "100"))       # students in one game
ARENA_MAX_TEAMS = int(os.getenv("CASEWRIGHT_ARENA_MAX_TEAMS", "100"))           # teams (or solo players) in one game
ARENA_AUTO_DRAFT = os.getenv("CASEWRIGHT_ARENA_AUTO_DRAFT", "1") != "0"         # draft a game plan for every new case
ARENA_EVAL_WORKERS = int(os.getenv("CASEWRIGHT_ARENA_EVAL_WORKERS", "8"))       # answers scored at the same time
ARENA_MAX_EVALS_PER_GAME = int(os.getenv("CASEWRIGHT_ARENA_MAX_EVALS_PER_GAME", "2000"))  # AI scorings (and re-scorings) per game
ARENA_MAX_ANSWERS_PER_ROUND = int(os.getenv("CASEWRIGHT_ARENA_MAX_ANSWERS_PER_ROUND", "6"))  # official answers per team per round

# Live quiz: a Kahoot-style class game made from a finished case (see backend/quiz.py).
QUIZ_SESSION_HOURS = float(os.getenv("CASEWRIGHT_QUIZ_SESSION_HOURS", "6"))   # a quiz stays joinable this long once its lobby is opened
DB_POOL_MAX = max(2, int(os.getenv("CASEWRIGHT_DB_POOL_MAX", "12")))   # PostgreSQL connections: a class answering at once needs more than a few
QUIZ_MAX_PLAYERS = int(os.getenv("CASEWRIGHT_QUIZ_MAX_PLAYERS", "100"))       # players in one quiz


class ConfigError(RuntimeError):
    """The deployment settings are unsafe or unusable; the app must not start."""


def is_production() -> bool:
    """CASEWRIGHT_ENV decides when set ("production" or anything else). Otherwise the app counts
    as being in production when its public address is https or it is running on Render."""
    env = os.getenv("CASEWRIGHT_ENV", "").strip().lower()
    if env:
        return env in ("production", "prod")
    return BASE_URL.lower().startswith("https://") or bool(os.getenv("RENDER"))


def check_secret() -> None:
    """Refuse to run in production with a missing, published or short CASEWRIGHT_SECRET."""
    if not is_production():
        return
    if SECRET in PUBLIC_SECRETS or len(SECRET) < MIN_SECRET_LENGTH:
        raise ConfigError(
            f"CASEWRIGHT_SECRET must be set to your own random value of at least {MIN_SECRET_LENGTH} "
            "characters in production. Generate one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\"")


def secure_cookies() -> bool:
    """Session cookies are marked Secure in production, whatever the base address says."""
    return is_production() or BASE_URL.lower().startswith("https")


def domain_registration_allowed() -> bool:
    """Addresses are not verified, so "domain" registration lets anyone who knows an allowed domain
    sign up. It works only when the owner switches it on here."""
    return os.getenv("CASEWRIGHT_ALLOW_DOMAIN_REGISTRATION", "").strip() == "1"


def cron_token() -> str:
    """Shared secret for the external cron endpoint. Empty means the endpoint is off."""
    return os.getenv("CRON_TOKEN", "").strip()


def has_ai_credentials() -> bool:
    """Anthropic credentials supplied through the environment (the optional paid adapter)."""
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


SMTP = {
    "host": os.getenv("SMTP_HOST", ""),
    "port": int(os.getenv("SMTP_PORT", "587")),
    "user": os.getenv("SMTP_USER", ""),
    "password": os.getenv("SMTP_PASSWORD", ""),
    "from": os.getenv("SMTP_FROM", "Casewright <no-reply@localhost>"),
    "tls": os.getenv("SMTP_TLS", "1") == "1",
}
