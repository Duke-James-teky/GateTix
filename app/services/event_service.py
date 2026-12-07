from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.models.enums import EventStatus, OrderStatus
from app.models.event import Event
from app.models.growth import EventAnnouncement, OrganiserFollow
from app.models.order import Order
from app.models.payments import PaymentTransaction
from app.models.ticket import Ticket
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.schemas.event import (
    EventCreate,
    EventOrderRead,
    EventOrderTicketRead,
    EventUpdate,
)
from app.services import email_outbox, email_templates, media_service, notification_service
from app.services.reservation_service import release_expired_reservations
from app.utils.pagination import PageParams, paginate

EDITABLE_STATUSES = {EventStatus.DRAFT, EventStatus.PUBLISHED}


def _attendee_ids(db: Session, event_id: int, limit: int = 200) -> list[int]:
    """Return the buyers of paid orders for an event (bounded)."""
    return list(
        db.scalars(
            select(Order.attendee_id)
            .where(
                Order.event_id == event_id,
                Order.status == OrderStatus.PAID,
            )
            .order_by(Order.id)
            .limit(limit)
        ).all()
    )


def create_event(db: Session, organiser: User, data: EventCreate) -> Event:
    """Create a draft event owned by the organiser."""
    event = Event(organiser_id=organiser.id, **data.model_dump())
    db.add(event)
    db.commit()
    return event


def update_event(db: Session, event: Event, data: EventUpdate) -> Event:
    """Apply organiser updates while protecting financial event data."""
    updates = {
        field: value
        for field, value in data.model_dump(exclude_unset=True).items()
        if value is not None
    }

    if not updates:
        raise BadRequestError("No changes provided")

    # Release expired reservations before taking the event lock.
    # This function may commit the current transaction.
    if "currency" in updates:
        release_expired_reservations(db, event.id)

    # Lock and refresh the event so concurrent reservations and updates
    # coordinate through the same database row.
    locked_event = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked_event is None:
        raise NotFoundError("Event not found")

    if locked_event.status not in EDITABLE_STATUSES:
        raise ConflictError(
            f"A {locked_event.status} event cannot be edited"
        )

    # Currency cannot change after a paid order or active reservation exists.
    new_currency = updates.get("currency")
    if (
        new_currency is not None
        and new_currency != locked_event.currency
    ):
        has_financial_activity = db.scalar(
            select(Order.id)
            .where(
                Order.event_id == locked_event.id,
                Order.status.in_(
                    [OrderStatus.PAID, OrderStatus.PENDING]
                ),
            )
            .limit(1)
        )

        if has_financial_activity is not None:
            raise ConflictError(
                "Event currency cannot be changed after tickets have "
                "been sold or reserved"
            )

    if (
        "registration_fields" in updates
        and updates["registration_fields"] != (locked_event.registration_fields or [])
    ):
        existing_order_id = db.scalar(
            select(Order.id)
            .where(Order.event_id == locked_event.id)
            .limit(1)
        )
        if existing_order_id is not None:
            raise ConflictError(
                "The registration form cannot be changed after registrations or orders exist"
            )

    # Compare date updates against stored values too.
    starts_at = updates.get("starts_at", locked_event.starts_at)
    ends_at = updates.get("ends_at", locked_event.ends_at)

    if ends_at <= starts_at:
        raise BadRequestError("ends_at must be after starts_at")

    changed = [
        field
        for field in ("title", "description", "venue", "starts_at")
        if field in updates
    ]

    for field, value in updates.items():
        setattr(locked_event, field, value)

    if changed and locked_event.status == EventStatus.PUBLISHED:
        notification_service.notify_many(
            db,
            _attendee_ids(db, locked_event.id),
            notification_type="event.updated",
            title=f"{locked_event.title} was updated",
            body=(
                "The organiser updated this event. Open the event page for "
                "the latest details."
            ),
            resource_type="event",
            resource_id=locked_event.id,
        )

    db.commit()
    db.refresh(locked_event)

    return locked_event


def list_event_announcements(
    db: Session, event_id: int
) -> list[EventAnnouncement]:
    """List messages previously sent to an event's confirmed registrants."""
    return list(
        db.scalars(
            select(EventAnnouncement)
            .where(EventAnnouncement.event_id == event_id)
            .order_by(EventAnnouncement.id.desc())
        ).all()
    )


def send_event_announcement(
    db: Session,
    event: Event,
    title: str,
    body: str,
) -> EventAnnouncement:
    """Save an update and notify each unique account with a confirmed order."""
    attendee_ids = list(
        db.scalars(
            select(Order.attendee_id)
            .where(
                Order.event_id == event.id,
                Order.status == OrderStatus.PAID,
            )
            .distinct()
            .order_by(Order.attendee_id)
        ).all()
    )
    attendees = (
        list(
            db.scalars(
                select(User).where(
                    User.id.in_(attendee_ids),
                    User.is_active.is_(True),
                )
            ).all()
        )
        if attendee_ids
        else []
    )
    active_attendee_ids = [attendee.id for attendee in attendees]
    email_attendees = [
        attendee for attendee in attendees if attendee.event_email_updates
    ]

    announcement = EventAnnouncement(
        event_id=event.id,
        organiser_id=event.organiser_id,
        title=title,
        body=body,
        recipient_count=0,
        email_recipient_count=0,
    )
    db.add(announcement)
    db.flush()

    delivered = 0
    for start in range(0, len(active_attendee_ids), 200):
        delivered += notification_service.notify_many(
            db,
            active_attendee_ids[start:start + 200],
            notification_type="event.announcement",
            title=f"{event.title}: {title}",
            body=body,
            resource_type="event",
            resource_id=event.id,
        )

    settings = get_settings()
    preferences_url = f"{settings.frontend_base_url.rstrip('/')}/settings"
    for attendee in email_attendees:
        email_subject, email_body = email_templates.event_announcement(
            attendee.name,
            event.title,
            title,
            body,
            preferences_url,
        )
        email_outbox.queue_email(
            db,
            recipient=attendee.email,
            subject=email_subject,
            body=email_body,
        )

    announcement.recipient_count = delivered
    announcement.email_recipient_count = len(email_attendees)
    db.commit()
    db.refresh(announcement)
    return announcement


def publish_event(db: Session, event: Event) -> Event:
    """Make a draft event visible. It needs at least one ticket tier."""
    if event.status != EventStatus.DRAFT:
        raise ConflictError("Only draft events can be published")

    tier_count = db.scalar(
        select(func.count()).select_from(TicketTier).where(
            TicketTier.event_id == event.id
        )
    )

    if not tier_count:
        raise BadRequestError("Add at least one ticket tier before publishing")

    event.status = EventStatus.PUBLISHED

    followers = db.scalars(
        select(OrganiserFollow.follower_id)
        .where(OrganiserFollow.organiser_id == event.organiser_id)
        .limit(200)
    ).all()

    notification_service.notify_many(
        db,
        list(followers),
        notification_type="event.published",
        title=f"New event: {event.title}",
        body=f"{event.venue}, {event.city}. Tickets are on sale now.",
        resource_type="event",
        resource_id=event.id,
    )

    db.commit()
    return event


def unpublish_event(db: Session, event: Event) -> Event:
    """Hide a published event from browsing. Existing orders stay valid."""
    locked = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked is None:
        raise NotFoundError("Event not found")

    if locked.status != EventStatus.PUBLISHED:
        raise ConflictError("Only published events can be unpublished")

    locked.status = EventStatus.DRAFT
    db.commit()
    db.refresh(locked)

    return locked


def set_poster(
    db: Session,
    event: Event,
    data: bytes,
    content_type: str | None,
) -> Event:
    """Upload a poster to Cloudinary and store its reference on the event."""
    result = media_service.upload_image(
        data,
        content_type=content_type,
        kind="events",
        public_id=f"event-{event.id}",
    )

    locked = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked is None:
        raise NotFoundError("Event not found")

    previous = locked.poster_public_id
    locked.poster_url = result["url"][:512]
    locked.poster_public_id = result["public_id"][:255]

    db.commit()
    db.refresh(locked)

    if previous and previous != locked.poster_public_id:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    return locked


def add_gallery_image(
    db: Session,
    event: Event,
    data: bytes,
    content_type: str | None,
) -> Event:
    """Append one additional image, up to the three-image gallery limit."""
    locked = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFoundError("Event not found")
    if len(locked.gallery_urls or []) >= 3:
        raise ConflictError("An event can have no more than three additional images")

    result = media_service.upload_image(
        data,
        content_type=content_type,
        kind="events",
        public_id=f"event-{event.id}-gallery-{uuid4().hex}",
    )
    urls = list(locked.gallery_urls or [])
    public_ids = list(locked.gallery_public_ids or [])
    urls.append(result["url"][:512])
    public_ids.append(result["public_id"][:255])
    locked.gallery_urls = urls
    locked.gallery_public_ids = public_ids

    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            media_service.delete_image(result["public_id"])
        except AppError:
            pass
        raise

    db.refresh(locked)
    return locked


def remove_gallery_image(
    db: Session, event: Event, image_index: int
) -> Event:
    """Remove an additional gallery image by its zero-based position."""
    locked = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise NotFoundError("Event not found")

    urls = list(locked.gallery_urls or [])
    public_ids = list(locked.gallery_public_ids or [])
    if image_index < 0 or image_index >= len(urls):
        raise NotFoundError("Gallery image not found")

    urls.pop(image_index)
    previous = public_ids.pop(image_index) if image_index < len(public_ids) else None
    locked.gallery_urls = urls
    locked.gallery_public_ids = public_ids
    db.commit()
    db.refresh(locked)

    if previous:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass
    return locked


def remove_poster(db: Session, event: Event) -> Event:
    """Remove an event poster, from the database and from Cloudinary."""
    locked = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked is None:
        raise NotFoundError("Event not found")

    if not locked.poster_public_id and not locked.poster_url:
        raise NotFoundError("This event has no poster")

    previous = locked.poster_public_id
    locked.poster_url = None
    locked.poster_public_id = None

    db.commit()
    db.refresh(locked)

    if previous:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    return locked


def get_public_event(db: Session, event_id: int) -> Event:
    """Return a published event with its tiers.

    Unlisted events are hidden from browsing but reachable by direct link.
    Anything else looks like it does not exist. Check visibility before any
    reservation-expiry work so anonymous requests for hidden events are read-only.
    """
    visible_event_id = db.scalar(
        select(Event.id).where(
            Event.id == event_id,
            Event.status == EventStatus.PUBLISHED,
        )
    )
    if visible_event_id is None:
        raise NotFoundError("Event not found")

    release_expired_reservations(db, event_id)

    event = db.scalar(
        select(Event)
        .where(
            Event.id == event_id,
            Event.status == EventStatus.PUBLISHED,
        )
        .options(selectinload(Event.tiers))
        .execution_options(populate_existing=True)
    )

    if event is None:
        raise NotFoundError("Event not found")

    attach_organiser_names(db, [event])
    return event


def list_events(
    db: Session,
    params: PageParams,
    city: str | None = None,
    category: str | None = None,
    period: str = "upcoming",
    starts_after: datetime | None = None,
    starts_before: datetime | None = None,
) -> dict:
    """List published public events for the requested time period."""
    if starts_after and starts_before and starts_after > starts_before:
        raise BadRequestError("starts_after must not be later than starts_before")

    query = select(Event).where(
        Event.status == EventStatus.PUBLISHED,
        Event.visibility == "public",
    )

    now = datetime.now(timezone.utc)

    if period == "upcoming":
        query = query.where(Event.starts_at >= now)
    elif period == "past":
        query = query.where(Event.starts_at < now)
    elif period != "all":
        raise BadRequestError("period must be upcoming, past or all")

    if city and city.strip():
        query = query.where(func.lower(Event.city) == city.strip().lower())

    if category and category.strip():
        query = query.where(func.lower(Event.category) == category.strip().lower())

    if starts_after:
        query = query.where(Event.starts_at >= starts_after)

    if starts_before:
        query = query.where(Event.starts_at <= starts_before)

    if period == "past":
        query = query.order_by(Event.starts_at.desc(), Event.id.desc())
    else:
        query = query.order_by(Event.starts_at, Event.id)

    page = paginate(db, query, params)
    attach_price_summary(db, page["items"])
    attach_organiser_names(db, page["items"])
    return page


def attach_organiser_names(db: Session, events: list[Event]) -> None:
    """Attach the organiser's display name to each event (one query)."""
    organiser_ids = {event.organiser_id for event in events}
    if not organiser_ids:
        return
    users = {
        user.id: user
        for user in db.scalars(
            select(User).where(User.id.in_(organiser_ids))
        )
    }
    for event in events:
        user = users.get(event.organiser_id)
        event.organiser_name = user.name if user is not None else None


def attach_price_summary(db: Session, events: list[Event]) -> None:
    """Attach the cheapest tier price and remaining inventory to events.

    One aggregate query for every event on the page, so listing never
    triggers a query per card.
    """
    event_ids = [event.id for event in events]

    if not event_ids:
        return

    rows = db.execute(
        select(
            TicketTier.event_id,
            func.min(TicketTier.price_minor),
            func.coalesce(
                func.sum(
                    TicketTier.quantity - TicketTier.sold - TicketTier.reserved
                ),
                0,
            ),
        )
        .where(TicketTier.event_id.in_(event_ids))
        .group_by(TicketTier.event_id)
    ).all()

    summary = {
        event_id: (min_price, remaining)
        for event_id, min_price, remaining in rows
    }

    for event in events:
        min_price, remaining = summary.get(event.id, (None, None))
        event.min_price_minor = min_price
        event.tickets_remaining = remaining


def list_my_events(
    db: Session,
    organiser: User,
    params: PageParams,
    status: EventStatus | None = None,
) -> dict:
    """List every event owned by an organiser, drafts included."""
    query = select(Event).where(Event.organiser_id == organiser.id)

    if status is not None:
        query = query.where(Event.status == status)

    query = query.order_by(Event.starts_at.desc(), Event.id.desc())

    page = paginate(db, query, params)
    attach_price_summary(db, page["items"])
    attach_organiser_names(db, page["items"])
    return page


def get_owned_event_detail(db: Session, event: Event) -> Event:
    """Return one of the organiser's own events with its tiers, any status."""
    loaded = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .options(selectinload(Event.tiers))
        .execution_options(populate_existing=True)
    )

    if loaded is None:
        raise NotFoundError("Event not found")

    attach_organiser_names(db, [loaded])
    return loaded


def list_event_orders(
    db: Session,
    event: Event,
    params: PageParams,
) -> dict:
    """List one page of orders for an event, with attendee and tier names."""
    base = select(Order).where(Order.event_id == event.id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))

    orders = db.scalars(
        base.order_by(Order.id.desc())
        .limit(params.size)
        .offset(params.offset)
        .options(selectinload(Order.tickets))
    ).all()

    order_ids = {order.id for order in orders}
    payments = (
        db.scalars(
            select(PaymentTransaction)
            .where(PaymentTransaction.order_id.in_(order_ids))
            .order_by(PaymentTransaction.id.desc())
        ).all()
        if order_ids
        else []
    )
    latest_payment = {}
    for payment in payments:
        latest_payment.setdefault(payment.order_id, payment)

    user_ids = {order.attendee_id for order in orders}
    tier_ids = {order.tier_id for order in orders}

    users = (
        {user.id: user for user in db.scalars(select(User).where(User.id.in_(user_ids)))}
        if user_ids
        else {}
    )
    tiers = (
        {
            tier.id: tier
            for tier in db.scalars(
                select(TicketTier).where(TicketTier.id.in_(tier_ids))
            )
        }
        if tier_ids
        else {}
    )

    items = []

    for order in orders:
        attendee = users.get(order.attendee_id)
        tier = tiers.get(order.tier_id)

        items.append(
            EventOrderRead(
                id=order.id,
                attendee_id=order.attendee_id,
                attendee_name=attendee.name if attendee is not None else "Guest",
                attendee_email=attendee.email if attendee is not None else "",
                tier_id=order.tier_id,
                tier_name=tier.name if tier is not None else "Ticket",
                quantity=order.quantity,
                total_minor=order.total_minor,
                service_fee_minor=order.service_fee_minor,
                processing_fee_minor=order.processing_fee_minor,
                buyer_total_minor=order.buyer_total_minor,
                currency=order.currency,
                status=order.status,
                payment_provider=(
                    latest_payment[order.id].provider
                    if order.id in latest_payment
                    else None
                ),
                payment_reference=(
                    latest_payment[order.id].reference
                    if order.id in latest_payment
                    else None
                ),
                payment_status=(
                    latest_payment[order.id].status
                    if order.id in latest_payment
                    else None
                ),
                created_at=order.created_at,
                paid_at=order.paid_at,
                registration_answers=order.registration_answers or [],
                tickets=[
                    EventOrderTicketRead.model_validate(ticket)
                    for ticket in order.tickets
                ],
            )
        )

    return {"items": items, "total": total, "page": params.page, "size": params.size}
