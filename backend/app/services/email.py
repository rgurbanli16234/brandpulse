"""Minimal SMTP sender.

Email is optional: with no ``SMTP_*`` configuration the app logs that an email
was skipped and continues. Message bodies (which may contain a reset token) are
never logged.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from ..config import get_settings

logger = logging.getLogger(__name__)


def is_configured() -> bool:
    settings = get_settings()
    return bool(settings.smtp_host and settings.smtp_from)


def send_email(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns True when handed to the SMTP server."""
    settings = get_settings()
    if not is_configured():
        # Deliberately no body/token in the log.
        logger.warning("SMTP is not configured; skipping email to %s.", _mask(to))
        return False

    message = EmailMessage()
    message["From"] = settings.smtp_from or ""
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=10) as server:
            server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password or "")
            server.send_message(message)
    except Exception:  # noqa: BLE001 - email delivery must never break a request
        logger.exception("Sending email to %s failed.", _mask(to))
        return False

    logger.info("Sent email to %s.", _mask(to))
    return True


def _mask(email: str) -> str:
    """`jane@example.com` -> `j***@example.com` so logs carry no full address."""
    name, _, domain = email.partition("@")
    if not domain:
        return "***"
    return f"{name[:1]}***@{domain}"
