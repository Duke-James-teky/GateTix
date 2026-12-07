"""Payment for orders, using Paystack in TEST MODE.

Two entry points exist:

* ``start_payment`` creates (or reuses) a Paystack checkout for a pending order.
* ``verify_payment`` asks Paystack for the authoritative state of a transaction
  before anything is fulfilled, and ``process_webhook`` does the same for signed
  provider notifications.

``pay_order`` is the development-only simulation. It refuses to run unless
``PAYMENT_MODE=simulated``, so a simulated success can never create a paid
order in Paystack mode.

Nothing in this module trusts the browser: the amount always comes from the
order row, and tickets are only issued after a verified successful payment.

Lock order everywhere is: tier, then order, then payment.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
)
from app.models.enums import EventStatus, OrderStatus, PaymentStatus, TicketStatus
from app.models.event import Event
from app.models.order import Order
from app.models.payments import (
    PaymentTransaction,
    PaymentWebhookEvent,
    RefundRequest,
)
from app.models.ticket import Ticket
from app.models.ticket_tier import TicketTier
from app.models.subscriptions import SubscriptionPayment
from app.models.user import User
from app.services import email_templates, notification_service, paystack_service
from app.services.promoter_service import record_commission_for_verified_payment
from app.services.ticket_service import issue_tickets


logger = logging.getLogger(__name__)

PAYSTACK = "paystack"
SIMULATED = "simulated"

OPEN_REFUND_STATUSES = ("pending", "approved", "processing")

FULFILLED = "fulfilled"
ALREADY_PAID = "already_paid"
RESERVATION_LOST = "reservation_lost"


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


def _lock_payment(db: Session, payment_id: int) -> PaymentTransaction | None:
    return db.scalar(
        select(PaymentTransaction)
        .where(PaymentTransaction.id == payment_id)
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


def live_payment(db: Session, order_id: int) -> PaymentTransaction | None:
    """Return the order's pending or successful payment, if there is one."""
    return db.scalar(
        select(PaymentTransaction)
        .where(
            PaymentTransaction.order_id == order_id,
            PaymentTransaction.status.in_(
                [PaymentStatus.PENDING.value, PaymentStatus.SUCCESSFUL.value]
            ),
        )
        .order_by(PaymentTransaction.id.desc())
    )


def find_successful_payment(
    db: Session, order_id: int
) -> PaymentTransaction | None:
    """Return the verified successful payment of an order, if any."""
    return db.scalar(
        select(PaymentTransaction)
        .where(
            PaymentTransaction.order_id == order_id,
            PaymentTransaction.status == PaymentStatus.SUCCESSFUL.value,
        )
        .order_by(PaymentTransaction.id.desc())
    )


def _checkout_payload(
    payment: PaymentTransaction,
    order: Order,
    public_key: str | None,
) -> dict:
    return {
        "order_id": order.id,
        "reference": payment.reference,
        "status": payment.status,
        "amount_minor": payment.amount_minor,
        "currency": payment.currency,
        "authorization_url": payment.authorization_url,
        "access_code": payment.access_code,
        "public_key": public_key,
    }


def _expire_order(db: Session, order: Order, tier: TicketTier) -> None:
    """Release an order whose reservation time is up."""
    order.status = OrderStatus.EXPIRED
    tier.reserved = max(0, tier.reserved - order.quantity)


def _check_payable(
    db: Session,
    order: Order,
    tier: TicketTier,
) -> Event:
    """Run the payment rules shared by every payment flow."""
    if order.status == OrderStatus.PAID:
        raise ConflictError("This order has already been paid")

    if order.status == OrderStatus.REFUNDED:
        raise ConflictError("This order has been refunded")

    if order.status == OrderStatus.EXPIRED:
        raise ConflictError("This reservation has expired. Please reserve again")

    if order.status != OrderStatus.PENDING:
        raise ConflictError("This order cannot be paid")

    expires_at = _ensure_utc(order.expires_at)

    if expires_at is None or expires_at <= _now():
        _expire_order(db, order, tier)
        db.commit()
        raise ConflictError("This reservation has expired. Please reserve again")

    event = db.get(Event, order.event_id)

    if event is None or event.status != EventStatus.PUBLISHED:
        raise ConflictError("This event is not currently on sale")

    if order.currency != event.currency:
        raise ConflictError("Order currency does not match the event currency")

    return event


def start_payment(db: Session, order: Order, buyer: User) -> dict:
    """Create or reuse a Paystack checkout for a pending paid order."""
    settings = get_settings()

    if settings.payment_mode == SIMULATED:
        raise BadRequestError(
            "Online payments are disabled in this environment. Use the "
            "simulated payment endpoint instead."
        )

    if order.attendee_id != buyer.id:
        raise ConflictError("You can only pay for your own orders")

    if order.total_minor <= 0:
        raise ConflictError("This order does not need a payment")

    if not paystack_service.is_configured():
        raise paystack_service.PaymentConfigurationError()

    # Lock the tier first, then the order, matching every other service.
    tier = _lock_tier(db, order.tier_id)
    order = _lock_order(db, order.id)

    if tier is None or order is None:
        raise ConflictError("This reservation is no longer available")

    _check_payable(db, order, tier)

    existing = live_payment(db, order.id)

    if existing is not None:
        if existing.status == PaymentStatus.SUCCESSFUL.value:
            db.commit()
            raise ConflictError("This order has already been paid")

        if existing.authorization_url:
            payload = _checkout_payload(
                existing, order, settings.paystack_public_key
            )
            db.commit()
            return payload

        # An earlier attempt never reached the provider: retire it.
        existing.status = PaymentStatus.FAILED.value
        existing.gateway_response = "Checkout was never created"
        db.flush()

    reference = f"GTX-{order.id}-{uuid4().hex[:20]}"

    payment = PaymentTransaction(
        order_id=order.id,
        provider=PAYSTACK,
        reference=reference,
        status=PaymentStatus.PENDING.value,
        amount_minor=order.buyer_total_minor,
        currency=order.currency,
    )
    db.add(payment)

    try:
        # Persist the intent before calling the provider so a crash still
        # leaves a traceable attempt behind.
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "A payment for this order is already in progress"
        ) from None

    db.refresh(payment)

    try:
        data = paystack_service.initialize_transaction(
            email=buyer.email,
            amount_minor=order.buyer_total_minor,
            currency=order.currency,
            reference=reference,
            callback_url=settings.payment_callback_url,
            metadata={"order_id": order.id, "event_id": order.event_id},
        )
    except AppError:
        _abandon_payment(db, payment.id, "Checkout could not be created")
        raise

    authorization_url = str(data.get("authorization_url") or "")

    if not authorization_url:
        _abandon_payment(db, payment.id, "Checkout could not be created")
        raise paystack_service.PaymentProviderError()

    locked = _lock_payment(db, payment.id)

    if locked is None:
        raise NotFoundError("Payment not found")

    locked.authorization_url = authorization_url[:512]
    locked.access_code = (str(data.get("access_code") or "")[:80] or None)
    db.commit()
    db.refresh(locked)

    return _checkout_payload(
        locked, _reload_order(db, order.id), settings.paystack_public_key
    )


def _abandon_payment(db: Session, payment_id: int, note: str) -> None:
    """Mark a pending payment as failed, keeping the attempt for audit."""
    payment = _lock_payment(db, payment_id)

    if payment is None or payment.status != PaymentStatus.PENDING.value:
        db.rollback()
        return

    payment.status = PaymentStatus.FAILED.value
    payment.gateway_response = note[:255]
    db.commit()


def order_payment_status(db: Session, order: Order) -> dict | None:
    """Return the latest payment of an order for the frontend to poll."""
    payment = db.scalar(
        select(PaymentTransaction)
        .where(PaymentTransaction.order_id == order.id)
        .order_by(PaymentTransaction.id.desc())
    )

    if payment is None:
        return None

    return _checkout_payload(payment, order, get_settings().paystack_public_key)


def _validate_with_provider(
    db: Session,
    payment: PaymentTransaction,
    data: dict,
) -> None:
    """Check the provider's answer against the order before fulfilment."""
    status = paystack_service.transaction_status(data)

    if status != PaymentStatus.SUCCESSFUL.value:
        payment.status = status
        payment.gateway_response = (
            str(data.get("gateway_response") or "")[:255] or None
        )
        db.commit()

        if status == PaymentStatus.FAILED.value:
            raise ConflictError("The payment failed. Please try again.")

        if status == PaymentStatus.ABANDONED.value:
            raise ConflictError("The payment was abandoned. Please try again.")

        raise ConflictError("The payment has not been completed yet")

    expected = paystack_service.to_provider_amount(
        payment.amount_minor, payment.currency
    )

    if str(data.get("reference") or "") != payment.reference:
        _flag_mismatch(db, payment, "Reference does not match")
        raise ConflictError(
            "The payment details do not match this order. Please contact support."
        )

    paid = data.get("amount")

    try:
        paid_amount = int(paid)
    except (TypeError, ValueError):
        paid_amount = -1

    if paid_amount != expected:
        _flag_mismatch(db, payment, "Amount does not match")
        raise ConflictError(
            "The paid amount does not match this order. Please contact support."
        )

    if str(data.get("currency") or "").upper() != payment.currency.upper():
        _flag_mismatch(db, payment, "Currency does not match")
        raise ConflictError(
            "The paid currency does not match this order. Please contact support."
        )


def _flag_mismatch(
    db: Session, payment: PaymentTransaction, note: str
) -> None:
    """Flag a payment that succeeded with details we cannot fulfil."""
    payment.status = PaymentStatus.FAILED.value
    payment.gateway_response = f"Provider mismatch: {note}"[:255]
    db.commit()
    logger.error(
        "Payment %s did not match its order (%s)", payment.reference, note
    )


def verify_payment(db: Session, order: Order, reference: str) -> Order:
    """Verify a checkout return with Paystack, then fulfil the order."""
    payment = db.scalar(
        select(PaymentTransaction).where(
            PaymentTransaction.reference == reference
        )
    )

    if payment is None or payment.order_id != order.id:
        raise NotFoundError("Payment not found for this order")

    if payment.provider != PAYSTACK:
        raise ConflictError("This payment was not made with Paystack")

    if payment.status == PaymentStatus.SUCCESSFUL.value:
        return _reload_order(db, order.id)

    data = paystack_service.verify_transaction(reference)
    _validate_with_provider(db, payment, data)

    result = fulfil_payment(db, payment)

    if result == RESERVATION_LOST:
        raise ConflictError(
            "The reservation expired before the payment was confirmed. "
            "A refund is being arranged."
        )

    return _reload_order(db, order.id)


def fulfil_payment(db: Session, payment: PaymentTransaction) -> str:
    """Turn a verified successful payment into tickets.

    Safe to call twice: a paid order is never paid again and tickets are never
    issued twice.
    """
    payment = _lock_payment(db, payment.id)

    if payment is None:
        raise NotFoundError("Payment not found")

    order_head = db.get(Order, payment.order_id)

    if order_head is None:
        raise NotFoundError("Order not found")

    tier = _lock_tier(db, order_head.tier_id)
    order = _lock_order(db, payment.order_id)

    if tier is None or order is None:
        raise NotFoundError("Order not found")

    now = _now()

    if order.status == OrderStatus.PAID:
        if payment.status != PaymentStatus.SUCCESSFUL.value:
            payment.status = PaymentStatus.SUCCESSFUL.value
            payment.verified_at = payment.verified_at or now
            payment.paid_at = payment.paid_at or now
        db.commit()
        return ALREADY_PAID

    event = db.get(Event, order.event_id)

    lost = order.status in (OrderStatus.EXPIRED, OrderStatus.REFUNDED)

    if order.status == OrderStatus.PENDING:
        expires_at = _ensure_utc(order.expires_at)

        if expires_at is None or expires_at <= now:
            lost = True
            _expire_order(db, order, tier)

    if lost or event is None or event.status != EventStatus.PUBLISHED:
        # The money arrived but the tickets cannot be issued: record the
        # payment honestly and ask an admin to refund it.
        payment.status = PaymentStatus.SUCCESSFUL.value
        payment.verified_at = now
        payment.paid_at = now
        payment.gateway_response = "Payment received without tickets"
        db.flush()

        _open_refund(
            db,
            order,
            payment,
            reason="Payment received after the reservation was lost",
        )

        buyer = db.get(User, order.attendee_id)
        event_title = event.title if event is not None else "the event"

        notification_service.notify(
            db,
            user_id=order.attendee_id,
            notification_type="payment.unfulfilled",
            title="Payment received but no tickets were issued",
            body=(
                f"We received {order.buyer_total_minor} {order.currency} (minor units) "
                f"for {event_title}, but the reservation had already expired. "
                "A refund is being arranged."
            ),
            resource_type="order",
            resource_id=order.id,
            email=email_templates.payment_unfulfilled(
                buyer.name if buyer is not None else "there",
                event_title,
                order.buyer_total_minor,
                order.currency,
            ),
        )

        db.commit()
        return RESERVATION_LOST

    if order.status != OrderStatus.PENDING:
        db.rollback()
        raise ConflictError("This order cannot be paid")

    if order.currency != event.currency:
        db.rollback()
        raise ConflictError("Order currency does not match the event currency")

    payment.status = PaymentStatus.SUCCESSFUL.value
    payment.verified_at = now
    payment.paid_at = now

    order.status = OrderStatus.PAID
    order.paid_at = now
    tier.reserved = max(0, tier.reserved - order.quantity)
    tier.sold += order.quantity

    db.flush()

    issue_tickets(db, order)
    record_commission_for_verified_payment(db, order)
    db.flush()

    tickets = db.scalars(
        select(Ticket).where(Ticket.order_id == order.id).order_by(Ticket.id)
    ).all()

    buyer = db.get(User, order.attendee_id)

    notification_service.notify(
        db,
        user_id=order.attendee_id,
        notification_type="payment.confirmed",
        title=f"Payment confirmed for {event.title}",
        body=(
            f"Your payment of {order.buyer_total_minor} {order.currency} (minor units) "
            f"was confirmed and {order.quantity} ticket(s) were issued."
        ),
        resource_type="order",
        resource_id=order.id,
        email=email_templates.payment_confirmed(
            buyer.name if buyer is not None else "there",
            event.title,
            order.quantity,
            order.buyer_total_minor,
            order.currency,
            [ticket.code for ticket in tickets],
        ),
    )

    db.commit()

    return FULFILLED


def _open_refund(
    db: Session,
    order: Order,
    payment: PaymentTransaction | None,
    *,
    reason: str,
) -> RefundRequest | None:
    """Open a pending refund request, tolerating an existing open one."""
    existing = db.scalar(
        select(RefundRequest.id).where(
            RefundRequest.order_id == order.id,
            RefundRequest.status.in_(OPEN_REFUND_STATUSES),
        )
    )

    if existing is not None:
        return None

    refund = RefundRequest(
        order_id=order.id,
        payment_id=payment.id if payment is not None else None,
        requested_by=order.attendee_id,
        reason=reason[:1000],
        status="pending",
        amount_minor=order.buyer_total_minor,
        currency=order.currency,
    )

    try:
        with db.begin_nested():
            db.add(refund)
            db.flush()
    except IntegrityError:
        logger.warning("A refund is already open for order %s", order.id)
        return None

    return refund


def pay_order(db: Session, order: Order) -> Order:
    """Simulate a payment. Development only (``PAYMENT_MODE=simulated``)."""
    if get_settings().payment_mode != SIMULATED:
        raise ConflictError(
            "Simulated payments are disabled. Use the Paystack checkout for "
            "this order."
        )

    tier = _lock_tier(db, order.tier_id)
    order = _lock_order(db, order.id)

    if tier is None or order is None:
        raise ConflictError("This reservation is no longer available")

    event = _check_payable(db, order, tier)

    now = _now()

    payment = PaymentTransaction(
        order_id=order.id,
        provider=SIMULATED,
        reference=f"SIM-{order.id}-{uuid4().hex.upper()}",
        status=PaymentStatus.SUCCESSFUL.value,
        amount_minor=order.buyer_total_minor,
        currency=order.currency,
        gateway_response="Simulated payment (development only)",
        verified_at=now,
        paid_at=now,
    )
    db.add(payment)

    order.status = OrderStatus.PAID
    order.paid_at = now
    tier.reserved = max(0, tier.reserved - order.quantity)
    tier.sold += order.quantity

    db.flush()
    issue_tickets(db, order)

    # A simulated payment deliberately creates no promoter commission: only a
    # verified provider payment may earn money.
    db.flush()

    tickets = db.scalars(
        select(Ticket).where(Ticket.order_id == order.id).order_by(Ticket.id)
    ).all()

    buyer = db.get(User, order.attendee_id)

    notification_service.notify(
        db,
        user_id=order.attendee_id,
        notification_type="payment.confirmed",
        title=f"Payment confirmed for {event.title}",
        body=(
            f"Your payment of {order.buyer_total_minor} {order.currency} (minor units) "
            f"was confirmed and {order.quantity} ticket(s) were issued."
        ),
        resource_type="order",
        resource_id=order.id,
        email=email_templates.payment_confirmed(
            buyer.name if buyer is not None else "there",
            event.title,
            order.quantity,
            order.buyer_total_minor,
            order.currency,
            [ticket.code for ticket in tickets],
        ),
    )

    db.commit()
    db.refresh(order, attribute_names=["tickets"])

    return order


def process_webhook(
    db: Session,
    raw_body: bytes,
    signature: str | None,
) -> dict:
    """Handle a Paystack webhook: verify, de-duplicate, then process."""
    if not paystack_service.verify_webhook_signature(raw_body, signature):
        raise UnauthorizedError("Invalid webhook signature")

    payload = paystack_service.parse_webhook_body(raw_body)

    event_type = str(payload.get("event") or "")

    if not event_type:
        raise BadRequestError("The webhook event type is missing")

    data = payload.get("data") or {}
    external_id = (
        f"{event_type}:{data.get('id') or data.get('reference') or 'unknown'}"
    )[:120]

    already_seen = db.scalar(
        select(PaymentWebhookEvent.id).where(
            PaymentWebhookEvent.provider == PAYSTACK,
            PaymentWebhookEvent.external_event_id == external_id,
        )
    )

    if already_seen is not None:
        return {"status": "duplicate", "result": "already_processed"}

    record = PaymentWebhookEvent(
        provider=PAYSTACK,
        external_event_id=external_id,
        event_type=event_type[:60],
        reference=(str(data.get("reference") or "")[:80] or None),
    )

    try:
        with db.begin_nested():
            db.add(record)
            db.flush()
    except IntegrityError:
        return {"status": "duplicate", "result": "already_processed"}

    try:
        if event_type == "charge.success":
            result = _handle_charge_success(db, data)
        elif event_type.startswith("refund."):
            result = _handle_refund_event(db, data)
        else:
            result = "ignored"

        db.commit()

        return {"status": "processed", "result": result}

    except paystack_service.PaymentProviderError:
        # A provider outage is temporary: let Paystack retry the delivery.
        db.rollback()
        logger.warning("Webhook %s will be retried by Paystack", external_id)
        raise

    except AppError as error:
        db.rollback()
        logger.warning(
            "Webhook %s could not be applied: %s", external_id, error.message
        )
        _quarantine(db, event_type, external_id, data)
        return {"status": "failed", "result": error.message}


def _quarantine(
    db: Session,
    event_type: str,
    external_id: str,
    data: dict,
) -> None:
    """Keep a record of a webhook we received but could not apply."""
    db.add(
        PaymentWebhookEvent(
            provider=PAYSTACK,
            external_event_id=external_id,
            event_type=event_type[:60],
            reference=(str(data.get("reference") or "")[:80] or None),
        )
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def _handle_charge_success(db: Session, data: dict) -> str:
    """Apply a successful charge after re-verifying it with Paystack."""
    reference = str(data.get("reference") or "")

    if not reference:
        return "missing_reference"

    payment = db.scalar(
        select(PaymentTransaction).where(
            PaymentTransaction.reference == reference
        )
    )

    if payment is None:
        # Subscription checkouts share the same signed Paystack webhook. They
        # are verified independently and activated through the subscription
        # service, so a closed browser tab cannot leave a paid plan pending.
        subscription_payment = db.scalar(
            select(SubscriptionPayment).where(
                SubscriptionPayment.reference == reference
            )
        )
        if subscription_payment is None:
            logger.warning("Webhook references an unknown payment")
            return "unknown_reference"

        if subscription_payment.status == "successful":
            return "already_processed"

        verified = paystack_service.verify_transaction(reference)
        from app.services.subscription_service import settle_payment

        settle_payment(db, subscription_payment, verified)
        return "subscription_activated"

    if payment.status == PaymentStatus.SUCCESSFUL.value:
        return "already_processed"

    verified = paystack_service.verify_transaction(reference)
    _validate_with_provider(db, payment, verified)

    return fulfil_payment(db, payment)


def _handle_refund_event(db: Session, data: dict) -> str:
    """Track the provider's refund status without touching inventory again."""
    provider_reference = str(data.get("id") or "")[:80]
    status = paystack_service.refund_status(data)

    refund = None

    if provider_reference:
        refund = db.scalar(
            select(RefundRequest).where(
                RefundRequest.provider_reference == provider_reference
            )
        )

    if refund is None:
        payment_reference = data.get("transaction_reference") or data.get(
            "reference"
        )

        if payment_reference:
            payment = db.scalar(
                select(PaymentTransaction).where(
                    PaymentTransaction.reference == str(payment_reference)
                )
            )

            if payment is not None:
                refund = db.scalar(
                    select(RefundRequest)
                    .where(
                        RefundRequest.order_id == payment.order_id,
                        RefundRequest.status.in_(OPEN_REFUND_STATUSES),
                    )
                    .order_by(RefundRequest.id.desc())
                )

    if refund is None:
        return "unknown_refund"

    if provider_reference:
        refund.provider_reference = provider_reference

    refund.provider_status = (str(data.get("status") or "")[:40] or None)

    if status == "successful":
        # A signed provider confirmation is the point at which tickets are
        # finally voided and inventory is released. Until then the open refund
        # record prevents check-in but leaves the order's inventory untouched.
        from app.services.refund_service import finalize_provider_refund

        finalize_provider_refund(db, refund.id)
    elif status == "failed" and refund.status != "successful":
        refund.status = "failed"
        refund.processed_at = _now()
    elif status == "processing" and refund.status not in {"successful", "failed"}:
        refund.status = "processing"

    db.flush()

    return f"refund_{status}"


def count_order_tickets(db: Session, order_id: int) -> int:
    """Return how many tickets an order has issued."""
    tickets = db.scalars(
        select(Ticket.id).where(
            Ticket.order_id == order_id,
            Ticket.status == TicketStatus.VALID,
        )
    ).all()

    return len(tickets)
