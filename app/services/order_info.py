"""Read-only helpers that attach event context to orders and tickets.

Orders and tickets store foreign keys, not event titles. These helpers make one
query per related table for a whole page and attach plain attributes that the
response schemas pick up, so a listing never runs a query per row.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.event import Event
from app.models.order import Order
from app.models.ticket import Ticket
from app.models.ticket_tier import TicketTier


def _lookups(db: Session, event_ids, tier_ids):
    events = (
        {event.id: event for event in db.scalars(select(Event).where(Event.id.in_(event_ids)))}
        if event_ids
        else {}
    )
    tiers = (
        {
            tier.id: tier
            for tier in db.scalars(select(TicketTier).where(TicketTier.id.in_(tier_ids)))
        }
        if tier_ids
        else {}
    )
    return events, tiers


def attach_order_event_info(db: Session, orders) -> None:
    """Attach event and tier details to a list of orders."""
    if not orders:
        return

    events, tiers = _lookups(
        db,
        {order.event_id for order in orders},
        {order.tier_id for order in orders},
    )

    for order in orders:
        event = events.get(order.event_id)
        tier = tiers.get(order.tier_id)
        order.event_title = event.title if event is not None else None
        order.event_starts_at = event.starts_at if event is not None else None
        order.event_venue = event.venue if event is not None else None
        order.event_city = event.city if event is not None else None
        order.tier_name = tier.name if tier is not None else None


def attach_ticket_event_info(db: Session, tickets) -> None:
    """Attach order, event and tier details to a list of tickets."""
    if not tickets:
        return

    order_ids = {ticket.order_id for ticket in tickets}
    orders = list(db.scalars(select(Order).where(Order.id.in_(order_ids))))
    events, tiers = _lookups(
        db,
        {order.event_id for order in orders},
        {order.tier_id for order in orders},
    )
    orders_by_id = {order.id: order for order in orders}

    for ticket in tickets:
        order = orders_by_id.get(ticket.order_id)
        event = events.get(order.event_id) if order is not None else None
        tier = tiers.get(order.tier_id) if order is not None else None

        ticket.event_id = event.id if event is not None else None
        ticket.event_title = event.title if event is not None else None
        ticket.event_starts_at = event.starts_at if event is not None else None
        ticket.event_ends_at = event.ends_at if event is not None else None
        ticket.event_venue = event.venue if event is not None else None
        ticket.event_city = event.city if event is not None else None
        ticket.event_poster_url = event.poster_url if event is not None else None
        ticket.event_instructions = event.instructions if event is not None else None
        ticket.tier_name = tier.name if tier is not None else None
