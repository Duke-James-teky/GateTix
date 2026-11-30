
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "GateTix"
    environment: str = "development"

    # Database
    database_url: str
    test_database_url: str | None = None

    # Authentication and security
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15

    # Reservations
    reservation_hold_minutes: int = 10

    # Frontend
    frontend_base_url: str = "http://localhost:5173"

    # Email configuration
    mail_username: str | None = None
    mail_password: str | None = None
    mail_from: str | None = None
    mail_from_name: str = "GateTix Team"
    mail_server: str = "smtp.gmail.com"
    mail_port: int = 587
    mail_starttls: bool = True
    mail_timeout: int = 20

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("database_url", "test_database_url")
    @classmethod
    def use_the_psycopg2_driver(cls, value: str | None) -> str | None:
        """Ensure PostgreSQL URLs use the psycopg2 driver."""
        if value is None:
            return value

        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg2://" + value[len(prefix):]

        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
