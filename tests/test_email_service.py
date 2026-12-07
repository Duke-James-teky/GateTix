import httpx
import pytest

from app.core.config import get_settings
from app.services.email_service import (
    EmailDeliveryError,
    email_delivery_status,
    send_email,
)


def test_production_status_requires_brevo_and_never_exposes_values(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "brevo_api_key", "private-unit-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", None)
    monkeypatch.setattr(settings, "mail_username", "smtp-user")
    monkeypatch.setattr(settings, "mail_password", "private-smtp-password")
    monkeypatch.setattr(settings, "mail_from", "sender@example.com")

    status = email_delivery_status()

    assert status["provider"] == "unconfigured"
    assert status["configured"] is False
    assert status["missing_configuration"] == ["BREVO_SENDER_EMAIL"]
    with pytest.raises(EmailDeliveryError):
        send_email(
            recipient="admin@example.com",
            subject="Test subject",
            body="Test body",
        )
    assert "private-unit-api-key" not in repr(status)
    assert "private-smtp-password" not in repr(status)


def test_brevo_success_returns_provider_message_id(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "brevo_api_key", "private-unit-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "sender@example.com")

    captured = {}

    class FakeResponse:
        status_code = 201
        headers = {}

        def raise_for_status(self):
            return None

        def json(self):
            return {"messageId": "unit-message-123"}

    class FakeClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def post(self, url, *, headers, json):
            captured["url"] = url
            captured["headers"] = headers
            captured["payload"] = json
            return FakeResponse()

    monkeypatch.setattr("app.services.email_service.httpx.Client", FakeClient)

    message_id = send_email(
        recipient="admin@example.com",
        subject="Test subject",
        body="Test body",
    )

    assert message_id == "unit-message-123"
    assert captured["timeout"] == 20.0
    assert captured["headers"]["api-key"] == "private-unit-api-key"
    assert captured["payload"]["to"] == [{"email": "admin@example.com"}]
    assert "<html" in captured["payload"]["htmlContent"].lower()


def test_brevo_rejection_raises_safe_service_unavailable(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "brevo_api_key", "private-unit-api-key")
    monkeypatch.setattr(settings, "brevo_sender_email", "sender@example.com")

    class FakeResponse:
        status_code = 401
        headers = {"x-request-id": "brevo-unit-request"}

        def raise_for_status(self):
            request = httpx.Request("POST", "https://api.brevo.test/send")
            response = httpx.Response(
                self.status_code,
                request=request,
                headers=self.headers,
            )
            raise httpx.HTTPStatusError(
                "Provider rejected test credentials",
                request=request,
                response=response,
            )

    class FakeClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def post(self, url, *, headers, json):
            return FakeResponse()

    monkeypatch.setattr("app.services.email_service.httpx.Client", FakeClient)

    with pytest.raises(EmailDeliveryError) as error:
        send_email(
            recipient="admin@example.com",
            subject="Test subject",
            body="Test body",
        )

    assert error.value.status_code == 503
    assert "private-unit-api-key" not in str(error.value)
    assert "Provider rejected test credentials" not in str(error.value)


def test_smtp_can_be_selected_only_outside_production(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "brevo_api_key", None)
    monkeypatch.setattr(settings, "brevo_sender_email", None)
    monkeypatch.setattr(settings, "mail_username", "smtp-user")
    monkeypatch.setattr(settings, "mail_password", "smtp-password")
    monkeypatch.setattr(settings, "mail_from", "sender@example.com")

    status = email_delivery_status()

    assert status["provider"] == "smtp"
    assert status["configured"] is True
