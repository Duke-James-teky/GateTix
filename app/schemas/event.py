
import re
from typing import Any, Literal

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


EventType = Literal[
    "concerts_music", "festivals_carnivals", "conferences_summits",
    "workshops_training", "seminars_education", "parties_social",
    "sports_competitions", "religious_programmes", "networking_business",
    "exhibitions_trade_fairs", "community_charity",
    "entertainment_cultural", "school_campus", "other",
]

RegistrationFieldType = Literal[
    "short_text", "long_text", "email", "phone", "number", "date",
    "dropdown", "multiple_choice",
]


class RegistrationField(BaseModel):
    """One organiser-defined question shown for each ticket holder."""

    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(min_length=2, max_length=60, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=2, max_length=100)
    type: RegistrationFieldType
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=30)
    help_text: str | None = Field(default=None, max_length=180)

    @model_validator(mode="after")
    def validate_options(self):
        cleaned = [option.strip() for option in self.options if option.strip()]
        if self.type in ("dropdown", "multiple_choice"):
            if len(cleaned) < 2:
                raise ValueError("Choice fields need at least two options")
            if len({option.casefold() for option in cleaned}) != len(cleaned):
                raise ValueError("Choice options must be unique")
            self.options = cleaned
        elif cleaned:
            raise ValueError("Only choice fields may have options")
        return self


def validate_registration_fields(fields: list[RegistrationField]) -> None:
    identifiers = [field.id for field in fields]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Registration field IDs must be unique")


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
    event_type: EventType = "other"
    subcategory: str | None = Field(default=None, max_length=80)
    short_description: str | None = Field(default=None, max_length=280)
    state: str | None = Field(default=None, max_length=100)
    event_format: str = Field(default="physical", pattern=r"^(physical|online|hybrid)$")
    contact_name: str | None = Field(default=None, max_length=100)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=40)
    highlights: list[str] = Field(default_factory=list, max_length=8)
    instructions: str | None = Field(default=None, max_length=5000)
    registration_fields: list[RegistrationField] = Field(default_factory=list, max_length=20)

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

    @field_validator("contact_email")
    @classmethod
    def validate_contact_email(cls, value: str | None) -> str | None:
        if value and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid contact email address")
        return value

    @field_validator("highlights")
    @classmethod
    def clean_highlights(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > 120 for value in cleaned):
            raise ValueError("Each highlight must be 120 characters or fewer")
        return cleaned

    @model_validator(mode="after")
    def check_registration_field_ids(self):
        validate_registration_fields(self.registration_fields)
        return self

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
    event_type: EventType | None = None
    subcategory: str | None = Field(default=None, max_length=80)
    short_description: str | None = Field(default=None, max_length=280)
    state: str | None = Field(default=None, max_length=100)
    event_format: str | None = Field(default=None, pattern=r"^(physical|online|hybrid)$")
    contact_name: str | None = Field(default=None, max_length=100)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=40)
    highlights: list[str] | None = Field(default=None, max_length=8)
    instructions: str | None = Field(default=None, max_length=5000)
    registration_fields: list[RegistrationField] | None = Field(default=None, max_length=20)

    currency: str | None = Field(default=None, min_length=3, max_length=3)

    visibility: str | None = Field(
        default=None,
        pattern=r"^(public|unlisted)$",
    )

    starts_at: AwareDatetime | None = Field(default=None)
    ends_at: AwareDatetime | None = Field(default=None)

    @field_validator("contact_email")
    @classmethod
    def validate_contact_email(cls, value: str | None) -> str | None:
        if value and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid contact email address")
        return value

    @field_validator("highlights")
    @classmethod
    def clean_highlights(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > 120 for value in cleaned):
            raise ValueError("Each highlight must be 120 characters or fewer")
        return cleaned

    @model_validator(mode="after")
    def check_registration_field_ids(self):
        if self.registration_fields is not None:
            validate_registration_fields(self.registration_fields)
        return self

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
    event_type: EventType = "other"
    subcategory: str | None = None
    short_description: str | None = None
    state: str | None = None
    event_format: str = "physical"
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    highlights: list[str] = Field(default_factory=list)
    instructions: str | None = None
    registration_fields: list[RegistrationField] = Field(default_factory=list)
    gallery_urls: list[str] = Field(default_factory=list)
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


class EventAnnouncementCreate(BaseModel):
    """An event-specific update for confirmed registrants."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=160)
    body: str = Field(min_length=3, max_length=5000)


class EventAnnouncementRead(BaseModel):
    """A saved organiser announcement and in-app delivery count."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    title: str
    body: str
    recipient_count: int
    email_recipient_count: int = 0
    created_at: AwareDatetime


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
    service_fee_minor: int = 0
    processing_fee_minor: int = 0
    buyer_total_minor: int = 0
    currency: str
    status: OrderStatus
    payment_provider: str | None = None
    payment_reference: str | None = None
    payment_status: str | None = None
    created_at: AwareDatetime
    paid_at: AwareDatetime | None = None
    registration_answers: list[dict[str, Any]] = Field(default_factory=list)
    tickets: list[EventOrderTicketRead] = Field(default_factory=list)
