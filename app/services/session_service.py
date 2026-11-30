
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.exceptions import UnauthorizedError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.models.user import User
from app.models.user_session import UserSession


NORMAL_SESSION_DAYS = 7
REMEMBER_ME_SESSION_DAYS = 90


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime) -> datetime:
    """Ensure a database datetime is timezone-aware."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def create_session(
    db: Session,
    user_id: int,
    remember_me: bool = False,
) -> tuple[str, str, datetime]:
    """
    Create a new login session.

    Returns:
        access_token, raw_refresh_token, session_expiry
    """

    session_days = (
        REMEMBER_ME_SESSION_DAYS
        if remember_me
        else NORMAL_SESSION_DAYS
    )

    now = _utc_now()
    expires_at = now + timedelta(days=session_days)

    raw_refresh_token = generate_refresh_token()

    user_session = UserSession(
        user_id=user_id,
        refresh_token_hash=hash_refresh_token(raw_refresh_token),
        remember_me=remember_me,
        expires_at=expires_at,
        last_used_at=now,
    )

    db.add(user_session)
    db.commit()
    db.refresh(user_session)

    access_token = create_access_token(
        user_id=user_id,
        session_id=user_session.id,
    )

    return access_token, raw_refresh_token, expires_at


def refresh_session(
    db: Session,
    refresh_token: str,
) -> tuple[str, str, datetime]:
    """
    Rotate a refresh token and issue a new access token.

    The existing session expiry is preserved. Refreshing a token
    does not extend the original 7-day or 90-day session lifetime.
    """

    if not refresh_token:
        raise UnauthorizedError("Invalid or expired refresh token")

    token_hash = hash_refresh_token(refresh_token)

    user_session = db.scalar(
        select(UserSession)
        .where(UserSession.refresh_token_hash == token_hash)
        .with_for_update()
    )

    if user_session is None:
        raise UnauthorizedError("Invalid or expired refresh token")

    now = _utc_now()

    if user_session.revoked_at is not None:
        raise UnauthorizedError("This session has been revoked")

    if _ensure_utc(user_session.expires_at) <= now:
        user_session.revoked_at = now
        db.commit()
        raise UnauthorizedError("Your session has expired. Please log in again.")

    user = db.get(User, user_session.user_id)

    if user is None or not user.is_active:
        user_session.revoked_at = now
        db.commit()
        raise UnauthorizedError("This account is no longer active")

    # Generate a completely new refresh token.
    new_refresh_token = generate_refresh_token()

    # Replace the previous hash, invalidating the old token.
    user_session.refresh_token_hash = hash_refresh_token(
        new_refresh_token
    )
    user_session.last_used_at = now

    db.commit()

    access_token = create_access_token(
        user_id=user.id,
        session_id=user_session.id,
    )

    return (
        access_token,
        new_refresh_token,
        _ensure_utc(user_session.expires_at),
    )


def revoke_session(
    db: Session,
    refresh_token: str,
) -> None:
    """Revoke the session associated with a refresh token."""

    if not refresh_token:
        return

    token_hash = hash_refresh_token(refresh_token)

    user_session = db.scalar(
        select(UserSession)
        .where(UserSession.refresh_token_hash == token_hash)
        .with_for_update()
    )

    if user_session is None or user_session.revoked_at is not None:
        return

    user_session.revoked_at = _utc_now()

    db.commit()


def revoke_all_user_sessions(
    db: Session,
    user_id: int,
) -> int:
    """Revoke every active session belonging to a user."""

    result = db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=_utc_now())
    )

    db.commit()

    return result.rowcount or 0
