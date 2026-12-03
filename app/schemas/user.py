from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import UserRole


class UserRead(BaseModel):
    """The logged-in account, as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(default=1)
    name: str = Field(default="Duke")
    email: str = Field(default="dukybiz@gmail.com")
    role: UserRole = Field(default="attendee")
    is_active: bool = Field(default=True)
    is_email_verified: bool = Field(default=False)
    avatar_url: str | None = Field(
        default=None,
        description="Profile image stored on Cloudinary.",
    )


class UserUpdate(BaseModel):
    """Fields the caller may change on their own profile."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=100)

    current_password: str | None = Field(
        default=None,
        max_length=128,
        description="Required only when choosing a new password.",
    )
    new_password: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        examples=["NewSecret123"],
    )

    @field_validator("new_password")
    @classmethod
    def password_needs_letter_and_number(cls, value: str | None) -> str | None:
        if value is None:
            return value

        if not any(c.isalpha() for c in value) or not any(
            c.isdigit() for c in value
        ):
            raise ValueError(
                "Password must contain at least one letter and one number"
            )

        return value


class DeactivateAccountRequest(BaseModel):
    """Confirm account deactivation with the current password."""

    password: str = Field(min_length=1, max_length=128)