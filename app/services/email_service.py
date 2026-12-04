"""Transactional email delivery.

Hosted deployments should use Brevo's HTTPS API. SMTP is retained only as a
local-development fallback because many application hosts restrict outbound
SMTP connections.
"""

import logging
import smtplib
from email.message import EmailMessage

import httpx

from app.core.config import get_settings
from app.services.email_html import render_email

logger = logging.getLogger(__name__)


class EmailDeliveryError(Exception):
    """Raised when GateTix cannot deliver an email."""


def _send_with_brevo(
    recipient: str,
    subject: str,
    body: str,
    **branding,
) -> None:
    settings = get_settings()

    if not settings.brevo_api_key or not settings.brevo_sender_email:
        raise EmailDeliveryError(
            "Brevo is not fully configured. Set BREVO_API_KEY and "
            "BREVO_SENDER_EMAIL."
        )

    payload = {
        "sender": {
            "name": settings.brevo_sender_name,
            "email": settings.brevo_sender_email,
        },
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": body,
        "htmlContent": render_email(subject=subject, body=body, **branding),
    }

    if settings.brevo_reply_to_email:
        payload["replyTo"] = {"email": settings.brevo_reply_to_email}

    try:
        with httpx.Client(timeout=20.0) as client:
            response = client.post(
                settings.brevo_api_url,
                headers={
                    "accept": "application/json",
                    "api-key": settings.brevo_api_key,
                    "content-type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        # Do not log response bodies or request headers; they may contain
        # provider details or sensitive information.
        logger.error(
            "Brevo rejected an email request with HTTP status %s",
            exc.response.status_code,
        )
        raise EmailDeliveryError(
            "The email provider rejected the message."
        ) from None
    except httpx.HTTPError:
        logger.exception("Brevo email request failed")
        raise EmailDeliveryError(
            "Unable to send email. Please try again later."
        ) from None


def _send_with_smtp(
    recipient: str,
    subject: str,
    body: str,
    **branding,
) -> None:
    settings = get_settings()

    if not all(
        [settings.mail_username, settings.mail_password, settings.mail_from]
    ):
        raise EmailDeliveryError("Email service is not configured.")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = f"{settings.mail_from_name} <{settings.mail_from}>"
    message["To"] = recipient
    message.set_content(body)
    message.add_alternative(
        render_email(subject=subject, body=body, **branding),
        subtype="html",
    )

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
            server.login(settings.mail_username, settings.mail_password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.exception("SMTP email delivery failed")
        raise EmailDeliveryError(
            "Unable to send email. Please try again later."
        ) from None


def send_email(
    recipient: str,
    subject: str,
    body: str,
    *,
    cta_label: str | None = None,
    cta_url: str | None = None,
    code: str | None = None,
    eyebrow: str = "GateTix",
    headline: str = "Your event world, in one place.",
) -> None:
    """Send a transactional email as HTML and plain text.

    Brevo is used whenever configured. SMTP is allowed only in development
    and test environments; production fails clearly rather than attempting
    a commonly blocked SMTP connection.

    The keyword arguments only affect the HTML version: ``cta_label`` and
    ``cta_url`` add the primary action button, ``code`` renders a one-time
    passcode block, and ``eyebrow``/``headline`` customise the header.
    """
    settings = get_settings()

    branding = {
        "cta_label": cta_label,
        "cta_url": cta_url,
        "code": code,
        "eyebrow": eyebrow,
        "headline": headline,
    }

    if settings.brevo_api_key and settings.brevo_sender_email:
        _send_with_brevo(recipient, subject, body, **branding)
        return

    if settings.environment.strip().lower() == "production":
        raise EmailDeliveryError(
            "Brevo is required in production. Configure BREVO_API_KEY and "
            "BREVO_SENDER_EMAIL."
        )

    _send_with_smtp(recipient, subject, body, **branding)
