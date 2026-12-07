
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import OrderStatus
from app.schemas.payments import PaymentInitializeRead
from app.schemas.ticket import TicketRead


class OrderCreate(BaseModel):
    tier_id: int = Field(gt=0)
    quantity: int = Field(gt=0)
    referral_code: str | None = Field(
        default=None, min_length=4, max_length=40, pattern=r"^[A-Za-z0-9_-]+$"
    )
    registration_answers: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=50,
        description="One custom registration response per ticket.",
    )


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    attendee_id: int
    tier_id: int
    quantity: int
    total_minor: int
    service_fee_minor: int = 0
    processing_fee_minor: int = 0
    buyer_total_minor: int = 0
    currency: str
    status: OrderStatus
    expires_at: datetime | None = None
    paid_at: datetime | None = None
    created_at: datetime
    event_id: int | None = None
    event_title: str | None = None
    event_starts_at: datetime | None = None
    event_venue: str | None = None
    event_city: str | None = None
    tier_name: str | None = None


class OrderWithTickets(OrderRead):
    tickets: list[TicketRead] = Field(default_factory=list)


class OrderDetail(OrderWithTickets):
    """An order with its tickets and its latest payment attempt."""

    payment: PaymentInitializeRead | None = None
