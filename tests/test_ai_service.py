def test_provider_status_is_disabled_without_configuration(monkeypatch):
    from app.core.config import get_settings
    from app.services.ai_service import provider_status

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "disabled")
    monkeypatch.setattr(settings, "ai_api_key", None)

    status = provider_status()

    assert status["available"] is False
    assert status["provider"] == "disabled"
    assert status["reason"]


def test_provider_status_requires_an_api_key(monkeypatch):
    from app.core.config import get_settings
    from app.services.ai_service import provider_status

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai_compatible")
    monkeypatch.setattr(settings, "ai_api_key", None)

    assert provider_status()["available"] is False


def test_provider_status_reports_a_configured_provider(monkeypatch):
    from app.core.config import get_settings
    from app.services.ai_service import provider_status

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai_compatible")
    monkeypatch.setattr(settings, "ai_api_key", "unit-test-key")

    status = provider_status()

    assert status["available"] is True
    assert status["model"] == settings.ai_model
