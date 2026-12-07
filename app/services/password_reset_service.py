
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.password_reset import PasswordResetToken
from app.models.user import User
from app.models.user_session import UserSession
from app.services.email_service import EmailDeliveryError, send_email


logger = logging.getLogger(__name__)

PASSWORD_RESET_EXPIRY_MINUTES = 30


class InvalidPasswordResetTokenError(Exception):
    """Raised when a password reset token is invalid or expired."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _hash_reset_token(token: str) -> str:
    """Hash a reset token before storing it."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _send_reset_confirmation(user: User) -> bool:
    """Confirm the change without ever referencing the old password.

    A delivery failure must not turn a completed reset into an error, so it is
    logged and swallowed.
    """
    frontend = get_settings().frontend_base_url.rstrip("/")
    login_url = f"{frontend}/login"

    try:
        send_email(
            recipient=user.email,
            subject="Your GateTix password was changed",
            body=(
                f"Hello {user.name},\n\n"
                "Your GateTix password has just been changed. Every other "
                "signed-in device was logged out for your safety.\n\n"
                f"Sign in with your new password: {login_url}\n\n"
                "If you did not make this change, reset your password again "
                "immediately and contact GateTix support.\n\n"
                "GateTix Team"
            ),
            cta_label="Sign in to GateTix",
            cta_url=login_url,
            eyebrow="Account security",
            headline="Your account is secured.",
        )
        return True
    except EmailDeliveryError:
        logger.exception(
            "Password reset confirmation email failed for user ID %s",
            user.id,
        )
        return False


def request_password_reset(db: Session, email: str) -> None:
    """
    Create and email a password reset token.

    Every request creates a separate token. Earlier unexpired links remain
    usable until they expire or one reset succeeds. This avoids invalidating a
    message that is delayed or opened after another reset email was requested.
    Each token has a 30-minute lifetime and can be used only once.

    Abuse prevention lives on the endpoint (per-client rate limiting), because
    a per-account cooldown here would either leak which emails are registered
    or silently drop a legitimate request.

    Unknown, inactive and unverified accounts receive no reset email.
    Email delivery failures are logged without revealing account existence
    through the API response.
    """

    normalized_email = email.strip().lower()

    user = db.scalar(
        select(User)
        .where(User.email == normalized_email)
        .with_for_update()
    )

    if user is None or not user.is_active or not user.is_email_verified:
        return

    now = _utc_now()

    # Remove only expired links. Keep other unexpired links valid so email
    # delivery order or a repeated request cannot invalidate the link a user
    # is currently opening.
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.expires_at <= now,
    ).delete(synchronize_session=False)

    raw_token = secrets.token_urlsafe(48)

    reset_record = PasswordResetToken(
        user_id=user.id,
        token_hash=_hash_reset_token(raw_token),
        expires_at=now + timedelta(minutes=PASSWORD_RESET_EXPIRY_MINUTES),
    )

    db.add(reset_record)
    db.commit()

    settings = get_settings()
    frontend_url = settings.frontend_base_url.rstrip("/")

    # The fragment is read by the frontend and is not sent in HTTP requests.
    reset_url = f"{frontend_url}/reset-password#token={raw_token}"

    body = (
        f"Hello {user.name},\n\n"
        "We received a request to reset your GateTix password.\n\n"
        "Use the button below to choose a new password, or open this link:\n"
        f"{reset_url}\n\n"
        f"This link expires in {PASSWORD_RESET_EXPIRY_MINUTES} minutes "
        "and can only be used once.\n\n"
        "If you did not request this change, you can ignore this email. "
        "Your password will remain unchanged.\n\n"
        "GateTix Team"
    )

    try:
        send_email(
            recipient=user.email,
            subject="Reset your GateTix password",
            body=body,
            cta_label="Choose a new password",
            cta_url=reset_url,
            eyebrow="Password reset",
            headline="Back to your next great night out.",
        )
    except EmailDeliveryError:
        # Remove the unusable token without revealing delivery details
        # through the public password-reset endpoint.
        db.delete(reset_record)
        db.commit()

        logger.exception(
            "Password reset email delivery failed for user ID %s",
            user.id,
        )


def reset_password(
    db: Session,
    token: str,
    new_password: str,
) -> bool:
    """
    Validate a reset token, change the password, consume the token,
    and revoke all active sessions in one database transaction.
    """

    if not token or len(token) > 512:
        raise InvalidPasswordResetTokenError(
            "Invalid or expired password reset link."
        )

    token_hash = _hash_reset_token(token)

    reset_record = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
    )

    if reset_record is None:
        raise InvalidPasswordResetTokenError(
            "Invalid or expired password reset link."
        )

    now = _utc_now()

    if reset_record.used_at is not None:
        raise InvalidPasswordResetTokenError(
            "Invalid or expired password reset link."
        )

    if _ensure_utc(reset_record.expires_at) <= now:
        db.delete(reset_record)
        db.commit()

        raise InvalidPasswordResetTokenError(
            "Invalid or expired password reset link."
        )

    user = db.scalar(
        select(User)
        .where(User.id == reset_record.user_id)
        .with_for_update()
    )

    if user is None or not user.is_active:
        db.delete(reset_record)
        db.commit()

        raise InvalidPasswordResetTokenError(
            "Invalid or expired password reset link."
        )

    try:
        # Change the password.
        user.hashed_password = hash_password(new_password)

        # Mark this reset token as consumed.
        reset_record.used_at = now

        # Revoke every active session for this user.
        db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

        # Invalidate every other outstanding reset token.
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.id != reset_record.id,
        ).delete(synchronize_session=False)

        # All security changes succeed or fail together.
        db.commit()

    except Exception:
        db.rollback()
        raise

    return _send_reset_confirmation(user)
