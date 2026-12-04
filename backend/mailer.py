"""Email delivery. Every notification is also stored for the in-app inbox,
so professors never miss an alert even if email is not configured."""
import logging
import smtplib
from email.message import EmailMessage

from . import config, db

log = logging.getLogger("casewright.mail")


def email_configured() -> bool:
    return bool(config.SMTP["host"])


def send_email(to: str, subject: str, text: str, html: str | None = None) -> bool:
    if not email_configured():
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.SMTP["from"]
    msg["To"] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP(config.SMTP["host"], config.SMTP["port"], timeout=30) as s:
            if config.SMTP["tls"]:
                s.starttls()
            if config.SMTP["user"]:
                s.login(config.SMTP["user"], config.SMTP["password"])
            s.send_message(msg)
        return True
    except Exception as e:  # never let email break a scan
        log.warning("Email to %s failed: %s", to, e)
        return False


def notify(user: dict, subject: str, text: str, html: str | None = None, link: str = "") -> None:
    emailed = False
    if user.get("email_alerts", 1):
        emailed = send_email(user["email"], subject, text, html)
    db.ex("INSERT INTO notifications (id,user_id,subject,body,link,emailed,read,created_at) VALUES (?,?,?,?,?,?,0,?)",
          (db.new_id(), user["id"], subject, text, link, int(emailed), db.now()))
