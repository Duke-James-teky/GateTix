"""Fixed-window rate limiting on the sensitive authentication endpoints."""

from app.core import rate_limit
from app.core.config import get_settings

API = "/api/v1"


def login(client):
    return client.post(
        f"{API}/auth/login",
        json={"email": "nobody@example.com", "password": "Password123"},
    )


def test_limiting_is_off_in_the_default_test_configuration(client):
    statuses = [login(client).status_code for _ in range(15)]

    assert 429 not in statuses


def test_repeated_login_attempts_are_rate_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    rate_limit.reset_rate_limits()

    statuses = [login(client).status_code for _ in range(15)]

    assert statuses[-1] == 429

    rate_limit.reset_rate_limits()


def test_registration_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    rate_limit.reset_rate_limits()

    statuses = [
        client.post(
            f"{API}/auth/register",
            json={
                "name": "Spam User",
                "email": f"spam{index}@example.com",
                "password": "Password123",
            },
        ).status_code
        for index in range(12)
    ]

    assert statuses[-1] == 429

    rate_limit.reset_rate_limits()
