
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.enums import OrderStatus, enum_column_type

if TYPE_CHECKING:
    from app.models.ticket import Ticket


class Order(Base):
    __tablename__ = "orders"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_order_quantity_positive",
        ),
        CheckConstraint(
            "total_minor >= 0",
            name="ck_order_total_not_negative",
        ),
        CheckConstraint(
            "service_fee_minor >= 0 AND processing_fee_minor >= 0",
            name="ck_order_fees_not_negative",
        ),
        CheckConstraint(
            "buyer_total_minor >= total_minor",
            name="ck_order_buyer_total_covers_subtotal",
        ),
        CheckConstraint(
            "length(currency) = 3",
            name="ck_order_currency_length",
        ),
        CheckConstraint(
            "status <> 'pending' OR expires_at IS NOT NULL",
            name="ck_order_pending_has_expiry",
        ),
        Index(
            "uq_one_pending_order_per_attendee_event",
            "attendee_id",
            "event_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_orders_pending_expiry",
            "expires_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    attendee_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        index=True,
    )

    tier_id: Mapped[int] = mapped_column(
        ForeignKey("ticket_tiers.id"),
        index=True,
    )

    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id"),
        index=True,
    )

    quantity: Mapped[int]

    registration_answers: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )

    # Total stored in the minor unit of the order's currency.
    total_minor: Mapped[int] = mapped_column(BigInteger)

    # Checkout amounts are snapshots: subtotal remains the event's ticket
    # revenue; fee fields explain the buyer's final charge.
    service_fee_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    processing_fee_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    buyer_total_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )

    # Currency snapshot: it must remain unchanged for this order.
    currency: Mapped[str] = mapped_column(
        String(3),
        default="NGN",
        server_default="NGN",
        nullable=False,
    )

    status: Mapped[OrderStatus] = mapped_column(
        enum_column_type(OrderStatus, "order_status"),
        default=OrderStatus.PENDING,
        server_default=OrderStatus.PENDING.value,
        nullable=False,
    )

    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Set only when a verified payment has been fulfilled.
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    tickets: Mapped[list["Ticket"]] = relationship(
        back_populates="order",
        order_by="Ticket.id",
    )
