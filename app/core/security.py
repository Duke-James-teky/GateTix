
from datetime import datetime, timedelta, timezone
import hashlib
import secrets

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

settings = get_settings()

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Turn a plain password into a one-way hash that is safe to store."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Return True only if the plain password matches the stored hash."""
    try:
        return _password_hasher.verify(hashed_password, plain_password)
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(user_id: int, session_id: int | None = None) -> str:
    """Create a short-lived signed JWT for a user and optionally their session."""
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes
    )

    payload = {
        "sub": str(user_id),
        "exp": expires_at,
    }

    if session_id is not None:
        payload["sid"] = str(session_id)

    return jwt.encode(
        payload,
        settings.secret_key,
        algorithm=settings.algorithm,
    )


def decode_access_token_claims(token: str) -> tuple[int, int | None] | None:
    """Decode a JWT and return its user ID and optional session ID."""
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            options={"require": ["exp", "sub"]},
        )

        user_id = int(payload["sub"])
        session_id = (
            int(payload["sid"]) if payload.get("sid") is not None else None
        )

        if user_id <= 0 or (session_id is not None and session_id <= 0):
            return None

        return user_id, session_id

    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None


def decode_access_token(token: str) -> int | None:
    """Return the user ID inside a valid token, or None if invalid or expired."""
    claims = decode_access_token_claims(token)

    if claims is None:
        return None

    return claims[0]


def generate_refresh_token() -> str:
    """Generate a cryptographically secure random refresh token."""
    return secrets.token_urlsafe(64)


def hash_refresh_token(refresh_token: str) -> str:
    """Hash a refresh token before it is stored in the database."""
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
