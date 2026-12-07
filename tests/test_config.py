import pytest
from pydantic import ValidationError

from app.core.config import Settings


DATABASE_URL = "postgresql+psycopg2://gatetix:local@127.0.0.1:5432/gatetix"


def make_settings(**overrides):
    values = {
        "database_url": DATABASE_URL,
        "secret_key": "development-key",
        "environment": "development",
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
