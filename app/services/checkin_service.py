from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, select, update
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

    # Challenge 3: one statement checks and changes the ticket together. Only a ticket
    # that is still 'valid' can match, so two scanners can never both succeed.
    open_refund = exists(
        select(RefundRequest.id).where(
            RefundRequest.order_id == Ticket.order_id,
            RefundRequest.status.in_(("pending", "approved", "processing")),
        )
    )
    ticket_id = db.scalar(
        update(Ticket)
        .where(
            Ticket.code == code,
            Ticket.status == TicketStatus.VALID,
            Ticket.order_id.in_(select(Order.id).where(Order.event_id == event.id)),
            ~open_refund,
        )
        .values(status=TicketStatus.USED, checked_in_at=now)
        .returning(Ticket.id)
        .execution_options(synchronize_session=False)
    )

    if ticket_id is None:
        # Nothing was changed. Work out why, so the gate staff get a clear answer.
        existing = db.scalar(
            select(Ticket)
            .join(Order, Ticket.order_id == Order.id)
            .where(Ticket.code == code, Order.event_id == event.id)
        )
        if existing is None:
            raise NotFoundError("Ticket not found for this event")
        if existing.status == TicketStatus.USED:
            raise ConflictError("This ticket has already been used")
        refund_pending = db.scalar(
            select(RefundRequest.id).where(
                RefundRequest.order_id == existing.order_id,
                RefundRequest.status.in_(("pending", "approved", "processing")),
            ).limit(1)
        )
        if refund_pending is not None:
            raise ConflictError("This ticket has a refund in progress and cannot be checked in")
        raise ConflictError("This ticket is no longer valid")

    db.commit()
    return db.get(Ticket, ticket_id)