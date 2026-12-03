
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.ticket_tier import TierReport, TierRead
from app.models.enums import EventStatus, OrderStatus, TicketStatus
from app.utils.currency import CurrencyError, get_currency


def validate_currency_code(value: str) -> str:
    try:
        return get_currency(value).code
    except CurrencyError:
        raise ValueError(f"Unsupported currency: {value}") from None


class EventCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=1, max_length=5000)
    venue: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=50)
    state: str | None = Field(default=None, max_length=100)
    event_format: str = Field(default="physical", pattern=r"^(physical|online|hybrid)$")

    currency: str = Field(default="NGN", min_length=3, max_length=3)

    visibility: str = Field(
        default="public",
        pattern=r"^(public|unlisted)$",
        description=(
            "Public events appear in the browse list. Unlisted events are "
            "only reachable through a direct link."
        ),
    )

    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        return validate_currency_code(value)

    @model_validator(mode="after")
    def check_times(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("please put in a valid ends at ")
        return self


class EventUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    venue: str | None = Field(default=None, min_length=1, max_length=200)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    category: str | None = Field(default=None, min_length=1, max_length=50)
    state: str | None = Field(default=None, max_length=100)
    event_format: str | None = Field(default=None, pattern=r"^(physical|online|hybrid)$")

    currency: str | None = Field(default=None, min_length=3, max_length=3)

    visibility: str | None = Field(
        default=None,
        pattern=r"^(public|unlisted)$",
    )

    starts_at: AwareDatetime | None = Field(default=None)
    ends_at: AwareDatetime | None = Field(default=None)

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_currency_code(value)

    @model_validator(mode="after")
    def check_times(self):
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.ends_at <= self.starts_at
        ):
            raise ValueError("ends at must be after starts_at")
        return self


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organiser_id: int
    title: str
    description: str
    venue: str
    city: str
    category: str
    state: str | None = None
    event_format: str = "physical"
    currency: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    status: EventStatus
    visibility: str = "public"
    poster_url: str | None = None
    is_external: bool = False
    external_url: str | None = None
    source_name: str | None = None
    source_url: str | None = None
    flyer_is_official: bool = False
    flyer_credit: str | None = None
    last_verified_at: AwareDatetime | None = None
    verification_status: str = "verified"
    price_note: str | None = Field(
        default=None,
        description="Published external price or package note when no GateTix tier exists.",
    )
    time_tbc: bool = Field(
        default=False,
        description="True when the organiser has announced a date but not a start time.",
    )
    organiser_name: str | None = Field(
        default=None,
        description="Display name of the event organiser, when known.",
    )
    min_price_minor: int | None = Field(
        default=None,
        description="Cheapest tier price in minor units, when the event has tiers.",
    )
    tickets_remaining: int | None = Field(
        default=None,
        description="Tickets still available across all tiers, when known.",
    )


class EventDetail(EventRead):
    tiers: list[TierRead] = Field(default_factory=list)


class EventReport(BaseModel):
    event_id: int
    currency: str
    tiers: list[TierReport]
    total_sold: int
    total_checked_in: int
    total_revenue_minor: int


class EventOrderTicketRead(BaseModel):
    """One ticket inside an order, as the event organiser sees it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    status: TicketStatus
    checked_in_at: AwareDatetime | None = None


class EventOrderRead(BaseModel):
    """An order placed for one of the organiser's events."""

    id: int
    attendee_id: int
    attendee_name: str
    attendee_email: str
    tier_id: int
    tier_name: str
    quantity: int
    total_minor: int
    currency: str
    status: OrderStatus
    created_at: AwareDatetime
    paid_at: AwareDatetime | None = None
    tickets: list[EventOrderTicketRead] = Field(default_factory=list)
