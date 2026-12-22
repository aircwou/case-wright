"""Emails sent over an account's life: welcome, and a reminder that a finished case is not shared yet.

They respect the person's email_alerts choice and the administrator's email switch, and mention
nothing from a case except its title."""
import logging

from .. import config
from ..core import db, mailer

log = logging.getLogger("casewright.lifecycle")

NUDGE_AFTER = 3 * 86400    # a ready case this old that is still not shared
NUDGE_WINDOW = 30 * 86400  # older ones are left alone, so switching this on never mails about old cases
NUDGE_BATCH = 50           # people per cron run


def welcome(user_id: str) -> None:
    """Email a new account a link to write its first case. Never raises."""
    try:
        u = db.q1("SELECT email, name, email_alerts FROM users WHERE id=? AND disabled=0", (user_id,))
        if u and u["email_alerts"] and mailer.email_enabled():
            mailer.send_welcome(u["email"], u["name"], f"{config.BASE_URL}/#/new")
    except Exception as e:
        log.error("Could not send a welcome email: %s", e.__class__.__name__)


def nudge_unshared() -> int:
    """One reminder per person about their newest ready, unshared case. Returns how many people were emailed.
    Each case is reminded about once: nudged_at records it, so running this again sends nothing new."""
    if not mailer.email_enabled():
        return 0
    t = db.now()
    rows = db.q("""SELECT c.id, c.user_id, c.title FROM cases c JOIN users u ON u.id=c.user_id
                   WHERE c.status='ready' AND c.share_token IS NULL AND c.nudged_at IS NULL
                     AND c.created_at<=? AND c.created_at>=? AND u.disabled=0 AND u.email_alerts=1
                   ORDER BY c.created_at DESC""", (t - NUDGE_AFTER, t - NUDGE_WINDOW))
    newest: dict[str, dict] = {}
    for r in rows:
        newest.setdefault(r["user_id"], r)
    sent = 0
    for uid, case in list(newest.items())[:NUDGE_BATCH]:
        try:
            user = db.q1("SELECT * FROM users WHERE id=?", (uid,))
            # Claim first: an overlapping run then finds nothing left to send.
            if not db.ex("""UPDATE cases SET nudged_at=? WHERE id=? AND nudged_at IS NULL""", (t, case["id"])):
                continue
            db.ex("""UPDATE cases SET nudged_at=? WHERE user_id=? AND status='ready' AND share_token IS NULL
                     AND nudged_at IS NULL AND created_at<=?""", (t, uid, t - NUDGE_AFTER))
            mailer.send_share_reminder(user, case["title"], f"{config.BASE_URL}/#/case/{case['id']}")
            sent += 1
        except Exception as e:
            log.error("Could not send a share reminder: %s", e.__class__.__name__)
    return sent
