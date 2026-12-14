import logging
import smtplib
import threading
from email.message import EmailMessage

from app.core.config import settings

log = logging.getLogger(__name__)


def _send_sync(to: str, subject: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = f"{settings.mail_from_name} <{settings.mail_from}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    try:
        if settings.smtp_use_ssl:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
                smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(msg)
    except Exception:  # email must never break an API request or a pay cycle
        log.exception("could not send email to %s", to)


def send_email(to: str, subject: str, text: str) -> None:
    """Send in a daemon thread so a slow SMTP server does not block the request."""
    if not settings.email_enabled:
        log.info("email disabled, skipped %r for %s", subject, to)
        return
    threading.Thread(target=_send_sync, args=(to, subject, text), daemon=True).start()
