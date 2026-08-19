"""Gmail SMTP email sending for PVnews."""

from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)


class EmailConfigurationError(RuntimeError):
    """Raised when required email settings are missing."""


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise EmailConfigurationError(f"{name} is not configured")
    return value


def send_email(html_content: str, subject: str, recipient: str | None = None) -> None:
    """Send exactly one HTML digest email through Gmail SMTP."""
    sender = _required_env("GMAIL_ADDRESS")
    password = _required_env("GMAIL_APP_PASSWORD")
    to_address = recipient or _required_env("RECIPIENT_EMAIL")

    message = MIMEMultipart("alternative")
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to_address
    message.attach(MIMEText(html_content, "html", "utf-8"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(sender, password)
            smtp.sendmail(sender, [to_address], message.as_string())
        logger.info("Sent PVnews email to %s", to_address)
    except Exception as exc:
        logger.error("Email sending failed: %s", exc)
        raise

