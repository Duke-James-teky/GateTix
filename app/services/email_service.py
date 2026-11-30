
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

settings = get_settings()


class EmailDeliveryError(Exception):
    """Raised when GateTix cannot deliver an email."""


def send_email(
    recipient: str,
    subject: str,
    body: str,
) -> None:
    """Send a plain-text email using the configured SMTP server."""

    if not all(
        [
            settings.mail_username,
            settings.mail_password,
            settings.mail_from,
        ]
    ):
        raise EmailDeliveryError(
            "Email service is not fully configured."
        )

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = (
        f"{settings.mail_from_name} <{settings.mail_from}>"
    )
    message["To"] = recipient
    message.set_content(body)

    try:
        with smtplib.SMTP(
            settings.mail_server,
            settings.mail_port,
            timeout=settings.mail_timeout,
        ) as server:
            server.ehlo()

            if settings.mail_starttls:
                server.starttls()
                server.ehlo()

            server.login(
                settings.mail_username,
                settings.mail_password,
            )

            server.send_message(message)

    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError(
            "Unable to send email. Please try again later."
        ) from exc
