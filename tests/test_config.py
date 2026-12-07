import pytest
from pydantic import ValidationError

from app.core.config import Settings


DATABASE_URL = "postgresql+psycopg2://gatetix:local@127.0.0.1:5432/gatetix"


def make_settings(**overrides):
    values = {
        "database_url": DATABASE_URL,
        "secret_key": "development-key",
        "environment": "development",
        "payment_mode": "test",
        "frontend_base_url": "https://gatetix-frontend.pages.dev",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_environment_is_normalized():
    settings = make_settings(environment="DEVELOPMENT")
    assert settings.environment == "development"


def test_unknown_environment_names_are_rejected():
    with pytest.raises(ValidationError, match="ENVIRONMENT must be"):
        make_settings(environment="prod")


def test_short_secret_is_allowed_only_outside_production():
    assert make_settings(secret_key="change-me").secret_key == "change-me"

    with pytest.raises(ValidationError, match="Production SECRET_KEY"):
        make_settings(environment="production", secret_key="change-me")


def test_production_requires_a_long_non_placeholder_secret():
    settings = make_settings(
        environment="production",
        secret_key="9d3a7cbf67b0d3d2b3ab8814c2e44fc6f0d8a5f7a4c2b6d9",
    )
    assert len(settings.secret_key) >= 32


def test_production_cors_does_not_trust_localhost_origins():
    settings = make_settings(
        environment="production",
        secret_key="8e4bd63f1e8b2d3c9a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d",
        frontend_base_url="https://gatetix-frontend.pages.dev",
        cors_allowed_origins=(
            "https://localhost:5173,https://127.0.0.1:5173,"
            "https://gatetix-frontend.pages.dev"
        ),
    )

    assert "https://gatetix-frontend.pages.dev" in settings.cors_origins
    assert "http://localhost:5173" not in settings.cors_origins
    assert "http://127.0.0.1:5173" not in settings.cors_origins


def test_production_requires_an_https_non_local_frontend():
    with pytest.raises(ValidationError, match="Production FRONTEND_BASE_URL"):
        make_settings(
            environment="production",
            secret_key="8e4bd63f1e8b2d3c9a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d",
            frontend_base_url="http://localhost:5173",
        )


def test_production_uses_a_secure_non_local_frontend_default(monkeypatch):
    monkeypatch.delenv("FRONTEND_BASE_URL", raising=False)
    settings = Settings(
        database_url=DATABASE_URL,
        secret_key="8e4bd63f1e8b2d3c9a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d",
        environment="production",
        payment_mode="test",
        _env_file=None,
    )

    assert settings.frontend_base_url == "https://gatetix-frontend.pages.dev"
    assert settings.frontend_origin() == "https://gatetix-frontend.pages.dev"


def test_production_rejects_insecure_explicit_cors_origins():
    with pytest.raises(ValidationError, match="Production CORS_ALLOWED_ORIGINS"):
        make_settings(
            environment="production",
            secret_key="8e4bd63f1e8b2d3c9a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d",
            cors_allowed_origins="https://gatetix-frontend.pages.dev,http://public.example",
        )


def test_cors_origins_cannot_contain_paths_or_queries():
    with pytest.raises(ValidationError, match="must be an origin without a path"):
        make_settings(cors_allowed_origins="http://localhost:5173/api/v1")
