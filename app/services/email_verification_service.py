"""Email verification: six-digit OTP plus a signed one-click link.

Two ways to verify are supported from the same code:

* The user types the six-digit code into GateTix (OTP).
* The user clicks the button in the email, which carries a signed token for
  the same code.

The link token is an HMAC-signed payload containing the user id, the code and
the expiry, so no extra database column is needed and the code still has to
match the hashed row on the server. Tokens expire with the code, and every
new code invalidates the previous one.

Every failure raised here is an :class:`AppError`, so FastAPI answers with a
meaningful status code instead of a 500.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.models.email_verification import EmailVerification
from app.models.user import User
from app.services.email_service import EmailDeliveryError, send_email


settings = get_settings()

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60


class EmailVerificationError(AppError):
    """Base exception for email verification errors."""

    status_code = 400
    default_message = "Email verification failed."


class VerificationCooldownError(EmailVerificationError):
    """Raised when a user requests another code too soon.

    This is a friendly throttle, not a failure: the message says how long the
    wait is, ``Retry-After`` carries the same value for HTTP clients and
    ``retry_after`` is a machine-readable copy in the JSON body, so the frontend
    can run a countdown instead of showing a raw error.
    """

    status_code = 429
    default_message = (
        "A verification email was just sent. Please wait a moment before "
        "requesting another one."
    )

    def __init__(self, message: str | None = None, retry_after: int = 0) -> None:
        wait = max(0, int(retry_after))
        self.retry_after = wait
        super().__init__(
            message,
            headers={"Retry-After": str(wait)},
            extra={"retry_after": wait},
        )


class InvalidVerificationCodeError(EmailVerificationError):
    """Raised when the submitted code is incorrect."""

    status_code = 400


class ExpiredVerificationCodeError(EmailVerificationError):
    """Raised when the verification code has expired."""

    status_code = 400


class VerificationAttemptsExceededError(EmailVerificationError):
    """Raised when the maximum number of attempts is reached."""

    status_code = 400


class AlreadyVerifiedError(EmailVerificationError):
    """Raised when the email has already been verified."""

    status_code = 409


class VerificationCodeNotFoundError(EmailVerificationError):
    """Raised when no active verification code exists."""

    status_code = 400


class InvalidVerificationLinkError(EmailVerificationError):
    """Raised when a verification link is malformed, forged or expired."""

    status_code = 400
    default_message = (
        "This verification link is invalid or has expired. "
        "Request a new verification email."
    )


def _hash_code(code: str) -> str:
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _ensure_utc(value: datetime) -> datetime:
    """Ensure database timestamps can be compared with UTC timestamps."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _sign(value: str) -> str:
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def build_verification_token(user_id: int, code: str, expires_at: datetime) -> str:
    """Return a signed, URL-safe token that verifies this code in one click."""
    payload = {
        "u": user_id,
        "c": code,
        "e": int(_ensure_utc(expires_at).timestamp()),
    }
    raw = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")

    return f"{raw}.{_sign(raw)}"


def parse_verification_token(token: str) -> tuple[int, str]:
    """Validate a verification link token and return ``(user_id, code)``."""
    if not token or len(token) > 512 or "." not in token:
        raise InvalidVerificationLinkError()

    raw, _, signature = token.partition(".")

    if not hmac.compare_digest(_sign(raw), signature):
        raise InvalidVerificationLinkError()

    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        user_id = int(payload["u"])
        code = str(payload["c"])
        expires_at = int(payload["e"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise InvalidVerificationLinkError() from None

    if expires_at <= int(datetime.now(timezone.utc).timestamp()):
        raise ExpiredVerificationCodeError(
            "This verification link has expired. Request a new verification email."
        )

    if not re.fullmatch(r"\d{6}", code):
        raise InvalidVerificationLinkError()

    return user_id, code


def _verification_email(
    *,
    name: str,
    code: str,
    token: str,
) -> dict[str, str]:
    """Build the subject, plain body, CTA and link for one verification email."""
    frontend = settings.frontend_base_url.rstrip("/")
    link = f"{frontend}/verify-email?token={token}"

    body = (
        f"Hello {name},\n\n"
        "Welcome to GateTix. One quick step and your account is ready: "
        "confirm this email address.\n\n"
        f"Your verification code is {code}. It expires in "
        f"{OTP_EXPIRY_MINUTES} minutes.\n\n"
        "Use the button below to verify instantly, or enter the code on the "
        "GateTix verification page. Both do the same thing.\n\n"
        f"{link}\n\n"
        "If you did not create a GateTix account, you can ignore this email.\n\n"
        "GateTix Team"
    )

    return {
        "subject": "Verify your GateTix email address",
        "body": body,
        "cta_label": "Verify my email",
        "cta_url": link,
    }


def create_verification_code(db: Session, user: User) -> None:
    if user.is_email_verified:
        existing = db.scalar(
            select(EmailVerification)
            .where(EmailVerification.user_id == user.id)
        )
        if existing:
            db.delete(existing)
            db.commit()

        raise AlreadyVerifiedError("This email address is already verified.")

    now = datetime.now(timezone.utc)

    verification = db.scalar(
        select(EmailVerification)
        .where(EmailVerification.user_id == user.id)
        .with_for_update()
    )

    if verification:
        # Abuse prevention is a short per-user cooldown measured from the last
        # send, never from the code's expiry: after the cooldown a new code can
        # always be requested, and an expired code never forces the user to
        # register again. A new code replaces the old one, so at most one code
        # is ever active for an account.
        last_sent = _ensure_utc(verification.last_sent_at)
        elapsed = (now - last_sent).total_seconds()

        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed) + 1
            raise VerificationCooldownError(
                "We have just sent you a verification email. You can ask for "
                f"a new code in {wait} second{'s' if wait != 1 else ''}; the "
                "code you already have still works until it expires.",
                retry_after=wait,
            )

    code = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = now + timedelta(minutes=OTP_EXPIRY_MINUTES)

    if verification is None:
        verification = EmailVerification(
            user_id=user.id,
            code_hash=_hash_code(code),
            attempts=0,
            expires_at=expires_at,
            last_sent_at=now,
        )
        db.add(verification)
    else:
        # A new code always replaces the old one, so only the newest email works.
        verification.code_hash = _hash_code(code)
        verification.attempts = 0
        verification.expires_at = expires_at
        verification.last_sent_at = now
        verification.verified_at = None

    db.commit()

    message = _verification_email(
        name=user.name,
        code=code,
        token=build_verification_token(user.id, code, expires_at),
    )

    try:
        send_email(
            recipient=user.email,
            subject=message["subject"],
            body=message["body"],
            cta_label=message["cta_label"],
            cta_url=message["cta_url"],
            code=code,
            eyebrow="Verify your email",
            headline="One tap from your first event.",
        )
    except EmailDeliveryError:
        # Remove the unusable code if the email could not be delivered.
        failed_record = db.scalar(
            select(EmailVerification).where(
                EmailVerification.user_id == user.id
            )
        )
        if failed_record:
            db.delete(failed_record)
            db.commit()

        raise


def _active_verification(db: Session, user_id: int) -> EmailVerification:
    verification = db.scalar(
        select(EmailVerification)
        .where(EmailVerification.user_id == user_id)
        .with_for_update()
    )

    if verification is None:
        raise VerificationCodeNotFoundError(
            "No active verification code was found. Please request a new one."
        )

    return verification


def verify_email_code(db: Session, user: User, code: str) -> None:
    if user.is_email_verified:
        existing = db.scalar(
            select(EmailVerification)
            .where(EmailVerification.user_id == user.id)
        )
        if existing:
            db.delete(existing)
            db.commit()

        raise AlreadyVerifiedError("This email address is already verified.")

    if not re.fullmatch(r"\d{6}", code or ""):
        raise InvalidVerificationCodeError(
            "Please enter a valid six-digit verification code."
        )

    verification = _active_verification(db, user.id)

    if verification.verified_at is not None:
        db.delete(verification)
        db.commit()
        raise AlreadyVerifiedError("This email address is already verified.")

    if verification.attempts >= OTP_MAX_ATTEMPTS:
        db.delete(verification)
        db.commit()
        raise VerificationAttemptsExceededError(
            "Too many incorrect attempts. Please request a new code."
        )

    now = datetime.now(timezone.utc)

    if now >= _ensure_utc(verification.expires_at):
        db.delete(verification)
        db.commit()
        raise ExpiredVerificationCodeError(
            "Your verification code has expired. Please request a new one."
        )

    if not hmac.compare_digest(verification.code_hash, _hash_code(code)):
        verification.attempts += 1

        if verification.attempts >= OTP_MAX_ATTEMPTS:
            db.delete(verification)
            db.commit()
            raise VerificationAttemptsExceededError(
                "Too many incorrect attempts. Please request a new code."
            )

        db.commit()
        raise InvalidVerificationCodeError(
            "That verification code is not correct. Check the email and try again."
        )

    # Verify the account and permanently remove the used OTP record.
    user.is_email_verified = True
    db.delete(verification)
    db.commit()


def verify_email_token(db: Session, token: str) -> User:
    """Verify an email from a signed link token and return the user."""
    user_id, code = parse_verification_token(token)

    user = db.scalar(select(User).where(User.id == user_id))

    if user is None:
        raise InvalidVerificationLinkError()

    try:
        verify_email_code(db, user, code)
    except InvalidVerificationCodeError:
        # The signed token itself is genuine, but this code has been replaced
        # by a newer verification email (or the link belongs to another code).
        raise InvalidVerificationLinkError(
            "This verification link is no longer active because a newer "
            "verification email has been sent. Use the newest email, or "
            "request a fresh code."
        ) from None

    return user
