from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# GateTix is only allowed to run simulated (development) or Paystack test mode.
# Live payments are deliberately rejected: this project must never move real money.
PAYMENT_MODES = {"simulated", "test"}


class Settings(BaseSettings):
    app_name: str = "GateTix"
    # Fail closed: an unset environment must not enable development debug behavior.
    environment: str = "production"

    # Database
    database_url: str
    test_database_url: str | None = None

    # Authentication and security
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15

    # Reservations
    reservation_hold_minutes: int = 10

    # Waitlist offers
    waitlist_offer_minutes: int = 30

    # Check-in devices
    offline_scan_batch_limit: int = 500

    # Frontend
    frontend_base_url: str = "http://localhost:5173"
    cors_allowed_origins: str = "http://localhost:5173"

    # Email configuration
    mail_username: str | None = None
    mail_password: str | None = None
    mail_from: str | None = None
    mail_from_name: str = "GateTix Team"
    mail_server: str = "smtp.gmail.com"
    mail_port: int = 587
    mail_starttls: bool = True
    mail_timeout: int = 20

    # Transactional email via Brevo HTTPS API (recommended for hosted deployments)
    brevo_api_key: str | None = None
    brevo_sender_email: str | None = None
    brevo_sender_name: str = "GateTix"
    brevo_reply_to_email: str | None = None
    brevo_api_url: str = "https://api.brevo.com/v3/smtp/email"

    # Paystack configuration (TEST MODE ONLY)
    payment_mode: str = "test"
    paystack_secret_key: str | None = None
    paystack_public_key: str | None = None
    # Generated in the Paystack dashboard. Until it exists the webhook endpoint
    # rejects every event instead of trusting an unverified notification.
    paystack_webhook_secret: str | None = None
    paystack_base_url: str = "https://api.paystack.co"
    paystack_timeout: int = 20
    payment_callback_path: str = "/payment/callback"

    # Cloudinary media configuration
    cloudinary_cloud_name: str | None = None
    cloudinary_api_key: str | None = None
    cloudinary_api_secret: str | None = None
    cloudinary_folder: str = "gatetix"
    media_max_upload_bytes: int = 5 * 1024 * 1024

    # Rate limiting on sensitive endpoints
    rate_limit_enabled: bool = True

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

    @field_validator("cors_allowed_origins")
    @classmethod
    def reject_wildcard_cors(cls, value: str) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must list explicit origins; wildcard "
                "origins are not allowed when credentials are enabled."
            )
        return value

    @field_validator("payment_mode")
    @classmethod
    def check_payment_mode(cls, value: str) -> str:
        """Only simulated and Paystack test mode are supported."""
        mode = value.strip().lower()

        if mode == "live":
            raise ValueError(
                "PAYMENT_MODE=live is not supported. GateTix must stay in "
                "simulated or Paystack test mode."
            )

        if mode not in PAYMENT_MODES:
            raise ValueError(
                f"PAYMENT_MODE must be one of {sorted(PAYMENT_MODES)}"
            )

        return mode

    @property
    def cors_origins(self) -> list[str]:
        """The browser origins allowed to call the API with credentials."""
        return [
            origin.strip()
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def payment_callback_url(self) -> str:
        """The frontend URL Paystack sends the buyer back to."""
        frontend = self.frontend_base_url.rstrip("/")
        path = self.payment_callback_path.strip("/")
        return f"{frontend}/{path}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
