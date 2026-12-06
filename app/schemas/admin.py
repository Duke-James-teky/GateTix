
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ApplicationStatus, EventStatus


class OrganiserDecision(BaseModel):
    status: Literal[
        ApplicationStatus.APPROVED,
        ApplicationStatus.REJECTED,
    ] = Field(
        description="Approve or reject the application"
    )


class EventModeration(BaseModel):
    status: Literal[
        EventStatus.SUSPENDED,
        EventStatus.PUBLISHED,
    ] = Field()


class AdminUserUpdate(BaseModel):
    """Activate or deactivate an account."""

    is_active: bool | None = Field(
        default=None,
        description="False deactivates the account and revokes its sessions.",
    )


class AdminActivityRead(BaseModel):
    """One recorded administrative action."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: int
    action: str
    target_type: str
    target_id: int | None = None
    details: dict = Field(default_factory=dict)
    created_at: datetime


class PlatformStats(BaseModel):
    total_events: int = Field()
    tickets_sold: int = Field()
    revenue_by_currency_minor: dict[str, int] = Field(
        default_factory=dict,
        description="Total paid-order revenue grouped by currency in minor units",
    )


class EventArtworkUpdate(BaseModel):
    """Admin-only artwork and verification metadata update.

    This endpoint is intentionally separate from the organiser poster upload so
    that organisers can only replace their own posters through the owned-event
    path, while administrators can curate artwork, attach an official credit and
    record an art-verification decision without inventing missing details.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    poster_url: str | None = Field(
        default=None,
        max_length=512,
        description="Public image URL for the event artwork.",
    )
    poster_credit: str | None = Field(
        default=None,
        max_length=255,
        description="Optional credit for the artwork source or photographer.",
    )
    flyer_is_official: bool | None = Field(
        default=None,
        description="True when the displayed artwork is the official flyer or poster.",
    )
    verification_status: str | None = Field(
        default=None,
        pattern=r"^(verified|checked|needs_verification|unverified)$",
        description="Admin verification state for the event content.",
    )

    @field_validator("poster_url")
    @classmethod
    def strip_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return value.strip()


class EventArtworkRead(BaseModel):
    """The current artwork and verification state of one event."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    poster_url: str | None = None
    poster_credit: str | None = None
    flyer_is_official: bool = False
    verification_status: str = "verified"
    last_verified_at: datetime | None = None



class AdminDailySales(BaseModel):
    """Daily paid ticket activity, with revenue kept separate by currency."""

    day: date
    paid_orders: int = 0
    tickets_sold: int = 0
    revenue_by_currency: list[dict] = Field(default_factory=list)


class AdminDailyCheckins(BaseModel):
    """Daily successful ticket check-ins."""

    day: date
    checkins: int = 0


class AdminAnalyticsRead(BaseModel):
    """Date-bounded platform activity for the admin analytics dashboard."""

    days: int
    starts_on: date
    ends_on: date
    sales_by_day: list[AdminDailySales] = Field(default_factory=list)
    checkins_by_day: list[AdminDailyCheckins] = Field(default_factory=list)



class AdminCommunityRead(BaseModel):
    """Safe community metadata for the administrator console."""

    id: int
    organiser_id: int
    organiser_name: str
    title: str
    description: str
    is_public: bool
    member_count: int = 0
    created_at: datetime


class AdminCommunityVisibilityUpdate(BaseModel):
    is_public: bool


class AdminCheckinDeviceRead(BaseModel):
    """A check-in device without its secret key hash."""

    id: int
    event_id: int
    user_id: int
    label: str
    is_active: bool
    last_synced_at: datetime | None = None
    created_at: datetime


class AdminCheckinDeviceUpdate(BaseModel):
    is_active: bool


class AdminSessionRead(BaseModel):
    """An active login session, without refresh-token material."""

    id: int
    user_id: int
    remember_me: bool
    expires_at: datetime
    last_used_at: datetime | None = None
    created_at: datetime
    revoked_at: datetime | None = None


class AdminSessionRevokeResponse(BaseModel):
    user_id: int
    revoked_sessions: int
