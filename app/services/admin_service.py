"""Administration: moderation, lists, refund decisions and the audit trail."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models.enums import ApplicationStatus, EventStatus, OrderStatus, UserRole
from app.models.event import Event
from app.models.growth import AdminAuditLog
from app.models.order import Order
from app.models.payments import RefundRequest
from app.models.user import User
from app.schemas.admin import AdminUserUpdate, EventModeration, PlatformStats
from app.services import media_service, notification_service
from app.services.audit_service import record_admin_action
from app.services.email_templates import admin_notice
from app.services.order_info import attach_order_event_info
from app.services.session_service import revoke_all_user_sessions
from app.utils.pagination import PageParams, paginate


def set_event_artwork(
    db: Session,
    event_id: int,
    data: bytes | None,
    content_type: str | None,
    update: "EventArtworkUpdate",
    admin: User,
) -> Event:
    """Admin artwork upload, replacement, credit and verification.

    An administrator may upload a new artwork for any event, replace an existing
    artwork, attach or change an artwork credit, mark an artwork as official, and
    record an art-verification decision. The underlying content fields that
    describe the event itself (``title``, ``venue``, ``starts_at``, ``price_note``
    and the like) are not changed by this endpoint, so existing verification
    labels and the seven Bonny listings stay intact.
    """
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    if update.poster_url is not None and update.poster_url.strip():
        event.poster_url = update.poster_url
        event.poster_public_id = None

    if update.poster_credit is not None:
        event.flyer_credit = update.poster_credit

    if update.flyer_is_official is not None:
        event.flyer_is_official = update.flyer_is_official

    if update.verification_status is not None:
        event.verification_status = update.verification_status
        event.last_verified_at = datetime.now(timezone.utc)

    if data is not None:
        local_result = media_service.upload_image(
            data,
            content_type=content_type,
            kind="events",
            public_id=f"admin-event-{event_id}",
        )
        previous = event.poster_public_id
        event.poster_url = local_result["url"][:512]
        event.poster_public_id = local_result["public_id"][:255]

        if previous and previous != event.poster_public_id:
            try:
                media_service.delete_image(previous)
            except AppError:
                pass

    record_admin_action(
        db,
        actor_id=admin.id,
        action="event.artwork.edited",
        target_type="event",
        target_id=event.id,
        details={
            "set_poster": data is not None,
            "poster_credit": update.poster_credit,
            "flyer_is_official": update.flyer_is_official,
            "verification_status": update.verification_status,
        },
    )

    db.commit()
    db.refresh(event)
    return event


def remove_event_artwork(
    db: Session,
    event_id: int,
    admin: User,
) -> Event:
    """Admin removal of event artwork."""
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    if not event.poster_public_id and not event.poster_url:
        raise NotFoundError("This event has no artwork")

    previous = event.poster_public_id
    event.poster_url = None
    event.poster_public_id = None

    if previous:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    record_admin_action(
        db,
        actor_id=admin.id,
        action="event.artwork.removed",
        target_type="event",
        target_id=event.id,
        details={},
    )

    db.commit()
    db.refresh(event)
    return event


def moderate_event(db: Session, event_id: int, admin: User) -> Event:
    """Admin removal of event artwork."""
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    if not event.poster_public_id and not event.poster_url:
        raise NotFoundError("This event has no artwork")

    previous = event.poster_public_id
    event.poster_url = None
    event.poster_public_id = None

    if previous:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    record_admin_action(
        db,
        actor_id=admin.id,
        action="event.artwork.removed",
        target_type="event",
        target_id=event.id,
        details={},
    )

    db.commit()
    db.refresh(event)

    return event


def moderate_event(
    db: Session,
    event_id: int,
    decision: EventModeration,
    admin: User | None = None,
) -> Event:
    """Suspend a published event, or restore a suspended one."""
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    target = EventStatus(decision.status)

    if target == EventStatus.SUSPENDED and event.status != EventStatus.PUBLISHED:
        raise ConflictError("Only published events can be suspended")

    if target == EventStatus.PUBLISHED and event.status != EventStatus.SUSPENDED:
        raise ConflictError("Only suspended events can be restored")

    event.status = target

    if admin is not None:
        record_admin_action(
            db,
            actor_id=admin.id,
            action=f"event.{target.value}",
            target_type="event",
            target_id=event.id,
            details={"previous_status": str(event.status)},
        )

        notification_service.notify(
            db,
            user_id=event.organiser_id,
            notification_type="admin.event_moderated",
            title=f"An administrator updated {event.title}",
            body=f"This event is now {target.value}.",
            resource_type="event",
            resource_id=event.id,
        )

    db.commit()

    return event


def get_platform_stats(db: Session) -> PlatformStats:
    """Return platform totals, with paid revenue grouped by currency."""
    total_events = db.scalar(select(func.count(Event.id))) or 0

    tickets_sold = db.scalar(
        select(func.coalesce(func.sum(Order.quantity), 0)).where(
            Order.status == OrderStatus.PAID
        )
    ) or 0

    revenue_rows = db.execute(
        select(Order.currency, func.sum(Order.total_minor))
        .where(Order.status == OrderStatus.PAID)
        .group_by(Order.currency)
    ).all()

    revenue_by_currency_minor = {
        currency: int(amount)
        for currency, amount in revenue_rows
    }

    return PlatformStats(
        total_events=int(total_events),
        tickets_sold=int(tickets_sold),
        revenue_by_currency_minor=revenue_by_currency_minor,
    )


def list_users(
    db: Session,
    params: PageParams,
    *,
    role: UserRole | None = None,
    is_active: bool | None = None,
    search: str | None = None,
) -> dict:
    """List accounts for administration, newest first."""
    query = select(User)

    if role is not None:
        query = query.where(User.role == role)

    if is_active is not None:
        query = query.where(User.is_active.is_(is_active))

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.where(
            or_(
                func.lower(User.email).like(term),
                func.lower(User.name).like(term),
            )
        )

    query = query.order_by(User.id.desc())

    return paginate(db, query, params)


def set_user_active(
    db: Session,
    user_id: int,
    admin: User,
    data: AdminUserUpdate,
) -> User:
    """Activate or deactivate an account. Deactivation revokes its sessions."""
    if data.is_active is None:
        raise ConflictError("Provide is_active to update this account")

    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
    )

    if user is None:
        raise NotFoundError("User not found")

    if user.id == admin.id and not data.is_active:
        raise ForbiddenError("You cannot deactivate your own account")

    if user.is_active == data.is_active:
        raise ConflictError(
            "This account is already "
            + ("active" if data.is_active else "deactivated")
        )

    user.is_active = data.is_active

    if not data.is_active:
        revoke_all_user_sessions(db, user.id)

    record_admin_action(
        db,
        actor_id=admin.id,
        action="user.activated" if data.is_active else "user.deactivated",
        target_type="user",
        target_id=user.id,
        details={"role": str(user.role)},
    )

    notification_service.notify(
        db,
        user_id=user.id,
        notification_type="admin.account_updated",
        title="An administrator updated your account",
        body=(
            "Your account has been reactivated."
            if data.is_active
            else "Your account has been deactivated."
        ),
        resource_type="user",
        resource_id=user.id,
        email=admin_notice(
            user.name,
            (
                "Your GateTix account has been reactivated."
                if data.is_active
                else "Your GateTix account has been deactivated. "
                "Contact support if you think this is a mistake."
            ),
        ),
    )

    db.commit()
    db.refresh(user)

    return user


def list_events(
    db: Session,
    params: PageParams,
    status: EventStatus | None = None,
) -> dict:
    """List events for administration, soonest first."""
    query = select(Event)

    if status is not None:
        query = query.where(Event.status == status)

    query = query.order_by(Event.starts_at, Event.id)

    return paginate(db, query, params)


def list_orders(
    db: Session,
    params: PageParams,
    status: OrderStatus | None = None,
) -> dict:
    """List orders for administration, newest first."""
    query = select(Order)

    if status is not None:
        query = query.where(Order.status == status)

    query = query.order_by(Order.id.desc())

    page = paginate(db, query, params)
    attach_order_event_info(db, page["items"])
    return page


def list_refund_requests(
    db: Session,
    params: PageParams,
    status: str | None = None,
) -> dict:
    """List refund requests for review, newest first."""
    query = select(RefundRequest)

    if status is not None:
        query = query.where(RefundRequest.status == status)

    query = query.order_by(RefundRequest.id.desc())

    return paginate(db, query, params)


def recent_activity(db: Session, limit: int = 50) -> list[AdminAuditLog]:
    """Return the most recent administrative actions."""
    return list(
        db.scalars(
            select(AdminAuditLog)
            .order_by(AdminAuditLog.id.desc())
            .limit(max(1, min(limit, 200)))
        ).all()
    )


def list_activity(db: Session, limit: int = 50) -> list[dict]:
    """Return recent administrative actions with their details parsed."""
    import json

    activity = []

    for row in recent_activity(db, limit):
        try:
            details = json.loads(row.details or "{}")
        except ValueError:
            details = {}

        activity.append(
            {
                "id": row.id,
                "actor_id": row.actor_id,
                "action": row.action,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "details": details,
                "created_at": row.created_at,
            }
        )

    return activity
