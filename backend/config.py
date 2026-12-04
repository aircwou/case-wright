"""Central configuration, read from environment variables (and an optional .env file)."""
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
SECRET = os.getenv("CASEWRIGHT_SECRET", "dev-secret-change-me")
BASE_URL = os.getenv("CASEWRIGHT_BASE_URL", "http://localhost:8000").rstrip("/")
DB_PATH = os.getenv("CASEWRIGHT_DB", str(ROOT / "data" / "casewright.db"))
SCAN_HOURS = float(os.getenv("CASEWRIGHT_SCAN_HOURS", "6"))
UPLOAD_DIR = Path(os.getenv("CASEWRIGHT_UPLOADS", str(ROOT / "data" / "uploads")))
MAX_UPLOAD_MB = int(os.getenv("CASEWRIGHT_MAX_UPLOAD_MB", "25"))


def has_ai_credentials() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def demo_mode() -> bool:
    """Demo mode returns sample content instead of calling Claude."""
    flag = os.getenv("CASEWRIGHT_DEMO_MODE")
    if flag is not None and flag != "":
        return flag == "1"
    return not has_ai_credentials()


SMTP = {
    "host": os.getenv("SMTP_HOST", ""),
    "port": int(os.getenv("SMTP_PORT", "587")),
    "user": os.getenv("SMTP_USER", ""),
    "password": os.getenv("SMTP_PASSWORD", ""),
    "from": os.getenv("SMTP_FROM", "Casewright <no-reply@localhost>"),
    "tls": os.getenv("SMTP_TLS", "1") == "1",
}
