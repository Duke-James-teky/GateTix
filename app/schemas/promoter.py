from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ApplicationStatus


class PromoterApplicationCreate(BaseModel):
    """Schema for submitting a promoter application."""

    model_config = ConfigDict(str_strip_whitespace=True)


class PromoterApplicationRead(BaseModel):
    """Schema for returning promoter application details."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    status: ApplicationStatus
    reviewed_by: int | None = None
    created_at: datetime
    reviewed_at: datetime | None = None


class PromoterApplicationDecision(BaseModel):
    """Schema for admin approval or rejection."""

    status: ApplicationStatus = Field(
        description="Approve or reject the promoter application"
    )


class PromoterLinkCreate(BaseModel):
    """Create an event-specific referral link for an approved promoter."""

    model_config = ConfigDict(str_strip_whitespace=True)

    promoter_id: int = Field(gt=0)
    commission_bps: int = Field(default=0, ge=0, le=10000)
    code: str | None = Field(default=None, min_length=4, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")


class PromoterLinkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    promoter_id: int
    code: str
    commission_bps: int
    is_active: bool
    created_at: datetime


class PromoterLinkDeactivate(BaseModel):
    is_active: bool = False


class CommissionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    promoter_id: int
    event_id: int
    order_id: int
    amount_minor: int
    currency: str
    commission_bps: int
    status: str
    paid_at: datetime | None = None
    created_at: datetime


class PromoterStatusRead(BaseModel):
    """The caller's own GateTix Agents standing."""

    is_approved: bool = Field(examples=[True])
    status: str | None = Field(
        default=None,
        description="Status of the latest application, or null if none exists.",
        examples=["approved"],
    )
    application_id: int | None = None
    reviewed_at: datetime | None = None
    active_links: int = Field(default=0, examples=[2])
    attributed_orders: int = Field(
        default=0,
        description="Orders attributed to this promoter across all events.",
        examples=[12],
    )


class AttributedOrderRead(BaseModel):
    """An order that a promoter's referral code brought in."""

    order_id: int
    event_id: int
    event_title: str
    link_id: int
    referral_code: str
    quantity: int
    total_minor: int
    currency: str
    order_status: str = Field(examples=["paid"])
    commission_amount_minor: int = Field(default=0, examples=[5000])
    commission_status: str | None = Field(default=None, examples=["pending"])
    attributed_at: datetime


class PromoterLinkPerformanceRead(BaseModel):
    """How one referral link performed on an event."""

    link_id: int
    code: str
    promoter_id: int
    promoter_name: str
    is_active: bool
    commission_bps: int
    attributed_orders: int
    paid_orders: int
    refunded_orders: int
    revenue_minor: int
    commission_minor: int
    reversed_commission_minor: int


class EventPromoterPerformanceRead(BaseModel):
    """Referral performance for one event, with a per-link breakdown."""

    event_id: int
    currency: str
    total_attributed_orders: int
    total_paid_orders: int
    total_revenue_minor: int
    total_commission_minor: int
    total_reversed_commission_minor: int
    links: list[PromoterLinkPerformanceRead] = Field(default_factory=list)


class ApprovedPromoterRead(BaseModel):
    """Minimal identity data organisers need to assign an approved promoter."""

    user_id: int
    name: str
