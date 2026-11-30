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