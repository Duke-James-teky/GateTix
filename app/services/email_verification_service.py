import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.email_verification import EmailVerification
from app.models.user import User
from app.services.email_service import EmailDeliveryError, send_email


settings = get_settings()

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60


class EmailVerificationError(Exception):
    """Base exception for email verification errors."""


class VerificationCooldownError(EmailVerificationError):
    """Raised when a user requests another code too soon."""


class InvalidVerificationCodeError(EmailVerificationError):
    """Raised when the submitted code is incorrect."""


class ExpiredVerificationCodeError(EmailVerificationError):
    """Raised when the verification code has expired."""


class VerificationAttemptsExceededError(EmailVerificationError):
    """Raised when the maximum number of attempts is reached."""


class AlreadyVerifiedError(EmailVerificationError):
    """Raised when the email has already been verified."""


class VerificationCodeNotFoundError(EmailVerificationError):
    """Raised when no active verification code exists."""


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


def create_verification_code(db: Session, user: User) -> None:
    if user.is_email_verified:
        existing = db.scalar(
            select(EmailVerification)
            .where(EmailVerification.user_id == user.id)
            .with_for_update()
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
        expiry = _ensure_utc(verification.expires_at)
        last_sent = _ensure_utc(verification.last_sent_at)

        if (
            now < expiry
            and now - last_sent
            < timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS)
        ):
            raise VerificationCooldownError(
                "Please wait before requesting another verification code."
            )

    code = f"{secrets.randbelow(1_000_000):06d}"

    if verification is None:
        verification = EmailVerification(
            user_id=user.id,
            code_hash=_hash_code(code),
            attempts=0,
            expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
            last_sent_at=now,
        )
        db.add(verification)
    else:
        verification.code_hash = _hash_code(code)
        verification.attempts = 0
        verification.expires_at = now + timedelta(minutes=OTP_EXPIRY_MINUTES)
        verification.last_sent_at = now
        verification.verified_at = None

    db.commit()

    body = (
        f"Hello {user.name},\n\n"
        f"Welcome to GateTix!\n\n"
        f"Your email verification code is: {code}\n\n"
        f"This code expires in {OTP_EXPIRY_MINUTES} minutes. "
        "Do not share it with anyone.\n\n"
        "If you did not create a GateTix account, you can ignore this email.\n\n"
        "Regards,\n"
        "GateTix Team"
    )

    try:
        send_email(
            recipient=user.email,
            subject="Verify your GateTix email address",
            body=body,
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


def verify_email_code(db: Session, user: User, code: str) -> None:
    if user.is_email_verified:
        existing = db.scalar(
            select(EmailVerification)
            .where(EmailVerification.user_id == user.id)
            .with_for_update()
        )
        if existing:
            db.delete(existing)
            db.commit()

        raise AlreadyVerifiedError("This email address is already verified.")

    if not re.fullmatch(r"\d{6}", code):
        raise InvalidVerificationCodeError(
            "Please enter a valid six-digit verification code."
        )

    verification = db.scalar(
        select(EmailVerification)
        .where(EmailVerification.user_id == user.id)
        .with_for_update()
    )

    if verification is None:
        raise VerificationCodeNotFoundError(
            "No active verification code was found. Please request a new one."
        )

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
    expires_at = _ensure_utc(verification.expires_at)

    if now >= expires_at:
        db.delete(verification)
        db.commit()
        raise ExpiredVerificationCodeError(
            "Your verification code has expired. Please request a new one."
        )

    submitted_hash = _hash_code(code)

    if not hmac.compare_digest(verification.code_hash, submitted_hash):
        verification.attempts += 1

        if verification.attempts >= OTP_MAX_ATTEMPTS:
            db.delete(verification)
            db.commit()
            raise VerificationAttemptsExceededError(
                "Too many incorrect attempts. Please request a new code."
            )

        db.commit()
        raise InvalidVerificationCodeError(
            "The verification code is incorrect."
        )

    # Verify the account and permanently remove the used OTP record.
    user.is_email_verified = True
    db.delete(verification)
    db.commit()