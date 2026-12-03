"""The waitlist workflow: join, leave, get offered released tickets, claim.

Offers never reserve inventory. A claim goes through the normal reservation
path, which takes the tier lock, so a waitlist can never oversell a tier.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.growth import WaitlistEntry
from app.models.order import Order
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.schemas.order import OrderCreate
from app.schemas.waitlist import WaitlistJoin
from app.services import email_templates, notification_service
from app.services.reservation_service import reserve_tickets
from app.utils.pagination import PageParams, paginate


ACTIVE_STATUSES = ("waiting", "offered")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def remaining_tickets(tier: TicketTier) -> int:
    """Return the tickets still on sale for a tier."""
    return tier.quantity - tier.sold - tier.reserved


def position_for(db: Session, entry: WaitlistEntry) -> int | None:
    """Return the entry's place in the queue (1 is next)."""
    if entry.status != "waiting":
        return None

    ahead = db.scalar(
        select(func.count())
        .select_from(WaitlistEntry)
        .where(
            WaitlistEntry.event_id == entry.event_id,
            WaitlistEntry.tier_id == entry.tier_id,
            WaitlistEntry.status == "waiting",
            or_(
                WaitlistEntry.created_at < entry.created_at,
                and_(
                    WaitlistEntry.created_at == entry.created_at,
                    WaitlistEntry.id < entry.id,
                ),
            ),
        )
    )

    return int(ahead or 0) + 1


def join_waitlist(
    db: Session,
    user: User,
    event_id: int,
    data: WaitlistJoin,
) -> WaitlistEntry:
    """Join the waitlist for a sold-out tier."""
    event = db.get(Event, event_id)

    if event is None or event.status != EventStatus.PUBLISHED:
        raise NotFoundError("Event not found")

    tier = db.get(TicketTier, data.tier_id)

    if tier is None or tier.event_id != event.id:
        raise NotFoundError("Ticket tier not found")

    now = _now()

    if not tier.is_active:
        raise BadRequestError("This ticket tier is not on sale")

    if remaining_tickets(tier) > 0:
        raise BadRequestError("Tickets are still available for this tier")

    if now < _ensure_utc(tier.sales_start):
        raise BadRequestError("Ticket sales for this tier have not started yet")

    if tier.sales_end is not None and now > _ensure_utc(tier.sales_end):
        raise BadRequestError("Ticket sales for this tier have ended")

    if _ensure_utc(event.starts_at) is not None and _ensure_utc(event.starts_at) <= now:
        raise BadRequestError("This event has already started")

    if data.quantity > tier.max_per_order:
        raise BadRequestError(
            "You can wait for at most "
            f"{tier.max_per_order} ticket(s) per entry"
        )

    entry = db.scalar(
        select(WaitlistEntry).where(
            WaitlistEntry.event_id == event.id,
            WaitlistEntry.tier_id == tier.id,
            WaitlistEntry.user_id == user.id,
        )
    )

    if entry is not None:
        if entry.status in ACTIVE_STATUSES:
            raise ConflictError("You are already on this waitlist")

        entry.status = "waiting"
        entry.quantity = data.quantity
        entry.offered_until = None
    else:
        entry = WaitlistEntry(
            event_id=event.id,
            tier_id=tier.id,
            user_id=user.id,
            quantity=data.quantity,
            status="waiting",
        )
        db.add(entry)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("You are already on this waitlist") from None

    db.refresh(entry)

    position = position_for(db, entry)

    notification_service.notify(
        db,
        user_id=user.id,
        notification_type="waitlist.joined",
        title=f"You joined the waitlist for {event.title}",
        body=(
            "We will let you know when tickets become available. "
            f"Your position is {position}."
        ),
        resource_type="event",
        resource_id=event.id,
    )
    db.commit()

    return entry


def leave_waitlist(db: Session, user: User, entry_id: int) -> None:
    """Remove the user's own active entry from a waitlist."""
    entry = db.scalar(
        select(WaitlistEntry)
        .where(WaitlistEntry.id == entry_id)
        .with_for_update()
    )

    if entry is None or entry.user_id != user.id:
        raise NotFoundError("Waitlist entry not found")

    if entry.status not in ACTIVE_STATUSES:
        raise ConflictError("This waitlist entry is no longer active")

    entry.status = "cancelled"
    entry.offered_until = None
    db.commit()


def my_entries(db: Session, user: User) -> list[tuple[WaitlistEntry, int | None]]:
    """Return the user's active waitlist entries with their positions."""
    entries = db.scalars(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.user_id == user.id,
            WaitlistEntry.status.in_(ACTIVE_STATUSES),
        )
        .order_by(WaitlistEntry.created_at)
    ).all()

    return [(entry, position_for(db, entry)) for entry in entries]


def event_waitlist(
    db: Session,
    event: Event,
    params: PageParams,
    tier_id: int | None = None,
) -> dict:
    """List the waitlist of an event for the organiser."""
    query = select(WaitlistEntry).where(WaitlistEntry.event_id == event.id)

    if tier_id is not None:
        query = query.where(WaitlistEntry.tier_id == tier_id)

    query = query.order_by(WaitlistEntry.created_at, WaitlistEntry.id)

    return paginate(db, query, params)


def claim_offer(db: Session, user: User, entry_id: int) -> Order:
    """Turn an offered waitlist place into a real reservation."""
    entry = db.get(WaitlistEntry, entry_id)

    if entry is None or entry.user_id != user.id:
        raise NotFoundError("Waitlist entry not found")

    if entry.status != "offered":
        raise ConflictError("This waitlist offer is not active")

    offered_until = _ensure_utc(entry.offered_until)

    if offered_until is not None and offered_until <= _now():
        _expire_entry(db, entry)
        raise ConflictError("This waitlist offer has expired")

    # reserve_tickets takes the tier lock and enforces availability, so a
    # claim can still fail with "Sold out" if someone was faster.
    order = reserve_tickets(
        db,
        user,
        OrderCreate(tier_id=entry.tier_id, quantity=entry.quantity),
    )

    locked = db.scalar(
        select(WaitlistEntry)
        .where(WaitlistEntry.id == entry_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked is not None and locked.status == "offered":
        locked.status = "claimed"
        locked.offered_until = None
        db.commit()

    return order


def _expire_entry(db: Session, entry: WaitlistEntry) -> None:
    """Expire one offer and offer the place to the next person in line."""
    entry.status = "expired"
    entry.offered_until = None
    db.commit()

    promote_waiters(db, entry.tier_id)


def expire_offers(db: Session, event_id: int | None = None) -> int:
    """Expire stale offers and pass them to the next people in line."""
    query = select(WaitlistEntry).where(
        WaitlistEntry.status == "offered",
        WaitlistEntry.offered_until.is_not(None),
        WaitlistEntry.offered_until <= _now(),
    )

    if event_id is not None:
        query = query.where(WaitlistEntry.event_id == event_id)

    entries = db.scalars(
        query.with_for_update(skip_locked=True)
    ).all()

    tier_ids = set()
    count = 0

    for entry in entries:
        entry.status = "expired"
        entry.offered_until = None
        tier_ids.add(entry.tier_id)
        count += 1

    db.commit()

    for tier_id in tier_ids:
        promote_waiters(db, tier_id)

    return count


def promote_waiters(db: Session, tier_id: int, limit: int = 25) -> int:
    """Offer released tickets to the people waiting for a tier.

    Offers do not reserve inventory, so this can never oversell the tier.
    """
    tier = db.scalar(
        select(TicketTier)
        .where(TicketTier.id == tier_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if tier is None or not tier.is_active:
        db.rollback()
        return 0

    now = _now()

    db.execute(
        update(WaitlistEntry)
        .where(
            WaitlistEntry.tier_id == tier_id,
            WaitlistEntry.status == "offered",
            WaitlistEntry.offered_until.is_not(None),
            WaitlistEntry.offered_until <= now,
        )
        .values(status="expired", offered_until=None)
    )

    available = remaining_tickets(tier)

    open_offers = db.scalar(
        select(func.coalesce(func.sum(WaitlistEntry.quantity), 0)).where(
            WaitlistEntry.tier_id == tier_id,
            WaitlistEntry.status == "offered",
            WaitlistEntry.offered_until > now,
        )
    )

    budget = available - int(open_offers or 0)

    if budget <= 0:
        db.commit()
        return 0

    entries = db.scalars(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.tier_id == tier_id,
            WaitlistEntry.status == "waiting",
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()

    offered_until = now + timedelta(
        minutes=max(1, get_settings().waitlist_offer_minutes)
    )

    promoted = 0

    for entry in entries:
        if entry.quantity > budget:
            continue

        entry.status = "offered"
        entry.offered_until = offered_until
        budget -= entry.quantity
        promoted += 1

        event = db.get(Event, entry.event_id)

        if event is not None:
            notification_service.notify(
                db,
                user_id=entry.user_id,
                notification_type="waitlist.offer",
                title=f"Tickets available for {event.title}",
                body=(
                    f"{entry.quantity} ticket(s) are available to you until "
                    f"{offered_until.strftime('%d %B %Y, %H:%M UTC')}. "
                    "Claim them from your waitlist."
                ),
                resource_type="event",
                resource_id=event.id,
                email=email_templates.waitlist_offer(
                    _name(db, entry.user_id),
                    event.title,
                    tier.name,
                    entry.quantity,
                    offered_until,
                ),
            )

        if budget <= 0:
            break

    db.commit()

    return promoted


def _name(db: Session, user_id: int) -> str:
    user = db.get(User, user_id)

    return user.name if user is not None else "there"
