"""Paystack API client (TEST MODE ONLY).

Only the endpoints GateTix needs are wrapped: initialising a checkout,
verifying a transaction, refunding a transaction and validating webhook
signatures. Every monetary value is an integer in the currency's minor unit,
which is exactly what the Paystack API expects.

Secrets are read from settings and are never logged or returned.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.utils.currency import CurrencyError, get_currency


logger = logging.getLogger(__name__)

# Paystack settles in these currencies and expects their minor-unit amounts.
SUPPORTED_CURRENCIES = {"NGN", "GHS", "ZAR", "KES", "USD"}

# Paystack transaction/refund statuses mapped onto GateTix payment statuses.
_TRANSACTION_STATUSES = {
    "success": "successful",
    "failed": "failed",
    "abandoned": "abandoned",
    "reversed": "failed",
}


class PaymentProviderError(AppError):
    """The payment provider could not complete the request."""

    status_code = 502
    default_message = "The payment provider is unavailable. Please try again."


class PaymentConfigurationError(AppError):
    """The payment provider is not configured for this environment."""

    status_code = 503
    default_message = "Online payments are not configured for this environment."


def is_configured() -> bool:
    """Return True only for a configured Paystack TEST secret key."""
    settings = get_settings()
    return (
        settings.payment_mode == "test"
        and bool(settings.paystack_secret_key)
        and settings.paystack_secret_key.startswith("sk_test_")
    )


def provider_mode() -> str:
    """Return the configured payment mode (``simulated`` or ``test``)."""
    return get_settings().payment_mode


def to_provider_amount(amount_minor: int, currency: str) -> int:
    """Return the amount Paystack expects for a minor-unit amount."""
    code = (currency or "").strip().upper()

    try:
        meta = get_currency(code)
    except CurrencyError:
        raise PaymentConfigurationError(
            f"Payments are not supported for {code or 'this currency'}"
        ) from None

    if code not in SUPPORTED_CURRENCIES:
        raise PaymentConfigurationError(
            f"Payments are not available for {code}"
        )

    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise PaymentConfigurationError("The payment amount is invalid")

    if amount_minor <= 0:
        raise PaymentConfigurationError("The payment amount must be positive")

    if meta.minor_unit_exponent != 2:
        raise PaymentConfigurationError(f"Payments are not available for {code}")

    return amount_minor


def _headers() -> dict[str, str]:
    settings = get_settings()

    if (
        settings.payment_mode != "test"
        or not settings.paystack_secret_key
        or not settings.paystack_secret_key.startswith("sk_test_")
    ):
        raise PaymentConfigurationError(
            "Only a Paystack test secret key is accepted. Live payments are disabled."
        )

    return {
        "Authorization": f"Bearer {settings.paystack_secret_key}",
        "Content-Type": "application/json",
    }


def _request(method: str, path: str, payload: dict[str, Any] | None = None) -> dict:
    """Call Paystack and return its ``data`` object."""
    settings = get_settings()
    parsed_base = urlparse(settings.paystack_base_url)
    if (
        parsed_base.scheme != "https"
        or parsed_base.hostname != "api.paystack.co"
        or parsed_base.username
        or parsed_base.password
    ):
        raise PaymentConfigurationError(
            "PAYSTACK_BASE_URL must be the official HTTPS Paystack API endpoint."
        )
    url = settings.paystack_base_url.rstrip("/") + path

    try:
        with httpx.Client(timeout=settings.paystack_timeout) as client:
            response = client.request(
                method,
                url,
                json=payload,
                headers=_headers(),
            )
    except httpx.HTTPError:
        logger.exception("Paystack request failed: %s %s", method, path)
        raise PaymentProviderError() from None

    if response.status_code >= 500:
        logger.warning(
            "Paystack is unavailable: %s %s returned %s",
            method,
            path,
            response.status_code,
        )
        raise PaymentProviderError()

    try:
        body = response.json()
    except ValueError:
        raise PaymentProviderError() from None

    if response.status_code >= 400 or not body.get("status"):
        # Never log the provider message verbatim if it could echo a secret.
        logger.warning(
            "Paystack rejected %s %s with status %s",
            method,
            path,
            response.status_code,
        )
        raise PaymentProviderError(
            "The payment provider rejected the request."
        )

    data = body.get("data")

    return data if isinstance(data, dict) else {}


def initialize_transaction(
    *,
    email: str,
    amount_minor: int,
    currency: str,
    reference: str,
    callback_url: str,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Create a Paystack checkout and return its authorization URL."""
    amount = to_provider_amount(amount_minor, currency)

    return _request(
        "POST",
        "/transaction/initialize",
        {
            "email": email,
            "amount": amount,
            "currency": currency.upper(),
            "reference": reference,
            "callback_url": callback_url,
            "metadata": metadata or {},
        },
    )


def verify_transaction(reference: str) -> dict:
    """Ask Paystack for the authoritative state of a transaction."""
    if not reference or len(reference) > 120:
        raise PaymentProviderError("The payment reference is invalid")

    return _request("GET", f"/transaction/verify/{reference}")


def refund_transaction(
    transaction_reference: str,
    *,
    amount_minor: int | None = None,
    currency: str | None = None,
) -> dict:
    """Ask Paystack to refund a successful transaction."""
    if not transaction_reference or len(transaction_reference) > 120:
        raise PaymentProviderError("The payment reference is invalid")

    payload: dict[str, Any] = {"transaction": transaction_reference}

    if amount_minor is not None and currency:
        payload["amount"] = to_provider_amount(amount_minor, currency)
        payload["currency"] = currency.upper()

    return _request("POST", "/refund", payload)


def transaction_status(data: dict) -> str:
    """Map a Paystack transaction status onto a GateTix payment status."""
    status = str(data.get("status") or "").lower()

    return _TRANSACTION_STATUSES.get(status, "pending")


def refund_status(data: dict) -> str:
    """Map a Paystack refund status onto a GateTix refund status."""
    status = str(data.get("status") or "").lower()

    if status in {"processed", "success"}:
        return "successful"

    if status in {"pending", "processing", "queued", "ongoing"}:
        return "processing"

    if status in {"failed", "reversed"}:
        return "failed"

    return "processing"


def verify_webhook_signature(raw_body: bytes, signature: str | None) -> bool:
    """Validate Paystack's ``x-paystack-signature`` against the raw body.

    Paystack signs the exact request body with HMAC-SHA512 using the webhook
    signing secret from the dashboard. That secret is *not* the API secret key,
    so they are read from separate settings and never substituted for each
    other. If the signing secret is missing this raises, which makes the
    endpoint fail closed instead of trusting an unverified notification.
    """
    secret = get_settings().paystack_webhook_secret

    if not secret:
        raise PaymentConfigurationError(
            "PAYSTACK_WEBHOOK_SECRET is not configured, so webhooks are "
            "rejected. Add it from the Paystack dashboard."
        )

    if not signature or not isinstance(signature, str):
        return False

    expected = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha512,
    ).hexdigest()

    return hmac.compare_digest(expected, signature.strip().lower())


def parse_webhook_body(raw_body: bytes) -> dict:
    """Decode and shape-check a webhook body."""
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PaymentProviderError("The webhook payload is invalid") from None

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise PaymentProviderError("The webhook payload is invalid")

    return payload
