"""Refunds: instant self-service refunds and admin-reviewed refund requests.

A local status change is never treated as proof that money moved. When an order
was paid through Paystack, the refund is only marked successful when Paystack
accepted it and reported it as processed; a pending provider refund stays
``processing`` until a signed webhook confirms it.

Lock order: tiers in id order, then the event, then orders, then refund rows.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.models.enums import EventStatus, OrderStatus, TicketStatus
from app.models.event import Event
from app.models.order import Order
from app.models.payments import PaymentTransaction, RefundRequest
from app.models.ticket import Ticket
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.schemas.payments import RefundDecision, RefundRequestCreate
from app.services import email_templates, notification_service, paystack_service
from app.services.audit_service import record_admin_action
from app.services.payment_service import find_successful_payment
from app.services.promoter_service import reverse_commission_for_refund
from app.utils.pagination import PageParams, paginate


REFUND_CUTOFF = timedelta(hours=48)
CANCELLABLE_STATUSES = {EventStatus.DRAFT, EventStatus.PUBLISHED}
OPEN_REFUND_STATUSES = ("pending", "approved", "processing")
PAYSTACK = "paystack"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _lock_tier(db: Session, tier_id: int) -> TicketTier | None:
    return db.scalar(
        select(TicketTier)
        .where(TicketTier.id == tier_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _lock_order(db: Session, order_id: int) -> Order | None:
    return db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _lock_refund(db: Session, refund_id: int) -> RefundRequest | None:
    return db.scalar(
        select(RefundRequest)
        .where(RefundRequest.id == refund_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _reload_order(db: Session, order_id: int) -> Order:
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .execution_options(populate_existing=True)
    )

    if order is None:
        raise NotFoundError("Order not found")

    return order


def _reload_refund(db: Session, refund_id: int) -> RefundRequest:
    refund = db.scalar(
        select(RefundRequest)
        .where(RefundRequest.id == refund_id)
        .execution_options(populate_existing=True)
    )

    if refund is None:
        raise NotFoundError("Refund not found")

    return refund


def _refund_paid_order(db: Session, order: Order, tier: TicketTier) -> None:
    """Mark a paid order refunded, void its tickets and free the seats."""
    order.status = OrderStatus.REFUNDED
    tier.sold = max(0, tier.sold - order.quantity)
    reverse_commission_for_refund(db, order.id)
    db.execute(
        update(Ticket)
        .where(
            Ticket.order_id == order.id,
            Ticket.status == TicketStatus.VALID,
        )
        .values(status=TicketStatus.REFUNDED)
    )


def _check_refundable(db: Session, order: Order, tier: TicketTier) -> Event:
    """Run the refund rules and return the order's event."""
    if order.status == OrderStatus.REFUNDED:
        raise ConflictError("This order has already been refunded")

    if order.status != OrderStatus.PAID:
        raise ConflictError("Only paid orders can be refunded")

    event = db.get(Event, order.event_id)

    if event is None:
        raise NotFoundError("Event not found")

    starts_at = _ensure_utc(event.starts_at) or _now()

    if starts_at - _now() < REFUND_CUTOFF:
        raise BadRequestError("Refunds close 48 hours before the event starts")

    used = db.scalar(
        select(func.count())
        .select_from(Ticket)
        .where(
            Ticket.order_id == order.id,
            Ticket.status == TicketStatus.USED,
        )
    )

    if used:
        raise ConflictError("Tickets from this order have already been used")

    return event


def _open_refund_exists(db: Session, order_id: int) -> bool:
    existing = db.scalar(
        select(RefundRequest.id).where(
            RefundRequest.order_id == order_id,
            RefundRequest.status.in_(OPEN_REFUND_STATUSES),
        )
    )

    return existing is not None


def _create_refund_row(
    db: Session,
    order: Order,
    *,
    requested_by: int,
    reason: str,
    status: str,
    payment: PaymentTransaction | None = None,
) -> RefundRequest:
    """Insert one refund row, relying on the open-refund unique index."""
    refund = RefundRequest(
        order_id=order.id,
        payment_id=payment.id if payment is not None else None,
        requested_by=requested_by,
        reason=reason[:1000],
        status=status,
        amount_minor=order.buyer_total_minor,
        currency=order.currency,
        processed_at=(_now() if status in ("successful", "failed") else None),
    )

    try:
        with db.begin_nested():
            db.add(refund)
            db.flush()
    except IntegrityError:
        raise ConflictError(
            "A refund for this order is already in progress"
        ) from None

    return refund


def _start_refund(
    db: Session,
    order: Order,
    *,
    requested_by: int,
    reason: str,
) -> RefundRequest:
    """Lock, validate and open a refund for a paid order."""
    tier = _lock_tier(db, order.tier_id)
    order = _lock_order(db, order.id)

    if tier is None or order is None:
        raise NotFoundError("Order not found")

    _check_refundable(db, order, tier)

    if _open_refund_exists(db, order.id):
        raise ConflictError("A refund for this order is already in progress")

    payment = find_successful_payment(db, order.id)

    refund = _create_refund_row(
        db,
        order,
        requested_by=requested_by,
        reason=reason,
        status="processing",
        payment=payment,
    )

    db.commit()
    db.refresh(refund)

    return refund


def _provider_refund(db: Session, refund: RefundRequest) -> tuple[RefundRequest, str]:
    """Ask the provider to refund the payment behind a refund row.

    Returns the refund and the provider's mapped status. Payments made in the
    simulated development flow have no provider, so nothing is called.
    """
    payment = (
        db.get(PaymentTransaction, refund.payment_id)
        if refund.payment_id is not None
        else None
    )

    if payment is None or payment.provider != PAYSTACK:
        refund = _lock_refund(db, refund.id)

        if refund is None:
            raise NotFoundError("Refund not found")

        refund.provider_status = "not_required"
        db.commit()

        return refund, "successful"

    if not paystack_service.is_configured():
        raise paystack_service.PaymentConfigurationError()

    data = paystack_service.refund_transaction(
        payment.reference,
        amount_minor=refund.amount_minor or None,
        currency=refund.currency,
    )

    refund = _lock_refund(db, refund.id)

    if refund is None:
        raise NotFoundError("Refund not found")

    provider_reference = str(data.get("id") or data.get("reference") or "")
    refund.provider_reference = provider_reference[:80] or None
    refund.provider_status = str(data.get("status") or "")[:40] or None

    status = paystack_service.refund_status(data)
    db.commit()

    return _reload_refund(db, refund.id), status


def _apply_refund(
    db: Session,
    refund: RefundRequest,
    *,
    final_status: str,
) -> RefundRequest:
    """Apply a refund locally once the provider has accepted it."""
    refund = _lock_refund(db, refund.id)

    if refund is None:
        raise NotFoundError("Refund not found")

    order_head = db.get(Order, refund.order_id)

    if order_head is None:
        raise NotFoundError("Order not found")

    tier = _lock_tier(db, order_head.tier_id)
    order = _lock_order(db, refund.order_id)

    if tier is None or order is None:
        raise NotFoundError("Order not found")

    if order.status in {OrderStatus.REFUNDED, OrderStatus.EXPIRED}:
        # Event cancellation or a previously expired/unfulfilled order may
        # already have no usable admission to invalidate. Record the provider's
        # confirmed refund without changing ticket inventory again.
        refund.status = final_status
        refund.processed_at = _now()
        db.commit()
        return _reload_refund(db, refund.id)

    # Eligibility was checked when the request was created. Provider
    # processing can cross the 48-hour cutoff, so do not re-run that time
    # window after the provider has confirmed the refund. Open refunds block
    # check-in while awaiting this final confirmation.
    if order.status != OrderStatus.PAID:
        raise ConflictError("This order is no longer eligible for refund finalisation")

    used_tickets = db.scalar(
        select(func.count())
        .select_from(Ticket)
        .where(
            Ticket.order_id == order.id,
            Ticket.status == TicketStatus.USED,
        )
    ) or 0
    if used_tickets:
        raise ConflictError("A ticket was checked in while the refund was processing")

    _refund_paid_order(db, order, tier)

    refund.status = final_status
    refund.processed_at = _now()
    db.flush()

    buyer = db.get(User, order.attendee_id)
    event = db.get(Event, order.event_id)

    notification_service.notify(
        db,
        user_id=order.attendee_id,
        notification_type="refund.updated",
        title="Your refund has been processed",
        body=(
            f"Your refund of {refund.amount_minor} {refund.currency} (minor "
            "units) has been processed and your tickets are no longer valid."
        ),
        resource_type="order",
        resource_id=order.id,
        email=email_templates.refund_update(
            buyer.name if buyer is not None else "there",
            event.title if event is not None else "your event",
            refund.amount_minor,
            refund.currency,
            refund.status,
        ),
    )

    db.commit()

    # A cancelled event must never generate fresh waitlist offers.
    if event is not None and event.status != EventStatus.CANCELLED:
        _promote_waitlist(db, order.tier_id)

    return _reload_refund(db, refund.id)


def finalize_provider_refund(db: Session, refund_id: int) -> RefundRequest:
    """Finalise local order/ticket state after a signed success webhook."""
    refund = _lock_refund(db, refund_id)
    if refund is None:
        raise NotFoundError("Refund not found")
    if refund.status == "successful":
        return _reload_refund(db, refund.id)
    if refund.status not in {"approved", "processing", "failed"}:
        raise ConflictError("This refund has not been submitted to the provider")
    return _apply_refund(db, refund, final_status="successful")


def _promote_waitlist(db: Session, tier_id: int) -> None:
    """Offer released tickets to the waitlist, without holding inventory."""
    from app.services.waitlist_service import promote_waiters

    try:
        promote_waiters(db, tier_id)
    except AppError:
        pass


def refund_order(db: Session, order: Order) -> Order:
    """Refund a paid order immediately, up to 48 hours before the event."""
    refund = _start_refund(
        db,
        order,
        requested_by=order.attendee_id,
        reason="Refund requested by the ticket holder",
    )

    try:
        refund, provider_status = _provider_refund(db, refund)
    except AppError:
        # A timeout or provider error may happen after the provider accepted
        # the request. Keep the refund open so a retry cannot issue a second
        # refund; reconcile it with the provider webhook/reference instead.
        locked = _lock_refund(db, refund.id)

        if locked is not None:
            locked.status = "processing"
            locked.provider_status = "submission_status_unknown"
            db.commit()

        raise

    if provider_status == "failed":
        refund = _lock_refund(db, refund.id)

        if refund is not None:
            refund.status = "failed"
            refund.processed_at = _now()
            db.commit()

        raise ConflictError("The payment provider rejected the refund")

    if provider_status == "processing":
        locked = _lock_refund(db, refund.id)
        if locked is not None:
            locked.status = "processing"
            db.commit()
        # The order and tickets remain unchanged until a successful webhook.
        return _reload_order(db, order.id)

    _apply_refund(db, refund, final_status="successful")

    return _reload_order(db, order.id)


def request_refund(
    db: Session, buyer: User, data: RefundRequestCreate
) -> RefundRequest:
    """Open a refund request that an administrator reviews."""
    order = db.get(Order, data.order_id)

    if order is None:
        raise NotFoundError("Order not found")

    if order.attendee_id != buyer.id:
        raise ForbiddenError("You can only request a refund for your own orders")

    tier = _lock_tier(db, order.tier_id)
    order = _lock_order(db, order.id)

    if tier is None or order is None:
        raise NotFoundError("Order not found")

    _check_refundable(db, order, tier)

    if _open_refund_exists(db, order.id):
        raise ConflictError("A refund for this order is already in progress")

    payment = find_successful_payment(db, order.id)

    refund = _create_refund_row(
        db,
        order,
        requested_by=buyer.id,
        reason=data.reason,
        status="pending",
        payment=payment,
    )

    notification_service.notify(
        db,
        user_id=buyer.id,
        notification_type="refund.requested",
        title="Your refund request was received",
        body=(
            "An administrator will review your refund request. You will get "
            "another notification when it has been decided."
        ),
        resource_type="order",
        resource_id=order.id,
    )

    db.commit()
    db.refresh(refund)

    return refund


def list_my_refund_requests(
    db: Session, buyer: User, params: PageParams
) -> dict:
    """List the buyer's own refund requests, newest first."""
    query = (
        select(RefundRequest)
        .where(RefundRequest.requested_by == buyer.id)
        .order_by(RefundRequest.id.desc())
    )

    return paginate(db, query, params)


def get_refund_request(
    db: Session, user: User, refund_id: int
) -> RefundRequest:
    """Return a refund to its requester or to an administrator."""
    refund = db.get(RefundRequest, refund_id)

    if refund is None:
        raise NotFoundError("Refund not found")

    if refund.requested_by != user.id and user.role != "admin":
        raise ForbiddenError("You can only view your own refund requests")

    return refund


def list_all_refund_requests(
    db: Session,
    params: PageParams,
    status: str | None = None,
) -> dict:
    """List every refund request for administrative review."""
    query = select(RefundRequest)

    if status is not None:
        query = query.where(RefundRequest.status == status)

    query = query.order_by(RefundRequest.id.desc())

    return paginate(db, query, params)


def decide_refund_request(
    db: Session,
    refund_id: int,
    admin: User,
    decision: RefundDecision,
) -> RefundRequest:
    """Approve (and execute) or reject a pending refund request."""
    refund = _lock_refund(db, refund_id)

    if refund is None:
        raise NotFoundError("Refund not found")

    if refund.status != "pending":
        raise ConflictError("This refund request has already been decided")

    refund.reviewed_by = admin.id
    refund.decided_at = _now()

    if decision.status == "rejected":
        refund.status = "rejected"
        record_admin_action(
            db,
            actor_id=admin.id,
            action="refund.rejected",
            target_type="refund_request",
            target_id=refund.id,
            details={
                "order_id": refund.order_id,
                "status": "rejected",
                "amount_minor": refund.amount_minor,
                "currency": refund.currency,
            },
        )
        db.flush()

        buyer = db.get(User, refund.requested_by)

        notification_service.notify(
            db,
            user_id=refund.requested_by,
            notification_type="refund.rejected",
            title="Your refund request was not approved",
            body="An administrator reviewed your refund request and did not approve it.",
            resource_type="order",
            resource_id=refund.order_id,
            email=email_templates.refund_update(
                buyer.name if buyer is not None else "there",
                "your event",
                refund.amount_minor,
                refund.currency,
                "not approved",
            ),
        )

        db.commit()

        return _reload_refund(db, refund.id)

    refund.status = "approved"
    record_admin_action(
        db,
        actor_id=admin.id,
        action="refund.approved",
        target_type="refund_request",
        target_id=refund.id,
        details={
            "order_id": refund.order_id,
            "status": "approved",
            "amount_minor": refund.amount_minor,
            "currency": refund.currency,
        },
    )
    db.commit()

    try:
        refund, provider_status = _provider_refund(db, refund)
    except AppError:
        locked = _lock_refund(db, refund.id)
        if locked is not None:
            locked.status = "processing"
            locked.provider_status = "submission_status_unknown"
            db.commit()
        raise

    if provider_status == "failed":
        locked = _lock_refund(db, refund.id)

        if locked is not None:
            locked.status = "failed"
            locked.processed_at = _now()
            db.commit()

        raise ConflictError("The payment provider rejected the refund")

    if provider_status == "processing":
        locked = _lock_refund(db, refund.id)
        if locked is not None:
            locked.status = "processing"
            db.commit()
        return _reload_refund(db, refund.id)

    try:
        return _apply_refund(db, refund, final_status="successful")
    except AppError:
        # The provider accepted the refund but the order could no longer be
        # refunded locally (for example a ticket was scanned meanwhile).
        locked = _lock_refund(db, refund.id)

        if locked is not None:
            locked.status = "failed"
            locked.processed_at = _now()
            db.commit()

        raise


def cancel_event(db: Session, event: Event) -> Event:
    """Cancel an event, refund paid orders and release unpaid reservations."""
    event_id = event.id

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

    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if event.status == EventStatus.CANCELLED:
        raise ConflictError("This event is already cancelled")

    if event.status not in CANCELLABLE_STATUSES:
        raise ConflictError(f"A {event.status} event cannot be cancelled")

    orders = db.scalars(
        select(Order)
        .where(
            Order.event_id == event_id,
            Order.status.in_([OrderStatus.PENDING, OrderStatus.PAID]),
        )
        .order_by(Order.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    refund_ids: list[int] = []

    for order in orders:
        tier = tiers[order.tier_id]

        if order.status == OrderStatus.PENDING:
            order.status = OrderStatus.EXPIRED
            tier.reserved = max(0, tier.reserved - order.quantity)
            continue

        # Do not mark paid orders refunded or release sold inventory until a
        # provider confirms the money was returned. The cancelled event itself
        # blocks check-in immediately; the refund row blocks any duplicate
        # check-in/retry while Paystack is processing the refund.
        payment = find_successful_payment(db, order.id)
        existing_refund = db.scalar(
            select(RefundRequest)
            .where(
                RefundRequest.order_id == order.id,
                RefundRequest.status.in_(OPEN_REFUND_STATUSES),
            )
            .order_by(RefundRequest.id.desc())
            .with_for_update()
        )

        if existing_refund is not None:
            refund = existing_refund
            refund.reason = "Event cancelled by the organiser"
            if refund.payment_id is None and payment is not None:
                refund.payment_id = payment.id
            # A previously pending or approved request has not necessarily
            # reached the provider yet. Event cancellation makes it urgent,
            # so submit it once. An already-processing request is left alone
            # to avoid issuing a duplicate provider refund.
            if refund.status in {"pending", "approved"}:
                refund.status = "processing"
                refund_ids.append(refund.id)
            continue

        refund = _create_refund_row(
            db,
            order,
            requested_by=event.organiser_id,
            reason="Event cancelled by the organiser",
            status="processing",
            payment=payment,
        )
        refund_ids.append(refund.id)

    event.status = EventStatus.CANCELLED
    db.flush()

    for order in orders:
        buyer = db.get(User, order.attendee_id)

        notification_service.notify(
            db,
            user_id=order.attendee_id,
            notification_type="event.cancelled",
            title=f"{event.title} has been cancelled",
            body=(
                "The organiser cancelled this event. Paid orders are being "
                "refunded and unpaid reservations have been released."
            ),
            resource_type="event",
            resource_id=event.id,
            email=email_templates.event_cancelled(
                buyer.name if buyer is not None else "there",
                event.title,
                order.status == OrderStatus.REFUNDED,
            ),
        )

    db.commit()

    # Provider refunds are attempted after the database change, so a provider
    # outage can never undo the cancellation itself.
    for refund_id in refund_ids:
        _execute_provider_refund(db, refund_id)

    # Event cancellation closes sales permanently; do not promote waitlisted buyers.
    return event


def _execute_provider_refund(db: Session, refund_id: int) -> None:
    """Attempt one provider refund and record exactly what the provider said."""
    refund = _reload_refund(db, refund_id)

    try:
        refund, status = _provider_refund(db, refund)
    except AppError:
        # A timeout may occur after the provider accepted the refund. Keep it
        # open for webhook/manual reconciliation; never claim it failed or
        # issue another refund automatically.
        locked = _lock_refund(db, refund_id)

        if locked is not None:
            locked.status = "processing"
            locked.provider_status = "submission_status_unknown"
            db.commit()

        return

    if status == "successful":
        try:
            _apply_refund(db, refund, final_status="successful")
        except AppError:
            # The provider has returned the money but local fulfilment needs
            # operator reconciliation. Do not mark a successful payment as
            # a failed refund; retain an open processing state and audit data.
            locked = _lock_refund(db, refund.id)
            if locked is not None:
                locked.status = "processing"
                locked.provider_status = "processed_reconciliation_required"
                db.commit()
        return

    locked = _lock_refund(db, refund.id)
    if locked is None:
        return

    if status == "failed":
        locked.status = "failed"
        locked.processed_at = _now()
    else:
        locked.status = "processing"
    db.commit()
