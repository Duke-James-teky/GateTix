"""CORS must let the deployed Cloudflare Pages frontend call the API.

The deployed API previously answered only the localhost origins, so every
browser request from https://gatetix-frontend.pages.dev was blocked. These
tests pin the behaviour: the configured frontend origin is always allowed, its
Pages preview subdomains are allowed, unknown origins are not, and no wildcard
is ever used together with credentials.
"""

from datetime import datetime, timedelta, timezone

from fastapi import Response

from app.core.config import get_settings
from app.routes.auth import clear_refresh_cookie, set_refresh_cookie


DEPLOYED = "https://gatetix-frontend.pages.dev"
PREVIEW = "https://3f9a1c2b.gatetix-frontend.pages.dev"


def preflight(client, origin):
    return client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


def test_the_deployed_frontend_origin_is_allowed(client):
    response = preflight(client, DEPLOYED)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == DEPLOYED
    assert response.headers["access-control-allow-credentials"] == "true"


def test_a_cloudflare_pages_preview_origin_is_allowed(client):
    response = preflight(client, PREVIEW)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == PREVIEW


def test_an_unrelated_origin_is_still_rejected(client):
    response = preflight(client, "https://not-gatetix.example.com")

    assert "access-control-allow-origin" not in response.headers


def test_the_simple_request_also_gets_the_cors_header(client):
    response = client.get(
        "/api/v1/health",
        headers={"Origin": DEPLOYED},
    )

    assert response.headers["access-control-allow-origin"] == DEPLOYED


def test_the_frontend_base_url_origin_is_always_allowed():
    settings = get_settings()

    assert settings.frontend_origin() in settings.cors_origins


def test_credentials_are_never_combined_with_a_wildcard():
    settings = get_settings()

    assert "*" not in settings.cors_origins
    assert settings.cors_origin_regex is not None
    assert "*" not in settings.cors_origin_regex


def test_production_refresh_cookie_supports_cross_site_frontend_and_is_secure(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    response = Response()

    set_refresh_cookie(
        response,
        "opaque-refresh-token",
        datetime.now(timezone.utc) + timedelta(hours=1),
    )

    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=none" in cookie


def test_refresh_rejects_an_untrusted_browser_origin(client):
    response = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "https://attacker.example"},
    )

    assert response.status_code == 403


def test_refresh_allows_the_configured_frontend_origin_before_cookie_check(client):
    response = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": DEPLOYED},
    )

    # There is deliberately no refresh cookie in this test. Reaching the
    # missing-cookie response proves the trusted origin was accepted.
    assert response.status_code == 401


def test_production_refresh_cookie_is_cleared_with_matching_attributes(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    response = Response()

    clear_refresh_cookie(response)

    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=none" in cookie
    assert "max-age=0" in cookie
