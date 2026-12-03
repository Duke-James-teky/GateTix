"""In-app notifications and the emails that mirror them.

``notify`` writes the in-app notification in the caller's transaction and queues
the matching email in the outbox, so the email is only sent after that
transaction commits. A failed email therefore never corrupts a successful
business change.
"""

from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.growth import UserNotification
from app.models.user import User
from app.services import email_outbox
from app.utils.pagination import PageParams, paginate


def notify(
    db: Session,
    *,
    user_id: int,
    notification_type: str,
    title: str,
    body: str,
    resource_type: str | None = None,
    resource_id: int | None = None,
    email: tuple[str, str] | None = None,
) -> UserNotification:
    """Create an in-app notification and queue its email, without committing."""
    notification = UserNotification(
        user_id=user_id,
        notification_type=notification_type,
        title=title,
        body=body,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    db.add(notification)
    db.flush()

    if email is not None:
        subject, email_body = email
        user = db.get(User, user_id)
        if user is not None and user.is_active:
            email_outbox.queue_email(
                db,
                recipient=user.email,
                subject=subject,
                body=email_body,
            )

    return notification


def notify_many(
    db: Session,
    user_ids: list[int],
    *,
    notification_type: str,
    title: str,
    body: str,
    resource_type: str | None = None,
    resource_id: int | None = None,
    email: tuple[str, str] | None = None,
    limit: int = 200,
) -> int:
    """Notify a bounded list of users and return how many were notified."""
    created = 0

    for user_id in list(dict.fromkeys(user_ids))[:limit]:
        notify(
            db,
            user_id=user_id,
            notification_type=notification_type,
            title=title,
            body=body,
            resource_type=resource_type,
            resource_id=resource_id,
            email=email,
        )
        created += 1

    return created


def list_my_notifications(
    db: Session,
    user: User,
    params: PageParams,
    unread_only: bool = False,
) -> dict:
    """List the current user's notifications, newest first."""
    query = select(UserNotification).where(UserNotification.user_id == user.id)

    if unread_only:
        query = query.where(UserNotification.read_at.is_(None))

    query = query.order_by(UserNotification.id.desc())

    return paginate(db, query, params)


def unread_count(db: Session, user: User) -> int:
    """Return how many notifications the user has not read yet."""
    count = db.scalar(
        select(func.count())
        .select_from(UserNotification)
        .where(
            UserNotification.user_id == user.id,
            UserNotification.read_at.is_(None),
        )
    )

    return int(count or 0)


def mark_read(db: Session, user: User, notification_id: int) -> UserNotification:
    """Mark one of the user's own notifications as read."""
    notification = db.scalar(
        select(UserNotification)
        .where(
            UserNotification.id == notification_id,
            UserNotification.user_id == user.id,
        )
        .with_for_update()
    )

    if notification is None:
        raise NotFoundError("Notification not found")

    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(notification)

    return notification


def mark_all_read(db: Session, user: User) -> int:
    """Mark every unread notification of the user as read."""
    result = db.execute(
        update(UserNotification)
        .where(
            UserNotification.user_id == user.id,
            UserNotification.read_at.is_(None),
        )
        .values(read_at=datetime.now(timezone.utc))
    )

    db.commit()

    return result.rowcount or 0
