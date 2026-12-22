"""Email delivery. Every notification is also stored for the in-app inbox,
so professors never miss an alert even if email is not configured.

Two ways to send, chosen by environment variables:
  * an HTTPS email API (Resend), when RESEND_API_KEY is set. Use this on hosts that block SMTP ports.
  * SMTP, when SMTP_HOST is set.
"""
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from .. import config
from . import db, settings

log = logging.getLogger("casewright.mail")

RESEND_URL = "https://api.resend.com/emails"
# Control characters and Unicode line separators: never allowed in a header.
_HEADER_BREAKS = re.compile(r"[\x00-\x1f\x7f-\x9f  ]+")


def _api_key() -> str:
    return os.getenv("RESEND_API_KEY", "").strip()


def _sender() -> str:
    return _one_line(os.getenv("EMAIL_FROM", "").strip() or config.SMTP["from"])


def _one_line(value) -> str:
    return _HEADER_BREAKS.sub(" ", str(value or "")).strip()


def email_configured() -> bool:
    return bool(_api_key() or config.SMTP["host"])


def email_enabled() -> bool:
    """Configured on the server and not switched off by an administrator in Settings."""
    return email_configured() and settings.get("email_enabled")


def _send_api(to: str, subject: str, text: str, html: str | None) -> None:
    body = {"from": _sender(), "to": [to], "subject": subject, "text": text}
    if html:
        body["html"] = html
    r = httpx.post(RESEND_URL, json=body, headers={"Authorization": f"Bearer {_api_key()}"},
                   timeout=30, follow_redirects=False)
    if not 200 <= r.status_code < 300:
        # The status only: response bodies and request headers stay out of the log.
        reason = ""
        try:  # Resend explains the refusal in a short "message" (for example an unverified sender)
            reason = _one_line(r.json().get("message", ""))[:200]
        except Exception:
            pass
        err = RuntimeError(f"email service returned HTTP {r.status_code}")
        err.reason = reason  # for the administrator's screen only: response bodies stay out of the log
        raise err


def _send_smtp(to: str, subject: str, text: str, html: str | None) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = _sender()
    msg["To"] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    host, port = config.SMTP["host"], config.SMTP["port"]
    context = ssl.create_default_context()  # verifies the server's certificate and name
    implicit_tls = config.SMTP["tls"] and port == 465
    server = (smtplib.SMTP_SSL(host, port, timeout=30, context=context) if implicit_tls
              else smtplib.SMTP(host, port, timeout=30))
    with server as s:
        if config.SMTP["tls"] and not implicit_tls:
            s.starttls(context=context)
        if config.SMTP["user"]:
            s.login(config.SMTP["user"], config.SMTP["password"])
        s.send_message(msg)


last_error = ""  # why the latest send failed, for the administrator's screen


def send_email(to: str, subject: str, text: str, html: str | None = None) -> bool:
    """Send one message. Returns False (and logs) instead of raising."""
    global last_error
    last_error = ""
    if not email_configured():
        last_error = "Email is not set up on this server."
        return False
    if not settings.get("email_enabled"):
        last_error = "Email is switched off in Settings."
        return False
    try:
        send = _send_api if _api_key() else _send_smtp
        send(_one_line(to), _one_line(subject), text, html)
        return True
    except Exception as e:  # never let email break a scan or a finished case
        last_error = _one_line(f"{e}: {e.reason}" if getattr(e, "reason", "") else e)[:300]
        log.warning("Email to %s failed: %s", _one_line(to), _one_line(e)[:300])
        return False


def notify(user: dict, subject: str, text: str, html: str | None = None, link: str = "") -> None:
    """Email the user (if wanted) and store the message in their inbox. Never raises."""
    try:
        subject = _one_line(subject)
        emailed = False
        if user.get("email_alerts", 1):
            emailed = send_email(user["email"], subject, text, html)
        db.ex("INSERT INTO notifications (id,user_id,subject,body,link,emailed,read,created_at) VALUES (?,?,?,?,?,?,0,?)",
              (db.new_id(), user["id"], subject, text.replace("\x00", ""), link, int(emailed), db.now()))
    except Exception:
        log.exception("Could not record a notification")


# ---- account emails (sent straight to one person, not stored in the inbox)

def send_invitation(to: str, link: str, note: str = "") -> bool:
    text = ("You have been invited to Casewright, a tool for writing teaching cases.\n\n"
            f"Create your account here:\n{link}\n\n"
            + (f"Note from the administrator: {_one_line(note)}\n\n" if note else "")
            + "The link expires, so please use it soon. If you did not expect this, ignore this email.")
    return send_email(to, "You are invited to Casewright", text)


def send_temporary_password(to: str, password: str, sign_in_url: str) -> bool:
    text = ("An administrator reset your Casewright password.\n\n"
            f"Temporary password: {password}\n\n"
            f"Sign in at {sign_in_url} with this password. You will be asked to choose a new one straight away.\n\n"
            "If you did not expect this, tell your administrator.")
    return send_email(to, "Your temporary Casewright password", text)


def send_password_reset(to: str, link: str, minutes: int) -> bool:
    text = ("Someone asked to reset the password for your Casewright account. If that was you, choose a new "
            f"password here:\n{link}\n\n"
            f"The link works once and expires in {minutes} minutes. If you did not ask for this, ignore this email: "
            "your password has not changed.")
    return send_email(to, "Reset your Casewright password", text)


def send_welcome(to: str, name: str, link: str) -> bool:
    text = (f"Welcome to Casewright, {_one_line(name) or 'and thank you for joining'}.\n\n"
            "Casewright turns an article, a file or your own idea into a teaching case with a teaching note. "
            "It takes a few minutes, and you can close the page while it works.\n\n"
            f"Write your first case:\n{link}\n\n"
            "You can turn these emails off any time in Settings.")
    return send_email(to, "Welcome to Casewright", text)


def send_share_reminder(user: dict, title: str, link: str) -> None:
    title = _one_line(title)[:120]
    text = (f"Your case \"{title}\" is ready but you have not shared it with students yet.\n\n"
            f"Open it, check it over and get a student link:\n{link}\n\n"
            "You can turn these emails off any time in Settings.")
    notify(user, f"Ready to share: {title}", text, link=link.replace(config.BASE_URL, "", 1).lstrip("/"))
