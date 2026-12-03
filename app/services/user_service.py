"""Account self-service: profile updates, avatar and deactivation."""

from sqlalchemy.orm import Session

from app.core.exceptions import AppError, BadRequestError, UnauthorizedError
from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserUpdate
from app.services import email_templates, media_service, notification_service
from app.services.session_service import revoke_all_user_sessions


def update_profile(db: Session, user: User, data: UserUpdate) -> User:
    """Update the caller's own profile, and their password when asked."""
    updates = data.model_dump(
        exclude_unset=True,
        exclude={"current_password", "new_password"},
    )
    updates = {
        field: value
        for field, value in updates.items()
        if value is not None
    }

    password_changed = False

    if data.new_password is not None:
        if not data.current_password:
            raise BadRequestError(
                "Your current password is required to choose a new one"
            )

        if not verify_password(data.current_password, user.hashed_password):
            raise BadRequestError("Your current password is incorrect")

        user.hashed_password = hash_password(data.new_password)
        password_changed = True

    if not updates and not password_changed:
        raise BadRequestError("No changes provided")

    for field, value in updates.items():
        setattr(user, field, value)

    if password_changed:
        # A password change signs every device out, including this one.
        revoke_all_user_sessions(db, user.id)

    db.commit()
    db.refresh(user)

    return user


def set_avatar(
    db: Session,
    user: User,
    data: bytes,
    content_type: str | None,
) -> User:
    """Store a profile image and delete the previous one."""
    result = media_service.upload_image(
        data,
        content_type=content_type,
        kind="organisers",
        public_id=f"user-{user.id}",
    )

    previous = user.avatar_public_id
    user.avatar_url = result["url"][:512]
    user.avatar_public_id = result["public_id"][:255]

    db.commit()
    db.refresh(user)

    if previous and previous != user.avatar_public_id:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    return user


def deactivate_account(
    db: Session,
    user: User,
    password: str,
) -> None:
    """Deactivate the caller's account without touching their financial records."""
    if not verify_password(password, user.hashed_password):
        raise UnauthorizedError("Your password is incorrect")

    user.is_active = False

    revoke_all_user_sessions(db, user.id)

    notification_service.notify(
        db,
        user_id=user.id,
        notification_type="account.deactivated",
        title="Your GateTix account was deactivated",
        body=(
            "Your account is now deactivated. Your order and payment history "
            "has been kept."
        ),
        resource_type="user",
        resource_id=user.id,
        email=email_templates.admin_notice(
            user.name,
            "Your GateTix account has been deactivated. Your order and "
            "payment history has been kept. Contact support if you think "
            "this is a mistake.",
        ),
    )

    db.commit()
