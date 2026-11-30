"""Email and SMS. Every message goes to the outbox first and is sent when the channel is online.

Email: Render's free plan blocks outgoing SMTP, so each email is posted over HTTPS to the Vercel function
frontend/api/send-email.js, which sends it with Gmail. Direct SMTP is used only when no relay is set.

Messages for a channel that is not configured are kept with status "logged" so the owner can still
read them in the app. Failed sends are retried on the next flush.
"""
import smtplib
import threading
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import httpx

from . import db, technicians
from .config import settings

_flush_lock = threading.Lock()


def recipients():
    people = [("owner", settings.owner_name, settings.owner_email, settings.owner_phone)]
    tech = technicians.primary()
    if tech:
        people.append(("technician", tech["name"], tech.get("email", ""), tech.get("phone", "")))
    return people


def queue(case_id, subject, email_text, sms_text):
    """Queue one email and one SMS for the owner and for the technician. Email and SMS always go together."""
    ids = []
    for role, name, email, phone in recipients():
        e_status = "queued" if (settings.email_enabled and email) else "logged"
        s_status = "queued" if (settings.sms_enabled and phone) else "logged"
        ids.append(db.add_outbox(case_id, "email", f"{name} <{email or 'email not set'}> ({role})",
                                 subject, email_text, e_status))
        ids.append(db.add_outbox(case_id, "sms", f"{name} {phone or '(phone not set)'} ({role})",
                                 subject, sms_text, s_status))
    return ids


def summary(what):
    """One honest line for the case timeline about where the messages went."""
    ch = [c for c in ("email" if settings.email_enabled else None, "SMS" if settings.sms_enabled else None) if c]
    who = "the owner and the technician" if technicians.primary() else "the owner"
    if ch:
        return f"{what} sent to {who} by {' and '.join(ch)}"
    return f"{what} saved in Messages (email and SMS are not set up on the backend)"


def send_to(case_id, person, subject, email_text, sms_text):
    """Queue an email and an SMS for one named person, for example a technician being asked for a job."""
    ids = []
    if person.get("email"):
        ids.append(db.add_outbox(case_id, "email", f"{person['name']} <{person['email']}> (technician)", subject,
                                 email_text, "queued" if settings.email_enabled else "logged"))
    if person.get("phone"):
        ids.append(db.add_outbox(case_id, "sms", f"{person['name']} {person['phone']} (technician)", subject,
                                 sms_text, "queued" if settings.sms_enabled else "logged"))
    return ids


def _send_email(to_addr, subject, body):
    if settings.email_relay_enabled:
        r = httpx.post(settings.email_relay_url, timeout=30,
                       headers={"Authorization": f"Bearer {settings.email_relay_secret}"},
                       json={"to": to_addr, "subject": subject, "text": body})
        if r.status_code >= 400:
            raise RuntimeError(f"email function answered {r.status_code}: {r.text[:150]}")
        return
    msg = MIMEMultipart()
    msg["From"], msg["To"], msg["Subject"] = settings.email_from, to_addr, subject
    msg.attach(MIMEText(body, "plain", "utf-8"))
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
        s.starttls()
        s.login(settings.smtp_user, settings.smtp_password)
        s.sendmail(settings.email_from, [to_addr], msg.as_string())


def _send_sms(phone, text):
    if settings.sms_provider == "twilio":
        r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_sid}/Messages.json",
                       auth=(settings.twilio_sid, settings.twilio_token), timeout=15,
                       data={"From": settings.twilio_from, "To": phone, "Body": text[:600]})
    elif settings.sms_provider == "fast2sms":
        r = httpx.post("https://www.fast2sms.com/dev/bulkV2", timeout=15,
                       headers={"authorization": settings.fast2sms_key},
                       json={"route": "q", "message": text[:600], "language": "unicode",
                             "numbers": phone.replace("+91", "").replace("-", "")})
    else:
        raise RuntimeError("no SMS provider")
    r.raise_for_status()


def _address(recipient, channel):
    # recipient looks like "Name <a@b.com> (role)" or "Name +91... (role)"
    if channel == "email":
        return recipient.split("<", 1)[1].split(">", 1)[0]
    return recipient.rsplit(" (", 1)[0].split(" ")[-1]


def flush():
    """Try to send everything queued. Safe to call often; returns how many were sent."""
    if not _flush_lock.acquire(blocking=False):
        return 0                    # another flush is still sending; never send a message twice
    try:
        sent = 0
        for m in db.pending_outbox():
            try:
                if m["channel"] == "email":
                    _send_email(_address(m["recipient"], "email"), m["subject"], m["body"])
                else:
                    _send_sms(_address(m["recipient"], "sms"), m["body"])
                db.update_outbox(m["id"], status="sent", sent_at=db.now(), attempts=m["attempts"] + 1, error="")
                sent += 1
            except Exception as e:  # noqa: BLE001 - offline or provider error: keep it queued
                db.update_outbox(m["id"], status="failed", attempts=m["attempts"] + 1, error=str(e)[:200])
        return sent
    finally:
        _flush_lock.release()
