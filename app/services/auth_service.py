
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)
from app.core.security import hash_password, verify_password
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import (
    EmailVerificationResponse,
    LoginRequest,
    RegisterRequest,
    RegistrationResponse,
)
from app.services import email_templates, notification_service
from app.services.email_service import EmailDeliveryError
from app.services.email_verification_service import (
    create_verification_code,
    verify_email_code,
    verify_email_token,
    VerificationCodeNotFoundError,
)
from app.services.session_service import create_session


# A throwaway hash helps reduce timing differences when an email is unknown.
_DUMMY_HASH = hash_password("not-a-real-password")


def register_user(
    db: Session,
    data: RegisterRequest,
) -> RegistrationResponse:
    """Create an attendee account and send an email verification code."""

    existing = db.scalar(
        select(User).where(User.email == data.email)
    )

    if existing is not None:
        raise ConflictError("Email already registered")

    user = User(
        name=data.name,
        email=data.email,
        hashed_password=hash_password(data.password),
        role=UserRole.ATTENDEE,
        is_email_verified=False,
    )

    db.add(user)

    try:
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise ConflictError("Email already registered") from None

    try:
        create_verification_code(db, user)
        email_sent = True
    except EmailDeliveryError:
        # The account has already been committed. Keep it usable and let the
        # verification screen offer a resend instead of returning a misleading
        # server error that encourages the person to register again.
        email_sent = False

    notification_service.notify(
        db,
        user_id=user.id,
        notification_type="account.registered",
        title="Welcome to GateTix",
        body=(
            "Your account was created. Verify your email address to log in, "
            "browse events and reserve tickets."
        ),
        resource_type="user",
        resource_id=user.id,
    )
    db.commit()

    return RegistrationResponse(
        message=(
            "Account created. Check your email for your verification code."
            if email_sent
            else (
                "Your account was created, but we could not send the verification "
                "email. You can request another code from the verification page."
            )
        ),
        email=user.email,
        email_sent=email_sent,
    )


def verify_user_email(
    db: Session,
    email: str | None = None,
    code: str | None = None,
    token: str | None = None,
) -> EmailVerificationResponse:
    """Verify a user's email from the six-digit code or the emailed link."""

    if token:
        user = verify_email_token(db, token)
    else:
        user = db.scalar(
            select(User).where(User.email == (email or "").lower())
        )

        if user is None:
            raise VerificationCodeNotFoundError(
                "Invalid email address or verification code."
            )

        verify_email_code(db, user, code or "")

    notification_service.notify(
        db,
        user_id=user.id,
        notification_type="account.verified",
        title="Your email address is verified",
        body=(
            "You can now log in, browse events and reserve tickets. "
            "You can also apply to become an organiser."
        ),
        resource_type="user",
        resource_id=user.id,
        email=email_templates.welcome(user.name),
    )
    db.commit()

    return EmailVerificationResponse(
        message="Your email address has been verified successfully."
    )


def resend_verification_code(
    db: Session,
    email: str,
) -> EmailVerificationResponse:
    """Send another OTP without revealing whether an account exists."""

    user = db.scalar(
        select(User).where(User.email == email.lower())
    )

    if user is None or user.is_email_verified:
        return EmailVerificationResponse(
            message=(
                "If an unverified account exists for this email, "
                "a verification code will be sent."
            )
        )

    create_verification_code(db, user)

    return EmailVerificationResponse(
        message="A new verification code has been sent to your email."
    )


def login_user(
    db: Session,
    data: LoginRequest,
) -> tuple[str, str, object]:
    """
    Authenticate a user and create a new login session.

    Returns:
        access token, raw refresh token, session expiry.
    """

    user = db.scalar(
        select(User).where(User.email == data.email)
    )

    if user is None:
        verify_password(data.password, _DUMMY_HASH)
        raise UnauthorizedError("Incorrect email or password")

    if not verify_password(data.password, user.hashed_password):
        raise UnauthorizedError("Incorrect email or password")

    if not user.is_active:
        raise ForbiddenError("This account has been deactivated")

    if not user.is_email_verified:
        # The wording is what the login page looks for to offer a resend
        # action, so keep it explicit and stable.
        raise ForbiddenError(
            "Please verify your email address before logging in. "
            "You can send yourself a new verification email from this page."
        )

    access_token, refresh_token, expires_at = create_session(
        db=db,
        user_id=user.id,
        remember_me=data.remember_me,
    )

    return access_token, refresh_token, expires_at
