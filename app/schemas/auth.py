
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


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
    """Data submitted to verify an email address."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr = Field(examples=["ada@example.com"])
    code: str = Field(
        min_length=6,
        max_length=6,
        pattern=r"^\d{6}$",
        examples=["123456"],
    )

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.lower()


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
