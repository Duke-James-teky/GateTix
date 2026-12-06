
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


CrewRole = Literal[
    "manager",
    "checkin",
    "finance",
    "marketing",
    "support",
]

CrewInvitationStatus = Literal[
    "pending",
    "accepted",
    "rejected",
]


class CrewInviteCreate(BaseModel):
    """Invite an attendee by account ID or email address."""

    user_id: int | None = Field(default=None, gt=0)
    email: str | None = Field(default=None, min_length=5, max_length=254)
    role: CrewRole = "checkin"

    @model_validator(mode="after")
    def validate_target(self):
        if (self.user_id is None) == (not self.email):
            raise ValueError("Provide either user_id or email, but not both")
        if self.email and (
            "@" not in self.email
            or self.email.startswith("@")
            or self.email.endswith("@")
            or any(character.isspace() for character in self.email)
        ):
            raise ValueError("Enter a valid account email address")
        if self.email:
            self.email = self.email.strip().lower()
        return self


class CrewRoleUpdate(BaseModel):
    """Data required to change a team member's role."""

    role: CrewRole


class CrewInvitationRespond(BaseModel):
    """Data submitted when responding to a team invitation."""

    status: Literal["accepted", "rejected"]


class CrewMemberRead(BaseModel):
    """Team member information returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    user_id: int
    role: CrewRole
    status: CrewInvitationStatus
    invited_by: int
    accepted_at: datetime | None = None
    responded_at: datetime | None = None
    created_at: datetime



class CrewAssignmentRead(BaseModel):
    """An event team assignment belonging to the signed-in crew member."""

    event_id: int
    event_title: str
    starts_at: datetime
    ends_at: datetime
    venue: str
    city: str
    organiser_name: str
    role: CrewRole
