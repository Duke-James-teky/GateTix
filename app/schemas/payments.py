"""Payment and refund payloads."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaymentInitializeRead(BaseModel):
    """Everything the frontend needs to open the Paystack checkout."""

    order_id: int = Field(examples=[7])
    reference: str = Field(examples=["GTX-7-7f3c9a1b2d4e6f8a"])
    status: str = Field(examples=["pending"])
    amount_minor: int = Field(
        description="Amount in the currency's minor unit, calculated by the server.",
        examples=[500000],
    )
    currency: str = Field(examples=["NGN"])
    authorization_url: str | None = Field(
        description="Hosted Paystack checkout URL to redirect the buyer to.",
        examples=["https://checkout.paystack.com/abc123"],
    )
    access_code: str | None = Field(default=None, examples=["abc123"])
    public_key: str | None = Field(
        default=None,
        description="Paystack public key. Safe for the browser.",
    )


class PaymentVerifyRequest(BaseModel):
    """The reference Paystack sent back to the frontend."""

    model_config = ConfigDict(str_strip_whitespace=True)

    reference: str = Field(min_length=4, max_length=120)


class PaymentRead(BaseModel):
    """A payment attempt, without any provider secret."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    provider: str
    reference: str
    status: str
    amount_minor: int
    currency: str
    channel: str | None = None
    verified_at: datetime | None = None
    paid_at: datetime | None = None
    created_at: datetime


class RefundRequestCreate(BaseModel):
    """Ask an administrator to review a refund."""

    model_config = ConfigDict(str_strip_whitespace=True)

    order_id: int = Field(gt=0)
    reason: str = Field(min_length=5, max_length=1000)


class RefundDecision(BaseModel):
    """An administrator's decision on a refund request."""

    status: Literal["approved", "rejected"]


class RefundRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    payment_id: int | None = None
    requested_by: int
    reason: str
    status: str
    amount_minor: int
    currency: str
    provider_reference: str | None = None
    provider_status: str | None = None
    reviewed_by: int | None = None
    decided_at: datetime | None = None
    processed_at: datetime | None = None
    created_at: datetime


class WebhookResponse(BaseModel):
    """What the webhook endpoint answered.

    The answer never includes the event body or any provider secret.
    """

    status: str = Field(examples=["processed"])
    result: str | None = Field(default=None, examples=["fulfilled"])
