
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)


class RegisterRequest(BaseModel):
    """Data a visitor sends to create an account."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100, examples=["Ada Obi"])
    email: EmailStr = Field(examples=["ada@example.com"])
    password: str = Field(min_length=8, max_length=128, examples=["secret123"])

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("password")
    @classmethod
    def password_needs_letter_and_number(cls, value: str) -> str:
        if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
            raise ValueError("Password must contain at least one letter and one number")
        return value


class LoginRequest(BaseModel):
    """Data a user sends to log in."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr = Field(examples=["ada@example.com"])
    password: str = Field(min_length=1, examples=["secret123"])
    remember_me: bool = Field(
        default=False,
        description="Keep this login active for up to 90 days instead of 7 days.",
    )

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.lower()


class EmailVerificationRequest(BaseModel):
    """Verify an email address with either a code or a signed link token.

    The verification page may post ``{email, code}`` from the six-digit form,
    or ``{token}`` when the user arrived through the emailed button. Both
    resolve to the same server-side check.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr | None = Field(
        default=None,
        examples=["ada@example.com"],
        description="Required when verifying with a code.",
    )
    code: str | None = Field(
        default=None,
        min_length=6,
        max_length=6,
        pattern=r"^\d{6}$",
        examples=["123456"],
        description="The six-digit code from the verification email.",
    )
    token: str | None = Field(
        default=None,
        max_length=512,
        description="The signed token carried by the emailed verification link.",
    )

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str | None) -> str | None:
        return value.lower() if value else value

    @model_validator(mode="after")
    def require_a_way_to_verify(self) -> "EmailVerificationRequest":
        if self.token:
            return self

        if not self.email or not self.code:
            raise ValueError(
                "Provide either a verification token or both an email "
                "address and a six-digit code."
            )

        return self


class ResendVerificationRequest(BaseModel):
    """Request another email verification code."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr = Field(examples=["ada@example.com"])

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.lower()


class ForgotPasswordRequest(BaseModel):
    """Request a password reset email."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr = Field(examples=["ada@example.com"])

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.lower()


class ResetPasswordRequest(BaseModel):
    """Submit a reset token and a new password."""

    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=1, max_length=512)
    new_password: str = Field(
        min_length=8,
        max_length=128,
        examples=["NewSecret123"],
    )

    @field_validator("new_password")
    @classmethod
    def password_needs_letter_and_number(cls, value: str) -> str:
        if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
            raise ValueError("Password must contain at least one letter and one number")
        return value


class RegistrationResponse(BaseModel):
    """Response returned after registration."""

    message: str
    email: EmailStr
    email_sent: bool = Field(
        description="Whether the verification email provider accepted the initial message."
    )


class EmailVerificationResponse(BaseModel):
    """Response returned after email verification."""

    message: str


class TokenResponse(BaseModel):
    """Access token returned after login or token refresh."""

    access_token: str = Field(examples=["eyJhbGciOiJIUzI1NiIs..."])
    token_type: str = Field(default="bearer", examples=["bearer"])


class MessageResponse(BaseModel):
    """Standard response for session operations."""

    message: str


class PasswordResetResponse(BaseModel):
    """Response returned after a password reset operation."""

    message: str
    confirmation_email_sent: bool = Field(
        description="Whether the email provider accepted the password-change confirmation."
    )
