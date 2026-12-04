"""Endpoints for an external cron service (/api/cron/*). Owned by the accounts-and-security developer."""
import hmac
import logging
import threading

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from .. import auth, config, monitor, security

router = APIRouter()
log = logging.getLogger("casewright.cron")

MIN_TOKEN_LENGTH = 16


def _scan() -> None:
    try:
        monitor.scan_all()
    except Exception:
        log.exception("Scan started by cron failed")


@router.post("/api/cron/scan")
def cron_scan(request: Request, x_cron_token: str | None = Header(default=None)):
    token = config.cron_token()
    if len(token) < MIN_TOKEN_LENGTH:
        raise HTTPException(404, "Not Found")
    security.rate_limit(f"cron:{security.client_ip(request)}", 10, 60)
    if not hmac.compare_digest((x_cron_token or "").encode(), token.encode()):
        raise HTTPException(401, "Not authorised.")
    auth.purge_sessions()
    if monitor.scan_running():
        return {"ok": True, "started": False, "reason": "A scan is already running."}
    threading.Thread(target=_scan, name="cron-scan", daemon=True).start()
    return JSONResponse({"ok": True, "started": True}, status_code=202)
