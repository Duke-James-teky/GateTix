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

def test_generate_text_uses_configured_openai_compatible_endpoint(monkeypatch):
    import httpx

    from app.core.config import get_settings
    from app.services.ai_service import generate_text

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_provider", "openai_compatible")
    monkeypatch.setattr(settings, "ai_api_key", "unit-test-key")
    monkeypatch.setattr(settings, "ai_base_url", "https://ai.example.test/v1")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [{"message": {"content": "Hello from test"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3},
            }

    def fake_post(url, **kwargs):
        assert url == "https://ai.example.test/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer unit-test-key"
        return FakeResponse()

    monkeypatch.setattr(httpx, "post", fake_post)
    result = generate_text(system_prompt="system", user_prompt="user")

    assert result["text"] == "Hello from test"
    assert result["prompt_tokens"] == 4
    assert result["completion_tokens"] == 3
