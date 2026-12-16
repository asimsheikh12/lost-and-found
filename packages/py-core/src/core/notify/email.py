"""Email over SMTP (CAPSTONE_ARCHITECTURE.md section 11). In development, with
RECOVERY_LOG_EMAILS set and no SMTP server, messages go to the log instead."""

import logging
from email.message import EmailMessage
from urllib.parse import unquote, urlsplit

import aiosmtplib

from core.config import get_settings

log = logging.getLogger(__name__)


async def send_email(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    smtp_url = settings.recovery_smtp_url.get_secret_value()
    if not smtp_url:
        # Opt-in, so a deploy that forgets the SMTP URL fails instead of logging sign-in codes.
        if not settings.recovery_log_emails:
            raise RuntimeError("No SMTP server set (RECOVERY_SMTP_URL)")
        log.warning("No SMTP server set. Email to %s: %s\n%s", to, subject, body)
        return
    url = urlsplit(smtp_url)
    message = EmailMessage()
    message["From"] = settings.recovery_mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    await aiosmtplib.send(
        message,
        hostname=url.hostname,
        port=url.port,
        username=unquote(url.username) if url.username else None,
        password=unquote(url.password) if url.password else None,
        use_tls=url.scheme == "smtps",  # smtp:// upgrades with STARTTLS when the server offers it
        timeout=10,
    )
