from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.models.enums import EventStatus, TicketStatus
from app.models.event import Event
from app.models.order import Order
from app.models.payments import RefundRequest
from app.models.ticket import Ticket

# "The day of the event" is a calendar day in Nigerian time (UTC+1, no daylight saving).
EVENT_TZ = timezone(timedelta(hours=1))


def _checkin_window(event: Event) -> tuple[datetime, datetime]:
    """Check-in opens at midnight of the event's day and closes at the end of that
    day, or at the event's end time if that is later."""
    day_start = event.starts_at.astimezone(EVENT_TZ).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return day_start, max(day_start + timedelta(days=1), event.ends_at)


def check_in_ticket(db: Session, event: Event, code: str) -> Ticket:
    """Mark a valid ticket of this event as used. A second scan is always rejected."""
    # Unpublishing hides an event from new buyers but does not invalidate
    # tickets already issued. Suspended and cancelled events remain blocked.
    if event.status not in (EventStatus.PUBLISHED, EventStatus.DRAFT):
        raise ConflictError("Check-in is unavailable for suspended or cancelled events")

    now = datetime.now(timezone.utc)
    opens_at, closes_at = _checkin_window(event)
    if not opens_at <= now <= closes_at:
        raise BadRequestError("Check-in is only open on the day of the event")

    # Serialize against refund creation/finalisation by locking the same
    # order row first. Refund services lock tier -> order; check-in only locks
    # order, so a refund and gate scan cannot both pass their checks in parallel.
    order_id = db.scalar(
        select(Order.id)
        .join(Ticket, Ticket.order_id == Order.id)
        .where(Ticket.code == code, Order.event_id == event.id)
        .with_for_update(of=Order)
    )
    if order_id is None:
        raise NotFoundError("Ticket not found for this event")

    refund_pending = db.scalar(
        select(RefundRequest.id)
        .where(
            RefundRequest.order_id == order_id,
            RefundRequest.status.in_(("pending", "approved", "processing")),
        )
        .limit(1)
    )
    if refund_pending is not None:
        raise ConflictError("This ticket has a refund in progress and cannot be checked in")

    # One conditional UPDATE still makes duplicate scans atomic after the
    # order-level serialisation against refunds.
    ticket_id = db.scalar(
        update(Ticket)
        .where(
            Ticket.code == code,
            Ticket.order_id == order_id,
            Ticket.status == TicketStatus.VALID,
        )
        .values(status=TicketStatus.USED, checked_in_at=now)
        .returning(Ticket.id)
        .execution_options(synchronize_session=False)
    )

    if ticket_id is None:
        # The code may have belonged to a ticket already scanned in another
        # transaction. Query by code for the precise current status.
        existing = db.scalar(
            select(Ticket).where(Ticket.code == code, Ticket.order_id == order_id)
        )
        if existing is not None and existing.status == TicketStatus.USED:
            raise ConflictError("This ticket has already been used")
        raise ConflictError("This ticket is no longer valid")

    db.commit()
    return db.get(Ticket, ticket_id)