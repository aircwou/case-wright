"""Run Casewright on your own computer with a quick admin login: no two-factor code.

    python scripts/dev_server.py

Sign in at http://localhost:8000/admin with  admin@admin  /  admin  and any digits as the code.

This is a convenience for testing only, and it is built so it cannot be used on a real site:
  * the quick login is added here, while the app's own sign-in code is not changed;
  * it listens on 127.0.0.1 only, and uses its own throwaway SQLite file (data/dev.db);
  * it refuses to start when DATABASE_URL, RENDER or a production CASEWRIGHT_ENV is set.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EMAIL, PASSWORD = "admin@admin", "admin"
HOST, PORT = "127.0.0.1", int(os.getenv("PORT", "8000"))

# Refuse anything that looks like a real deployment, before the app (and its .env file) is loaded.
for name in ("RENDER", "DATABASE_URL"):
    if os.environ.get(name):
        sys.exit(f"Refusing to start: {name} is set. This launcher is for local testing only.")
if os.environ.get("CASEWRIGHT_ENV", "development").strip().lower() in ("production", "prod"):
    sys.exit("Refusing to start: CASEWRIGHT_ENV says production.")

# Set these first: the app fills in anything missing from .env, which holds the real database address.
os.environ["DATABASE_URL"] = ""
os.environ["CASEWRIGHT_ENV"] = "development"
os.environ["CASEWRIGHT_BASE_URL"] = f"http://localhost:{PORT}"
os.environ.setdefault("CASEWRIGHT_DB", str(ROOT / "data" / "dev.db"))
os.environ.setdefault("CASEWRIGHT_DEMO_MODE", "1")
Path(os.environ["CASEWRIGHT_DB"]).parent.mkdir(parents=True, exist_ok=True)

import uvicorn  # noqa: E402

from backend.accounts import auth  # noqa: E402
from backend import config
from backend.core import db
from backend.app import app  # noqa: E402
from backend.routes import admin  # noqa: E402

if config.is_production() or db.backend() != "sqlite":
    sys.exit("Refusing to start: this is not a local SQLite setup.")


def _quick_code(user: dict, code: str) -> bool:
    """Accept any code for the quick account only; every other account is checked as usual."""
    return True if user["email"] == EMAIL else _real_check_code(user, code)


_real_check_code = admin._check_code
admin._check_code = _quick_code


def seed() -> None:
    db.init()
    row = db.q1("SELECT id FROM users WHERE email=?", (EMAIL,))
    if row:
        db.ex("UPDATE users SET role='admin', disabled=0 WHERE id=?", (row["id"],))
        auth.set_password(row["id"], PASSWORD)
    else:
        db.ex("INSERT INTO users (id,email,name,password_hash,created_at,role) VALUES (?,?,?,?,?,'admin')",
              (db.new_id(), EMAIL, "Local admin", auth.hash_password(PASSWORD), db.now()))


if __name__ == "__main__":
    seed()
    print(f"\n  Casewright (local test mode): http://localhost:{PORT}")
    print(f"  Admin: http://localhost:{PORT}/admin   email {EMAIL}   password {PASSWORD}   code: any digits\n")
    uvicorn.run(app, host=HOST, port=PORT, workers=1)
