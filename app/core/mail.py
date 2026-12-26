"""Send email with a plain text and an HTML version."""

import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import MailSettings

TIMEOUT_SECONDS = 30


def build_message(settings: MailSettings, subject: str, text: str, html: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = settings.user
    message["To"] = settings.to
    message["Subject"] = subject
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    return message


def send_message(settings: MailSettings, message: EmailMessage) -> None:
    # Without this context, smtplib would not check the server's certificate.
    context = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL(
            settings.host, timeout=TIMEOUT_SECONDS, context=context
        ) as server:
            _log_in(server, settings)
            server.send_message(message)
    except OSError as error:  # includes every SMTP error
        raise ValueError(f"The email was not sent: {error}") from error


def _log_in(server: smtplib.SMTP_SSL, settings: MailSettings) -> None:
    try:
        server.login(settings.user, settings.password)
    # smtplib tries again after a refusal, but Gmail has hung up by then.
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPServerDisconnected):
        raise ValueError(
            "The mail server refused the login. Check MAIL_USER and MAIL_PASSWORD. "
            "Gmail needs an app password, created in the same account as MAIL_USER"
        ) from None
