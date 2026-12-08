import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import ApplicationStatus


OrganisationType = Literal[
    "event_company", "event_promoter", "community_group", "business_brand",
    "school_campus", "faith_organisation", "nonprofit", "individual", "other",
]
RegistrationStatus = Literal[
    "registered", "in_progress", "not_registered", "not_applicable",
]
EventCategory = Literal[
    "music", "festivals", "conferences", "workshops", "sports", "faith",
    "community", "arts", "education", "business", "other",
]
EventFrequency = Literal["first_event", "1_2", "3_5", "6_10", "10_plus"]
AudienceSize = Literal["under_100", "100_500", "500_1000", "1000_plus", "not_sure"]


class OrganiserApplicationCreate(BaseModel):
    """A structured application reviewed before organiser access is granted."""

    model_config = ConfigDict(str_strip_whitespace=True)

    organisation_name: str = Field(min_length=2, max_length=150)
    organisation_type: OrganisationType
    registration_status: RegistrationStatus
    contact_name: str = Field(min_length=2, max_length=100)
    contact_role: str | None = Field(default=None, max_length=80)
    contact_email: str = Field(min_length=6, max_length=254)
    contact_phone: str = Field(min_length=7, max_length=40)
    city: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    website: str | None = Field(default=None, max_length=300)
    instagram_url: str | None = Field(default=None, max_length=300)
    facebook_url: str | None = Field(default=None, max_length=300)
    linkedin_url: str | None = Field(default=None, max_length=300)
    event_categories: list[EventCategory] = Field(min_length=1, max_length=11)
    event_frequency: EventFrequency
    expected_audience: AudienceSize
    past_events: str = Field(min_length=10, max_length=1500)
    about_events: str = Field(min_length=30, max_length=1800)
    accepted_terms: bool

    @field_validator("past_events", mode="before")
    @classmethod
    def validate_past_events_detail(cls, value: str) -> str:
        if isinstance(value, str) and len(value.strip()) < 10:
            raise ValueError(
                "Describe your previous events or relevant experience in at least 10 characters."
            )
        return value

    @field_validator("about_events", mode="before")
    @classmethod
    def validate_about_events_detail(cls, value: str) -> str:
        if isinstance(value, str) and len(value.strip()) < 30:
            raise ValueError(
                "Explain what you plan to bring to GateTix in at least 30 characters."
            )
        return value

    @field_validator("contact_email")
    @classmethod
    def validate_contact_email(cls, value: str) -> str:
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid contact email address")
        return value.lower()

    @field_validator("contact_phone")
    @classmethod
    def validate_contact_phone(cls, value: str) -> str:
        digits = re.sub(r"\D", "", value)
        if len(digits) < 7:
            raise ValueError("Enter a valid contact phone number")
        return value

    @field_validator("event_categories")
    @classmethod
    def validate_unique_event_categories(cls, values: list[EventCategory]) -> list[EventCategory]:
        if len(values) != len(set(values)):
            raise ValueError("Choose each event category only once")
        return values

    @field_validator("website", "instagram_url", "facebook_url", "linkedin_url")
    @classmethod
    def validate_social_urls(cls, value: str | None) -> str | None:
        if not value:
            return None
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Enter a complete website URL beginning with http:// or https://")
        return value

    @model_validator(mode="after")
    def require_acceptance(self):
        if not self.accepted_terms:
            raise ValueError("You must confirm that the application information is accurate")
        return self


class OrganiserApplicationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    organisation_name: str
    application_details: dict = Field(default_factory=dict)
    status: ApplicationStatus
    reviewed_by: int | None = None
    created_at: datetime | None = None
