"""Administration: moderation, lists, refund decisions and the audit trail."""



from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update

from sqlalchemy.orm import Session



from app.core.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)

from app.models.enums import ApplicationStatus, EventStatus, OrderStatus, UserRole

from app.models.event import Event

from app.models.growth import AdminAuditLog, CommunityMembership, EventSeries, CheckinDevice

from app.models.order import Order

from app.models.payments import RefundRequest

from app.models.user import User
from app.models.ticket import Ticket
from app.models.user_session import UserSession

from app.schemas.admin import (
    AdminUserUpdate,
    EventArtworkUpdate,
    EventModeration,
    PlatformStats,
    AdminAnalyticsRead,
    AdminCommunityVisibilityUpdate,
    AdminCheckinDeviceUpdate,
    AdminSessionRevokeResponse,
)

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
    update: EventArtworkUpdate,
    admin: User,
) -> Event:
    """Admin artwork upload, replacement, credit and verification.

    An administrator may upload artwork for any event, replace an existing
    artwork, attach or change its credit, mark it as official and record an
    art-verification decision. Fields absent from ``update`` are left alone, so
    the event's title, venue, dates, prices, registration links and any
    existing verification metadata are never rewritten by this endpoint.
    """
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    changed: dict[str, object] = {}

    poster_url = (update.poster_url or "").strip()

    if poster_url:
        event.poster_url = poster_url
        event.poster_public_id = None
        changed["poster_url"] = poster_url

    if update.poster_credit is not None:
        credit = update.poster_credit.strip()
        event.flyer_credit = credit or None
        changed["poster_credit"] = credit or None

    if update.flyer_is_official is not None:
        event.flyer_is_official = update.flyer_is_official
        changed["flyer_is_official"] = update.flyer_is_official

    if update.verification_status is not None:
        event.verification_status = update.verification_status
        event.last_verified_at = datetime.now(timezone.utc)
        changed["verification_status"] = update.verification_status

    if data is not None:
        stored = media_service.upload_image(
            data,
            content_type=content_type,
            kind="events",
            public_id=f"admin-event-{event_id}",
        )
        previous = event.poster_public_id
        event.poster_url = stored["url"][:512]
        event.poster_public_id = stored["public_id"][:255]
        changed["uploaded_artwork"] = True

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
        details=changed,
    )

    db.commit()
    db.refresh(event)

    return event


def remove_event_artwork(
    db: Session,
    event_id: int,
    admin: User,
) -> Event:
    """Remove an event's artwork from the database and from storage.

    Only the artwork reference is cleared; the credit, official flag and
    verification state stay as they were so no verification label is lost.
    """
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



    previous_status = str(event.status)
    event.status = target



    if admin is not None:

        record_admin_action(

            db,

            actor_id=admin.id,

            action=f"event.{target.value}",

            target_type="event",

            target_id=event.id,

            details={"previous_status": previous_status, "new_status": target.value},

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

        .where(Order.status == OrderStatus.PAID, Order.total_minor > 0)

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



    if user.role == UserRole.ADMIN:
        raise ForbiddenError(
            "Administrator accounts cannot be deactivated through user management"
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





def list_activity(
    db: Session,
    limit: int = 50,
    *,
    action: str | None = None,
    target_type: str | None = None,
    actor_id: int | None = None,
) -> list[dict]:
    """Return recent administrative actions with optional audit filters."""
    import json

    statement = select(AdminAuditLog)
    if action:
        statement = statement.where(AdminAuditLog.action == action)
    if target_type:
        statement = statement.where(AdminAuditLog.target_type == target_type)
    if actor_id is not None:
        statement = statement.where(AdminAuditLog.actor_id == actor_id)

    rows = db.scalars(
        statement.order_by(AdminAuditLog.id.desc()).limit(max(1, min(limit, 200)))
    ).all()
    activity = []

    for row in rows:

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




def get_admin_analytics(db: Session, *, days: int = 30) -> AdminAnalyticsRead:
    """Return daily paid ticket sales and check-ins in the Africa/Lagos timezone.

    Revenue remains grouped by currency. The function creates every calendar
    day in the selected period, including days with no activity, so chart
    timelines are stable and do not visually skip zero-activity days.
    """
    local_tz = ZoneInfo("Africa/Lagos")
    today = datetime.now(local_tz).date()
    starts_on = today - timedelta(days=days - 1)
    ends_on = today
    start_at = datetime.combine(starts_on, time.min, tzinfo=local_tz).astimezone(
        timezone.utc
    )
    end_at = datetime.combine(
        ends_on + timedelta(days=1), time.min, tzinfo=local_tz
    ).astimezone(timezone.utc)

    daily_sales: dict[date, dict] = {
        starts_on + timedelta(days=offset): {
            "day": starts_on + timedelta(days=offset),
            "paid_orders": 0,
            "tickets_sold": 0,
            "revenue": {},
        }
        for offset in range(days)
    }
    daily_checkins: dict[date, int] = {
        starts_on + timedelta(days=offset): 0
        for offset in range(days)
    }

    sales_rows = db.execute(
        select(Order.paid_at, Order.currency, Order.quantity, Order.total_minor)
        .where(
            Order.status == OrderStatus.PAID,
            Order.total_minor > 0,
            Order.paid_at.is_not(None),
            Order.paid_at >= start_at,
            Order.paid_at < end_at,
        )
    ).all()

    for paid_at, currency, quantity, amount_minor in sales_rows:
        if paid_at.tzinfo is None:
            paid_at = paid_at.replace(tzinfo=timezone.utc)
        day = paid_at.astimezone(local_tz).date()
        bucket = daily_sales.get(day)
        if bucket is None:
            continue
        bucket["paid_orders"] += 1
        bucket["tickets_sold"] += int(quantity or 0)
        currency_key = str(currency)
        bucket["revenue"][currency_key] = (
            bucket["revenue"].get(currency_key, 0) + int(amount_minor or 0)
        )

    checkin_rows = db.scalars(
        select(Ticket.checked_in_at).where(
            Ticket.status == "used",
            Ticket.checked_in_at.is_not(None),
            Ticket.checked_in_at >= start_at,
            Ticket.checked_in_at < end_at,
        )
    ).all()

    for checked_in_at in checkin_rows:
        if checked_in_at.tzinfo is None:
            checked_in_at = checked_in_at.replace(tzinfo=timezone.utc)
        day = checked_in_at.astimezone(local_tz).date()
        if day in daily_checkins:
            daily_checkins[day] += 1

    sales = [
        {
            "day": row["day"],
            "paid_orders": row["paid_orders"],
            "tickets_sold": row["tickets_sold"],
            "revenue_by_currency": [
                {"currency": currency, "amount_minor": amount}
                for currency, amount in sorted(row["revenue"].items())
            ],
        }
        for _, row in sorted(daily_sales.items())
    ]
    checkins = [
        {"day": day, "checkins": count}
        for day, count in sorted(daily_checkins.items())
    ]

    return AdminAnalyticsRead(
        days=days,
        starts_on=starts_on,
        ends_on=ends_on,
        sales_by_day=sales,
        checkins_by_day=checkins,
    )



def list_communities(
    db: Session,
    params: PageParams,
    *,
    is_public: bool | None = None,
) -> dict:
    """List community/event-series records with owner and membership summaries."""
    query = select(EventSeries)
    if is_public is not None:
        query = query.where(EventSeries.is_public.is_(is_public))
    query = query.order_by(EventSeries.created_at.desc(), EventSeries.id.desc())
    page = paginate(db, query, params)
    items = page["items"]
    if not items:
        return page

    community_ids = [item.id for item in items]
    owner_ids = {item.organiser_id for item in items}
    owners = {
        owner.id: owner.name
        for owner in db.scalars(select(User).where(User.id.in_(owner_ids))).all()
    }
    member_rows = db.execute(
        select(
            CommunityMembership.community_id,
            func.count(CommunityMembership.id),
        )
        .where(
            CommunityMembership.community_id.in_(community_ids),
            CommunityMembership.status == "active",
        )
        .group_by(CommunityMembership.community_id)
    ).all()
    members = {int(community_id): int(count) for community_id, count in member_rows}

    page["items"] = [
        {
            "id": item.id,
            "organiser_id": item.organiser_id,
            "organiser_name": owners.get(item.organiser_id, "Unknown organiser"),
            "title": item.title,
            "description": item.description,
            "is_public": item.is_public,
            "member_count": members.get(item.id, 0),
            "created_at": item.created_at,
        }
        for item in items
    ]
    return page


def set_community_visibility(
    db: Session,
    community_id: int,
    admin: User,
    is_public: bool,
) -> dict:
    """Hide or restore a community without deleting its memberships or events."""
    community = db.scalar(
        select(EventSeries)
        .where(EventSeries.id == community_id)
        .with_for_update()
    )
    if community is None:
        raise NotFoundError("Community not found")
    if community.is_public == is_public:
        raise ConflictError(
            "This community is already " + ("public" if is_public else "hidden")
        )

    previous = community.is_public
    community.is_public = is_public
    record_admin_action(
        db,
        actor_id=admin.id,
        action="community.visibility_changed",
        target_type="community",
        target_id=community.id,
        details={"previous_is_public": previous, "is_public": is_public},
    )
    notification_service.notify(
        db,
        user_id=community.organiser_id,
        notification_type="admin.community_visibility",
        title="An administrator updated your community",
        body=(
            "Your community is now visible on GateTix."
            if is_public
            else "Your community has been hidden from public discovery. Its members and content have not been deleted."
        ),
        resource_type="community",
        resource_id=community.id,
    )
    db.commit()
    db.refresh(community)
    owner = db.get(User, community.organiser_id)
    member_count = db.scalar(
        select(func.count(CommunityMembership.id)).where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.status == "active",
        )
    ) or 0
    return {
        "id": community.id,
        "organiser_id": community.organiser_id,
        "organiser_name": owner.name if owner else "Unknown organiser",
        "title": community.title,
        "description": community.description,
        "is_public": community.is_public,
        "member_count": int(member_count),
        "created_at": community.created_at,
    }


def list_checkin_devices(
    db: Session,
    params: PageParams,
    *,
    is_active: bool | None = None,
) -> dict:
    """List device registrations without returning device-key material."""
    query = select(CheckinDevice)
    if is_active is not None:
        query = query.where(CheckinDevice.is_active.is_(is_active))
    query = query.order_by(CheckinDevice.created_at.desc(), CheckinDevice.id.desc())
    return paginate(db, query, params)


def set_checkin_device_active(
    db: Session,
    device_id: int,
    admin: User,
    data: AdminCheckinDeviceUpdate,
) -> CheckinDevice:
    """Activate or revoke a check-in device and record the administrator action."""
    device = db.scalar(
        select(CheckinDevice)
        .where(CheckinDevice.id == device_id)
        .with_for_update()
    )
    if device is None:
        raise NotFoundError("Check-in device not found")
    if device.is_active == data.is_active:
        raise ConflictError(
            "This check-in device is already "
            + ("active" if data.is_active else "revoked")
        )

    device.is_active = data.is_active
    record_admin_action(
        db,
        actor_id=admin.id,
        action="checkin_device.activated" if data.is_active else "checkin_device.revoked",
        target_type="checkin_device",
        target_id=device.id,
        details={"event_id": device.event_id, "owner_user_id": device.user_id},
    )
    db.commit()
    db.refresh(device)
    return device


def list_active_sessions(db: Session, params: PageParams) -> dict:
    """List active, unexpired sessions without exposing refresh-token hashes."""
    now = datetime.now(timezone.utc)
    query = select(UserSession).where(
        UserSession.revoked_at.is_(None),
        UserSession.expires_at > now,
    ).order_by(UserSession.last_used_at.desc(), UserSession.id.desc())
    return paginate(db, query, params)


def revoke_user_sessions(
    db: Session,
    user_id: int,
    admin: User,
) -> AdminSessionRevokeResponse:
    """Revoke all sessions for a user and log the security action."""
    target = db.get(User, user_id)
    if target is None:
        raise NotFoundError("User not found")

    now = datetime.now(timezone.utc)
    result = db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == target.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    revoked_count = int(result.rowcount or 0)
    record_admin_action(
        db,
        actor_id=admin.id,
        action="user.sessions_revoked",
        target_type="user",
        target_id=target.id,
        details={"revoked_sessions": revoked_count, "target_role": target.role.value},
    )
    db.commit()
    return AdminSessionRevokeResponse(
        user_id=target.id,
        revoked_sessions=revoked_count,
    )
