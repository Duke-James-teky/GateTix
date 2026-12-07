
from datetime import datetime, timezone
import re

from fastapi import APIRouter, Cookie, Request, Response, status

from app.core.config import get_settings
from app.core.dependencies import CurrentUser, DbSession
from app.core.exceptions import BadRequestError, ForbiddenError, UnauthorizedError
from app.core.rate_limit import (
    auth_email_limit,
    auth_login_limit,
    auth_register_limit,
)
from app.schemas.auth import (
    EmailVerificationRequest,
    EmailVerificationResponse,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    PasswordResetResponse,
    RegisterRequest,
    RegistrationResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.schemas.common import ErrorResponse
from app.schemas.user import UserRead
from app.services import auth_service
from app.services.password_reset_service import (
    InvalidPasswordResetTokenError,
    request_password_reset,
    reset_password,
)
from app.services.session_service import (
    refresh_session,
    revoke_all_user_sessions,
    revoke_session,
)


settings = get_settings()

router = APIRouter(prefix="/auth", tags=["Auth"])

REFRESH_COOKIE_NAME = "gatetix_refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def validate_cookie_request_origin(request: Request) -> None:
    """Reject cross-site browser requests that could use the refresh cookie."""
    origin = request.headers.get("origin")
    fetch_site = request.headers.get("sec-fetch-site", "").lower()

    if origin is None:
        if fetch_site == "cross-site":
            raise ForbiddenError("Cross-site refresh requests are not allowed.")
        return

    normalized_origin = origin.rstrip("/")
    allowed_origins = {item.rstrip("/") for item in settings.cors_origins}
    preview_pattern = settings.cors_origin_regex
    is_allowed_preview = bool(
        preview_pattern and re.fullmatch(preview_pattern, normalized_origin)
    )

    if normalized_origin not in allowed_origins and not is_allowed_preview:
        raise ForbiddenError("This browser origin is not allowed to use the refresh session.")


def set_refresh_cookie(
    response: Response,
    refresh_token: str,
    expires_at: datetime,
) -> None:
    """Set the refresh token in a secure, HTTP-only cookie."""

    max_age = max(
        0,
        int(
            (
                expires_at - datetime.now(timezone.utc)
            ).total_seconds()
        ),
    )

    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.environment.lower() == "production",
        samesite=("none" if settings.environment.lower() == "production" else "lax"),
        max_age=max_age,
        path=REFRESH_COOKIE_PATH,
    )


def clear_refresh_cookie(response: Response) -> None:
    """Remove the refresh token cookie from the browser."""

    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.environment.lower() == "production",
        samesite=("none" if settings.environment.lower() == "production" else "lax"),
    )


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new attendee account",
    dependencies=[auth_register_limit],
    description="Creates an attendee account and sends an email verification code.",
    responses={
        409: {
            "model": ErrorResponse,
            "description": "Email already registered",
        },
    },
)
def register(data: RegisterRequest, db: DbSession):
    return auth_service.register_user(db, data)


@router.post(
    "/verify-email",
    response_model=EmailVerificationResponse,
    summary="Verify an email address",
    description=(
        "Accepts either the six-digit code with the email address, or the "
        "signed `token` carried by the verification link in the email."
    ),
    dependencies=[auth_email_limit],
)
def verify_email(
    data: EmailVerificationRequest,
    db: DbSession,
):
    return auth_service.verify_user_email(
        db,
        data.email,
        data.code,
        data.token,
    )


@router.post(
    "/resend-verification",
    response_model=EmailVerificationResponse,
    summary="Resend an email verification code",
    dependencies=[auth_email_limit],
)
def resend_verification(
    data: ResendVerificationRequest,
    db: DbSession,
):
    return auth_service.resend_verification_code(
        db,
        data.email,
    )


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    summary="Request a password reset email",
    dependencies=[auth_email_limit],
    description=(
        "Requests a password reset link. The response does not reveal "
        "whether the supplied email address belongs to an account."
    ),
)
def forgot_password(
    data: ForgotPasswordRequest,
    db: DbSession,
):
    request_password_reset(db, data.email)

    return MessageResponse(
        message=(
            "If an eligible account exists for that email address, "
            "password reset instructions will be sent."
        )
    )


@router.post(
    "/reset-password",
    response_model=PasswordResetResponse,
    summary="Reset an account password",
    dependencies=[auth_email_limit],
    responses={
        400: {
            "model": ErrorResponse,
            "description": "Invalid, expired or already-used reset token",
        },
    },
)
def reset_account_password(
    data: ResetPasswordRequest,
    db: DbSession,
):
    try:
        confirmation_email_sent = reset_password(
            db,
            data.token,
            data.new_password,
        )
    except InvalidPasswordResetTokenError:
        raise BadRequestError(
            "Invalid or expired password reset link."
        )

    return PasswordResetResponse(
        message=(
            "Your password has been reset successfully. "
            "Please log in again with your new password."
        ),
        confirmation_email_sent=confirmation_email_sent,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in and create a session",
    dependencies=[auth_login_limit],
    description=(
        "Returns an access token and sets a refresh token in an HTTP-only cookie. "
        "Normal sessions last 7 days; Remember Me sessions last 90 days."
    ),
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Incorrect email or password",
        },
        403: {
            "model": ErrorResponse,
            "description": "Account deactivated or email not verified",
        },
    },
)
def login(
    data: LoginRequest,
    response: Response,
    db: DbSession,
):
    access_token, refresh_token, expires_at = auth_service.login_user(
        db,
        data,
    )

    set_refresh_cookie(
        response,
        refresh_token,
        expires_at,
    )

    return TokenResponse(access_token=access_token)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh an access token",
    description="Rotates the refresh token and returns a new access token.",
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Missing, invalid, expired or revoked refresh token",
        },
    },
)
def refresh(
    request: Request,
    response: Response,
    db: DbSession,
    refresh_token: str | None = Cookie(
        default=None,
        alias=REFRESH_COOKIE_NAME,
    ),
):
    validate_cookie_request_origin(request)

    if not refresh_token:
        raise UnauthorizedError("Refresh token is missing")

    access_token, new_refresh_token, expires_at = refresh_session(
        db,
        refresh_token,
    )

    set_refresh_cookie(
        response,
        new_refresh_token,
        expires_at,
    )

    return TokenResponse(access_token=access_token)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Log out of the current session",
)
def logout(
    request: Request,
    response: Response,
    db: DbSession,
    refresh_token: str | None = Cookie(
        default=None,
        alias=REFRESH_COOKIE_NAME,
    ),
):
    validate_cookie_request_origin(request)

    if refresh_token:
        revoke_session(db, refresh_token)

    clear_refresh_cookie(response)

    return MessageResponse(
        message="You have been logged out successfully."
    )


@router.post(
    "/logout-all",
    response_model=MessageResponse,
    summary="Log out of all devices",
)
def logout_all(
    response: Response,
    current_user: CurrentUser,
    db: DbSession,
):
    revoke_all_user_sessions(
        db,
        current_user.id,
    )

    clear_refresh_cookie(response)

    return MessageResponse(
        message="All active sessions have been revoked."
    )


@router.get(
    "/me",
    response_model=UserRead,
    summary="Show the logged-in user",
    description="Returns the account associated with the active access token.",
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Missing, invalid, expired or revoked session",
        },
    },
)
def read_me(current_user: CurrentUser):
    return current_user
