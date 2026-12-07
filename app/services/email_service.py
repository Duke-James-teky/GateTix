"""Transactional email delivery through Brevo, with a local SMTP fallback."""

import logging
import smtplib
from email.message import EmailMessage

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.services.email_html import render_email

logger = logging.getLogger(__name__)


class EmailDeliveryError(AppError):
    """A safe, user-facing error raised when an email cannot be accepted."""

    status_code = 503
    default_message = (
        "Email delivery is temporarily unavailable. Please try again later."
    )


def _present(value: str | None) -> bool:
    return isinstance(value, str) and bool(value.strip())


def email_delivery_status() -> dict[str, object]:
    """Describe provider readiness without ever returning secret values."""
    settings = get_settings()
    environment = settings.environment.strip().lower()

    brevo_api_key_present = _present(settings.brevo_api_key)
    brevo_sender_present = _present(settings.brevo_sender_email)
    smtp_username_present = _present(settings.mail_username)
    smtp_password_present = _present(settings.mail_password)
    smtp_from_present = _present(settings.mail_from)

    brevo_configured = brevo_api_key_present and brevo_sender_present
    smtp_configured = (
        smtp_username_present and smtp_password_present and smtp_from_present
    )

    if brevo_configured:
        provider = "brevo"
        configured = True
        missing: list[str] = []
    elif environment == "production":
        provider = "unconfigured"
        configured = False
        missing = []
        if not brevo_api_key_present:
            missing.append("BREVO_API_KEY")
        if not brevo_sender_present:
            missing.append("BREVO_SENDER_EMAIL")
    elif smtp_configured:
        provider = "smtp"
        configured = True
        missing = []
    else:
        provider = "unconfigured"
        configured = False
        missing = []
        if not brevo_api_key_present:
            missing.append("BREVO_API_KEY")
        if not brevo_sender_present:
            missing.append("BREVO_SENDER_EMAIL")
        if not smtp_username_present:
            missing.append("MAIL_USERNAME")
        if not smtp_password_present:
            missing.append("MAIL_PASSWORD")
        if not smtp_from_present:
            missing.append("MAIL_FROM")

    return {
        "environment": environment,
        "provider": provider,
        "configured": configured,
        "missing_configuration": missing,
        "brevo": {
            "api_key_present": brevo_api_key_present,
            "sender_email_present": brevo_sender_present,
        },
        "smtp": {
            "username_present": smtp_username_present,
            "password_present": smtp_password_present,
            "from_address_present": smtp_from_present,
        },
    }


def _send_with_brevo(
    recipient: str,
    subject: str,
    body: str,
    **branding,
) -> str | None:
    settings = get_settings()

    if not _present(settings.brevo_api_key) or not _present(settings.brevo_sender_email):
        raise EmailDeliveryError(
            "Email delivery is not configured. Ask a GateTix administrator "
            "to check the email settings."
        )

    payload = {
        "sender": {
            "name": settings.brevo_sender_name,
            "email": settings.brevo_sender_email.strip(),
        },
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": body,
        "htmlContent": render_email(subject=subject, body=body, **branding),
    }

    if _present(settings.brevo_reply_to_email):
        payload["replyTo"] = {"email": settings.brevo_reply_to_email.strip()}

    try:
        with httpx.Client(timeout=20.0) as client:
            response = client.post(
                settings.brevo_api_url,
                headers={
                    "accept": "application/json",
                    "api-key": settings.brevo_api_key.strip(),
                    "content-type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        request_id = (
            exc.response.headers.get("x-request-id")
            or exc.response.headers.get("x-correlation-id")
        )
        logger.error(
            "Brevo rejected a transactional email (status=%s, request_id=%s)",
            exc.response.status_code,
            request_id or "unavailable",
        )
        raise EmailDeliveryError(
            "The email provider rejected the message. Ask a GateTix "
            "administrator to check the email delivery status."
        ) from None
    except httpx.HTTPError:
        logger.exception("Brevo email request failed")
        raise EmailDeliveryError(
            "The email provider could not be reached. Please try again later."
        ) from None

    message_id = None
    try:
        response_data = response.json()
        if isinstance(response_data, dict):
            message_id = response_data.get("messageId")
    except ValueError:
        # A successful provider response is still successful when its optional
        # response body is empty or is not JSON.
        pass

    logger.info(
        "Brevo accepted a transactional email (message_id=%s)",
        message_id or "not-returned",
    )
    return str(message_id) if message_id else None


def _send_with_smtp(
    recipient: str,
    subject: str,
    body: str,
    **branding,
) -> None:
    settings = get_settings()

    if not all(
        _present(value)
        for value in (
            settings.mail_username,
            settings.mail_password,
            settings.mail_from,
        )
    ):
        raise EmailDeliveryError(
            "Email service is not configured. Ask a GateTix administrator "
            "to check the email settings."
        )

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = f"{settings.mail_from_name} <{settings.mail_from.strip()}>"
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
            "The email provider could not send the message. Please try again later."
        ) from None

    logger.info("SMTP accepted a transactional email")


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
) -> str | None:
    """Send an HTML and plain-text transactional email.

    Brevo is preferred whenever its API key and sender address are present.
    SMTP is allowed only outside production. The return value is the Brevo
    message ID when the provider supplies one; SMTP returns None.
    """
    settings = get_settings()
    branding = {
        "cta_label": cta_label,
        "cta_url": cta_url,
        "code": code,
        "eyebrow": eyebrow,
        "headline": headline,
    }

    if _present(settings.brevo_api_key) and _present(settings.brevo_sender_email):
        return _send_with_brevo(recipient, subject, body, **branding)

    if settings.environment.strip().lower() == "production":
        raise EmailDeliveryError(
            "Email delivery is not configured. Ask a GateTix administrator "
            "to check the email settings."
        )

    return_value = _send_with_smtp(recipient, subject, body, **branding)
    return return_value
