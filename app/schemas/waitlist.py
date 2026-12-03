"""Waitlist payloads."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class WaitlistJoin(BaseModel):
    """Join the waitlist for one ticket tier."""

    tier_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=10)


class WaitlistEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    tier_id: int
    user_id: int
    quantity: int
    status: str
    offered_until: datetime | None = None
    created_at: datetime


class MyWaitlistEntryRead(WaitlistEntryRead):
    """A waitlist entry with the caller's place in the queue."""

    position: int | None = Field(
        default=None,
        description="1 is next in line. Null once the entry is no longer waiting.",
        examples=[3],
    )
