"""GateTix Repeat payloads."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.event import EventRead


Recurrence = Literal["daily", "weekly", "monthly"]


class SeriesCreate(BaseModel):
    """Repeat an existing event on a schedule."""

    model_config = ConfigDict(str_strip_whitespace=True)

    recurrence: Recurrence
    interval: int = Field(default=1, ge=1, le=12)
    until: AwareDatetime | None = Field(
        default=None,
        description="Stop generating occurrences after this time.",
    )
    timezone: str | None = Field(
        default=None,
        description="IANA time zone the schedule is kept in.",
        examples=["Africa/Lagos"],
    )


class SeriesUpdate(BaseModel):
    """Change a series. Occurrences already generated are never deleted."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=3, max_length=180)
    description: str | None = Field(default=None, max_length=5000)
    is_public: bool | None = None
    recurrence: Recurrence | None = None
    interval: int | None = Field(default=None, ge=1, le=12)
    until: AwareDatetime | None = None
    timezone: str | None = None
    propagate: bool = Field(
        default=False,
        description="Copy the title and description to future occurrences.",
    )


class SeriesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organiser_id: int
    title: str
    description: str
    is_public: bool
    image_url: str | None = None
    timezone: str
    recurrence: str
    recurrence_interval: int
    recurrence_until: datetime | None = None
    created_at: datetime


class SeriesDetail(SeriesRead):
    occurrences: list[EventRead] = Field(default_factory=list)


class SeriesCancellation(BaseModel):
    """How many future draft occurrences were cancelled."""

    cancelled: int = Field(examples=[4])
