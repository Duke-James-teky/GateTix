
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CommunityCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=180)
    description: str = Field(default="", max_length=5000)
    is_public: bool = True


class CommunityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organiser_id: int
    title: str
    description: str
    is_public: bool
    image_url: str | None = None
    created_at: datetime


class CommunityDetail(CommunityRead):
    """A community profile with its size."""

    members_count: int = 0


class CommunityMemberInvite(BaseModel):
    """Invite a user into a community."""

    user_id: int = Field(gt=0)
    role: Literal["admin", "member"] = "member"


class CommunityMemberRoleUpdate(BaseModel):
    """Change a community member's role."""

    role: Literal["admin", "member"]


class CommunityMemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    community_id: int
    user_id: int
    role: str
    status: str
    invited_by: int | None = None
    created_at: datetime


class CommunityInvitationRead(BaseModel):
    """A pending community invitation with enough details to show in the inbox."""

    id: int
    community_id: int
    community_title: str
    community_description: str
    community_image_url: str | None = None
    organiser_name: str
    role: str
    created_at: datetime


class CommunityUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=3, max_length=180)
    description: str | None = Field(default=None, max_length=5000)
    is_public: bool | None = None


class AnnouncementCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=180)
    body: str = Field(min_length=1, max_length=10000)
    series_id: int | None = None


class AnnouncementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organiser_id: int
    series_id: int | None
    title: str
    body: str
    published_at: datetime | None
    created_at: datetime


class InvitationCreate(BaseModel):
    invitee_id: int = Field(gt=0)


class InvitationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    inviter_id: int
    invitee_id: int
    created_at: datetime


class FollowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    follower_id: int
    organiser_id: int
    created_at: datetime
