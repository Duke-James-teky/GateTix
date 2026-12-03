"""Payment, refund and payment-webhook records.

Every amount is an integer in the currency's minor unit (kobo for NGN), exactly
like the rest of the platform. Nothing here stores floating point money.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class PaymentTransaction(Base):
    """One attempt to pay for an order with an external provider."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_payment_amount_positive"),
        CheckConstraint("length(currency) = 3", name="ck_payment_currency_length"),
        CheckConstraint(
            "status IN ('pending','successful','failed','abandoned')",
            name="ck_payment_status",
        ),
        UniqueConstraint("reference", name="uq_payment_reference"),
        # An order may retry a failed payment, but it can only ever have one
        # live payment (pending or successful) at a time.
        Index(
            "uq_payment_live_order",
            "order_id",
            unique=True,
            postgresql_where=text("status IN ('pending','successful')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )

    provider: Mapped[str] = mapped_column(
        String(20), default="paystack", server_default="paystack"
    )

    # The reference GateTix generates and gives to the provider.
    reference: Mapped[str] = mapped_column(String(80))

    # Values returned by the provider when the checkout is created.
    access_code: Mapped[str | None] = mapped_column(String(80))
    authorization_url: Mapped[str | None] = mapped_column(String(512))

    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )

    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))

    channel: Mapped[str | None] = mapped_column(String(40))
    gateway_response: Mapped[str | None] = mapped_column(String(255))

    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RefundRequest(Base):
    """One refund: requested by a buyer (or an event cancellation), reviewed by an admin."""

    __tablename__ = "refund_requests"
    __table_args__ = (
        CheckConstraint("amount_minor >= 0", name="ck_refund_request_amount"),
        CheckConstraint(
            "length(currency) = 3", name="ck_refund_request_currency_length"
        ),
        CheckConstraint(
            "status IN ('pending','approved','rejected','processing','successful','failed')",
            name="ck_refund_request_status",
        ),
        # Only one refund can be open for an order at a time.
        Index(
            "uq_refund_request_open_order",
            "order_id",
            unique=True,
            postgresql_where=text(
                "status IN ('pending','approved','processing')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )

    payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL")
    )

    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    reason: Mapped[str] = mapped_column(Text, default="", server_default="")

    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )

    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))

    # The provider's own refund reference and status. Kept separate from our
    # status so a local update is never mistaken for a provider confirmation.
    provider_reference: Mapped[str | None] = mapped_column(String(80))
    provider_status: Mapped[str | None] = mapped_column(String(40))

    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PaymentWebhookEvent(Base):
    """A provider webhook that has already been handled, for idempotency."""

    __tablename__ = "payment_webhook_events"
    __table_args__ = (
        UniqueConstraint(
            "provider", "external_event_id", name="uq_payment_webhook_event"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    provider: Mapped[str] = mapped_column(String(20), default="paystack")
    external_event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(60))
    reference: Mapped[str | None] = mapped_column(String(80))

    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
