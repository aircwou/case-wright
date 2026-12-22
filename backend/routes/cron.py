"""Endpoints for an external cron service (/api/cron/*)."""
import hmac
import logging
import threading

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from ..accounts import auth, lifecycle
from .. import config
from ..sources import monitor
from ..web import security

router = APIRouter()
log = logging.getLogger("casewright.cron")

MIN_TOKEN_LENGTH = 16


def _scan() -> None:
    try:
        monitor.scan_all()
    except Exception:
        log.exception("Scan started by cron failed")


def _nudge() -> None:
    try:
        lifecycle.nudge_unshared()
    except Exception:
        log.exception("Share reminders started by cron failed")


@router.post("/api/cron/scan")
def cron_scan(request: Request, x_cron_token: str | None = Header(default=None)):
    token = config.cron_token()
    if len(token) < MIN_TOKEN_LENGTH:
        raise HTTPException(404, "Not Found")
    security.rate_limit(f"cron:{security.ip_key(request)}", 10, 60)
    if not hmac.compare_digest((x_cron_token or "").encode(), token.encode()):
        raise HTTPException(401, "Not authorised.")
    auth.purge_sessions()
    threading.Thread(target=_nudge, name="cron-nudge", daemon=True).start()  # emails the "not shared yet" reminders
    if monitor.scan_running():
        return {"ok": True, "started": False, "reason": "A scan is already running."}
    threading.Thread(target=_scan, name="cron-scan", daemon=True).start()
    return JSONResponse({"ok": True, "started": True}, status_code=202)
