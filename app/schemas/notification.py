"""In-app notification payloads."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    notification_type: str = Field(examples=["payment.confirmed"])
    title: str
    body: str
    resource_type: str | None = None
    resource_id: int | None = None
    read_at: datetime | None = None
    created_at: datetime


class NotificationUnreadCount(BaseModel):
    unread: int = Field(examples=[3])


class ReadAllResponse(BaseModel):
    marked_read: int = Field(examples=[3])
