
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.models.event import Event
from app.models.ticket_tier import TicketTier
from app.schemas.ticket_tier import TierCreate, TierUpdate
from app.services.event_service import EDITABLE_STATUSES

NAME_CONSTRAINT = "uq_tier_name_per_event"


def _violated_constraint(error: IntegrityError) -> str | None:
    """Return the name of the database constraint that rejected the change."""
    diagnostics = getattr(error.orig, "diag", None)
    return getattr(diagnostics, "constraint_name", None)


def _ensure_event_editable(event: Event) -> None:
    if event.status not in EDITABLE_STATUSES:
        raise ConflictError(f"A {event.status} event cannot be changed")


def add_tier(db: Session, event: Event, data: TierCreate) -> TicketTier:
    """Add a ticket tier to a draft or published event."""

    locked_event = db.scalar(
        select(Event)
        .where(Event.id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked_event is None:
        raise NotFoundError("Event not found")

    _ensure_event_editable(locked_event)

    duplicate = db.scalar(
        select(TicketTier.id).where(
            TicketTier.event_id == locked_event.id,
            TicketTier.name == data.name,
        )
    )

    if duplicate is not None:
        raise ConflictError(
            f"A tier named '{data.name}' already exists for this event"
        )

    tier = TicketTier(
        event_id=locked_event.id,
        **data.model_dump(),
    )

    db.add(tier)

    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()

        if _violated_constraint(error) == NAME_CONSTRAINT:
            raise ConflictError(
                f"A tier named '{data.name}' already exists for this event"
            ) from None

        raise

    db.refresh(tier)
    return tier


def update_tier(
    db: Session,
    tier: TicketTier,
    data: TierUpdate,
) -> TicketTier:
    """Update a tier while protecting existing sales and reservations."""

    # Lock the event first, matching the reservation service lock order.
    locked_event = db.scalar(
        select(Event)
        .where(Event.id == tier.event_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked_event is None:
        raise NotFoundError("Event not found")

    _ensure_event_editable(locked_event)

    # Lock and reload the tier before validating its counters.
    locked_tier = db.scalar(
        select(TicketTier)
        .where(TicketTier.id == tier.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if locked_tier is None:
        raise NotFoundError("Ticket tier not found")

    updates = {
        field: value
        for field, value in data.model_dump(exclude_unset=True).items()
        if value is not None
    }

    if not updates:
        raise BadRequestError("No changes provided")

    # A price change is not allowed after tickets have been sold or reserved.
    new_price = updates.get("price_minor")

    if new_price is not None and new_price != locked_tier.price_minor:
        if locked_tier.sold > 0:
            raise ConflictError(
                "Price cannot change after tickets have been sold"
            )

        if locked_tier.reserved > 0:
            raise ConflictError(
                "Price cannot change while tickets are reserved"
            )

    # Capacity cannot be reduced below sold and reserved tickets.
    quantity = updates.get("quantity", locked_tier.quantity)
    committed = locked_tier.sold + locked_tier.reserved

    if quantity < committed:
        raise ConflictError(
            f"Quantity cannot be lower than the {committed} tickets "
            "already sold or held"
        )

    if updates.get("max_per_order", locked_tier.max_per_order) > quantity:
        raise BadRequestError(
            "max_per_order cannot be greater than quantity"
        )

    sales_start = updates.get("sales_start", locked_tier.sales_start)
    sales_end = updates.get("sales_end", locked_tier.sales_end)

    if sales_end <= sales_start:
        raise BadRequestError("sales_end must be after sales_start")

    new_name = updates.get("name")

    if new_name is not None and new_name != locked_tier.name:
        taken = db.scalar(
            select(TicketTier.id).where(
                TicketTier.event_id == locked_tier.event_id,
                TicketTier.name == new_name,
                TicketTier.id != locked_tier.id,
            )
        )

        if taken is not None:
            raise ConflictError(
                f"A tier named '{new_name}' already exists for this event"
            )

    for field, value in updates.items():
        setattr(locked_tier, field, value)

    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()

        if _violated_constraint(error) == NAME_CONSTRAINT:
            raise ConflictError(
                "A tier with that name already exists for this event"
            ) from None

        raise

    db.refresh(locked_tier)
    return locked_tier
