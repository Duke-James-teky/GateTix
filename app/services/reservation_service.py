
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.models.enums import EventStatus, OrderStatus
from app.models.event import Event
from app.models.order import Order
from app.models.ticket_tier import TicketTier
from app.models.growth import PromoterAttribution, PromoterLink, PromoterProfile
from app.models.enums import ApplicationStatus
from app.models.user import User
from app.schemas.order import OrderCreate
from app.services.ticket_service import issue_tickets

settings = get_settings()


def _tickets(count: int) -> str:
    return f"{count} ticket" if count == 1 else f"{count} tickets"


def _resolve_promoter_link(
    db: Session, event_id: int, attendee: User, referral_code: str | None
) -> PromoterLink | None:
    """Validate an optional referral code before creating an order."""
    if referral_code is None:
        return None

    code = referral_code.strip().upper()
    link = db.scalar(
        select(PromoterLink).where(
            PromoterLink.event_id == event_id,
            func.upper(PromoterLink.code) == code,
            PromoterLink.is_active.is_(True),
        )
    )
    if link is None:
        raise BadRequestError("This referral code is invalid or inactive")

    if link.promoter_id == attendee.id:
        raise BadRequestError("You cannot use your own promoter referral code")

    approved = db.scalar(
        select(PromoterProfile.id).where(
            PromoterProfile.user_id == link.promoter_id,
            PromoterProfile.status == ApplicationStatus.APPROVED,
        )
    )
    if approved is None:
        raise BadRequestError("This promoter is not currently approved")

    return link


def release_expired_reservations(db: Session, event_id: int) -> int:
    """Expire unpaid reservations whose time is up and return their tickets."""
    now = datetime.now(timezone.utc)
    is_expired = (
        Order.event_id == event_id,
        Order.status == OrderStatus.PENDING,
        Order.expires_at <= now,
    )

    # Fast path: usually nothing has expired, so we lock nothing.
    if db.scalar(select(Order.id).where(*is_expired).limit(1)) is None:
        return 0

    # Lock every tier of the event in id order to avoid deadlocks.
    tiers = {
        tier.id: tier
        for tier in db.scalars(
            select(TicketTier)
            .where(TicketTier.event_id == event_id)
            .order_by(TicketTier.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }

    # Recheck expired orders after acquiring the locks.
    expired_orders = db.scalars(
        select(Order)
        .where(*is_expired)
        .order_by(Order.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    released_tiers = set()

    for order in expired_orders:
        order.status = OrderStatus.EXPIRED
        tier = tiers[order.tier_id]
        tier.reserved = max(0, tier.reserved - order.quantity)
        released_tiers.add(order.tier_id)

    db.commit()

    # Released holds are offered to the waitlist. The import is local to keep
    # the reservation and waitlist services from importing each other.
    if released_tiers:
        from app.services.waitlist_service import promote_waiters

        for tier_id in sorted(released_tiers):
            promote_waiters(db, tier_id)

    return len(expired_orders)


def reserve_tickets(db: Session, attendee: User, data: OrderCreate) -> Order:
    """Hold tickets for the attendee. Free tiers are completed immediately."""
    tier = db.get(TicketTier, data.tier_id)
    if tier is None:
        raise NotFoundError("Ticket tier not found")

    event_id = tier.event_id

    # Release expired reservations before acquiring the event lock because
    # this operation may commit the current database transaction.
    release_expired_reservations(db, event_id)

    # Lock the event first. Currency updates use the same lock.
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if event is None or event.status != EventStatus.PUBLISHED:
        raise NotFoundError("Event not found")

    if event.starts_at <= datetime.now(timezone.utc):
        raise BadRequestError("This event has already started")

    already_pending = db.scalar(
        select(Order.id).where(
            Order.attendee_id == attendee.id,
            Order.event_id == event.id,
            Order.status == OrderStatus.PENDING,
        )
    )
    if already_pending is not None:
        raise ConflictError("You already have a pending reservation for this event")

    # Lock the tier after the event to maintain a consistent lock order.
    tier = db.scalar(
        select(TicketTier)
        .where(TicketTier.id == data.tier_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if tier is None:
        raise NotFoundError("Ticket tier not found")

    promoter_link = _resolve_promoter_link(
        db, event.id, attendee, data.referral_code
    )

    now = datetime.now(timezone.utc)

    if not tier.is_active:
        raise BadRequestError("This ticket tier is not on sale")

    if now < tier.sales_start:
        raise BadRequestError("Ticket sales for this tier have not started yet")

    if now > tier.sales_end:
        raise BadRequestError("Ticket sales for this tier have ended")

    if data.quantity > tier.max_per_order:
        raise BadRequestError(
            f"You can buy at most {_tickets(tier.max_per_order)} per order"
        )

    available = tier.quantity - tier.sold - tier.reserved

    if available <= 0:
        raise ConflictError("Sold out")

    if data.quantity > available:
        raise ConflictError(f"Only {_tickets(available)} left")

    is_free = tier.price_minor == 0

    if is_free:
        # Free tiers skip payment and issue tickets immediately.
        tier.sold += data.quantity

        order = Order(
            attendee_id=attendee.id,
            tier_id=tier.id,
            event_id=event.id,
            quantity=data.quantity,
            total_minor=0,
            currency=event.currency,
            status=OrderStatus.PAID,
        )
    else:
        # Paid tiers reserve inventory until payment is confirmed.
        tier.reserved += data.quantity

        order = Order(
            attendee_id=attendee.id,
            tier_id=tier.id,
            event_id=event.id,
            quantity=data.quantity,
            total_minor=tier.price_minor * data.quantity,
            currency=event.currency,
            status=OrderStatus.PENDING,
            expires_at=now + timedelta(
                minutes=settings.reservation_hold_minutes
            ),
        )

    db.add(order)

    try:
        # Persist the order ID before creating its immutable attribution record.
        db.flush()

        if promoter_link is not None:
            db.add(
                PromoterAttribution(
                    promoter_link_id=promoter_link.id,
                    order_id=order.id,
                )
            )

        if is_free:
            issue_tickets(db, order)

        db.commit()

    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "You already have a pending reservation for this event"
        ) from None

    if is_free:
        db.refresh(order, attribute_names=["tickets"])

    return order
