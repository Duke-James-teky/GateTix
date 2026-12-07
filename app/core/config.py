from functools import lru_cache
from urllib.parse import urlparse

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# GateTix is only allowed to run simulated (development) or Paystack test mode.
# Live payments are deliberately rejected: this project must never move real money.
PAYMENT_MODES = {"simulated", "test"}

# No AI provider is configured by default. Only OpenAI-compatible endpoints are
# supported, so GateTix is never bolted to one vendor.
AI_PROVIDERS = {"disabled", "openai_compatible"}

# The local Vite dev server. Added automatically outside production so a local
# frontend can always talk to the API.
LOCAL_DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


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
    # Safe hosted default. Local development overrides this in .env.
    frontend_base_url: str = "https://gatetix-frontend.pages.dev"
    # The deployed Cloudflare Pages origin is allowed by default, because the
    # deployed frontend is what the API serves in production. See cors_origins
    # for the full, de-duplicated list.
    cors_allowed_origins: str = "https://gatetix-frontend.pages.dev"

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

    # Checkout fees are configured in basis points (100 bps = 1%). Defaults
    # remain zero until GateTix publishes its fee schedule and provider charges.
    gatetix_service_fee_bps: int = Field(default=0, ge=0, le=10000)
    payment_processing_fee_bps: int = Field(default=0, ge=0, le=10000)
    payment_processing_fee_fixed_minor: int = Field(default=0, ge=0)

    # AI provider (provider-independent). "disabled" is the default: no paid
    # AI service is called until an operator configures one.
    ai_provider: str = "disabled"
    ai_api_key: str | None = None
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = "gpt-4o-mini"
    ai_timeout: int = 40
    ai_max_output_tokens: int = 800
    # Used only for the admin estimate of provider spend. Zero means "unknown".
    ai_estimated_cost_per_1k_tokens_minor: int = 0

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
        validate_default=True,
    )

    @field_validator("environment")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        """Accept only explicit deployment environments; never infer a typo."""
        normalized = value.strip().lower()
        if normalized not in {"development", "test", "production"}:
            raise ValueError(
                "ENVIRONMENT must be development, test, or production."
            )
        return normalized

    @field_validator("frontend_base_url")
    @classmethod
    def validate_frontend_base_url(cls, value: str, info: ValidationInfo) -> str:
        """Require HTTPS and a non-local frontend host in production."""
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if not parsed.scheme or not parsed.hostname:
            raise ValueError("FRONTEND_BASE_URL must be a valid absolute URL.")

        environment = str(info.data.get("environment", "production"))
        host = parsed.hostname.lower()
        is_local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
        if environment == "production" and (parsed.scheme.lower() != "https" or is_local):
            raise ValueError(
                "Production FRONTEND_BASE_URL must use HTTPS and must not point to localhost."
            )
        return normalized

    @field_validator("secret_key")
    @classmethod
    def require_strong_production_secret(
        cls, value: str, info: ValidationInfo
    ) -> str:
        """Refuse weak JWT signing secrets in production."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("SECRET_KEY must not be empty.")

        environment = str(info.data.get("environment", "production"))
        placeholders = {"change-me", "changeme", "secret", "password", "your-secret-key"}
        if environment == "production" and (
            len(normalized) < 32 or normalized.lower() in placeholders
        ):
            raise ValueError(
                "Production SECRET_KEY must be at least 32 characters and must not be a placeholder."
            )
        return normalized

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
    def validate_cors_origins(cls, value: str, info: ValidationInfo) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must list explicit origins; wildcard "
                "origins are not allowed when credentials are enabled."
            )

        environment = str(info.data.get("environment", "production"))
        for origin in origins:
            parsed = urlparse(origin)
            if (
                not parsed.scheme
                or not parsed.netloc
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "Every CORS_ALLOWED_ORIGINS entry must be an origin without a path, query, or fragment."
                )
            if environment == "production" and parsed.scheme.lower() != "https":
                raise ValueError(
                    "Production CORS_ALLOWED_ORIGINS entries must all use HTTPS."
                )
        return value

    @field_validator("ai_provider")
    @classmethod
    def check_ai_provider(cls, value: str) -> str:
        mode = value.strip().lower()
        if mode not in AI_PROVIDERS:
            raise ValueError(f"AI_PROVIDER must be one of {sorted(AI_PROVIDERS)}")
        return mode

    @field_validator("paystack_secret_key")
    @classmethod
    def require_test_secret_key(cls, value: str | None) -> str | None:
        """Refuse live Paystack credentials even when PAYMENT_MODE says test."""
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.startswith("sk_test_"):
            raise ValueError(
                "PAYSTACK_SECRET_KEY must be a Paystack test secret beginning "
                "with 'sk_test_'. Live keys are not supported."
            )
        return value

    @field_validator("paystack_public_key")
    @classmethod
    def require_test_public_key(cls, value: str | None) -> str | None:
        """Refuse live Paystack public credentials in every environment."""
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.startswith("pk_test_"):
            raise ValueError(
                "PAYSTACK_PUBLIC_KEY must be a Paystack test public key beginning "
                "with 'pk_test_'. Live keys are not supported."
            )
        return value

    @field_validator("payment_mode")
    @classmethod
    def check_payment_mode(cls, value: str, info: ValidationInfo) -> str:
        """Allow fake checkout only in development/test environments."""
        mode = value.strip().lower()
        environment = str(info.data.get("environment", "production")).lower()
        if mode == "simulated" and environment not in {"development", "test"}:
            raise ValueError(
                "PAYMENT_MODE=simulated is only allowed in development or test."
            )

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

    def frontend_origin(self) -> str | None:
        """The scheme and host of FRONTEND_BASE_URL, without any path."""
        parsed = urlparse(self.frontend_base_url.strip())
        if not parsed.scheme or not parsed.netloc:
            return None
        return f"{parsed.scheme}://{parsed.netloc}"

    @property
    def cors_origins(self) -> list[str]:
        """Every browser origin allowed to call the API with credentials.

        Configured origins are always kept. The origin of ``FRONTEND_BASE_URL``
        is added automatically, so a deployment cannot be broken by a stale
        ``CORS_ALLOWED_ORIGINS`` value (that is exactly what made the Cloudflare
        Pages site fail against the Render API), and the local Vite origins are
        added outside production for development.
        """
        origins: list[str] = []

        def add(value: str | None) -> None:
            if not value:
                return
            origin = value.strip().rstrip("/")
            host = (urlparse(origin).hostname or "").lower()
            is_local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
            if self.environment.strip().lower() == "production" and is_local:
                return
            if origin and origin not in origins:
                origins.append(origin)

        for origin in self.cors_allowed_origins.split(","):
            add(origin)

        add(self.frontend_origin())

        if self.environment.strip().lower() != "production":
            for origin in LOCAL_DEV_ORIGINS:
                add(origin)

        return origins

    @property
    def cors_origin_regex(self) -> str | None:
        """Allow every preview deployment of the configured frontend host.

        Cloudflare Pages gives each preview build its own subdomain of the
        project host, for example ``https://3f9a1c.gatetix-frontend.pages.dev``.
        Production (and a custom domain) is covered by ``cors_origins``.
        """
        host = urlparse(self.frontend_base_url.strip()).hostname
        if not host:
            return None

        escaped = host.replace(".", r"\.")
        return rf"https://([a-z0-9-]+\.)?{escaped}"

    @property
    def payment_callback_url(self) -> str:
        """The frontend URL Paystack sends the buyer back to."""
        frontend = self.frontend_base_url.rstrip("/")
        path = self.payment_callback_path.strip("/")
        return f"{frontend}/{path}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
