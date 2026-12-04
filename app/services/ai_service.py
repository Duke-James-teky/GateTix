"""Provider-independent AI adapter for optional OpenAI-compatible APIs.

AI is disabled by default. No provider request is made unless an operator
explicitly configures AI_PROVIDER and AI_API_KEY.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError


logger = logging.getLogger(__name__)


class AIProviderUnavailableError(AppError):
    status_code = 503
    default_message = "AI assistance is not available right now."


def provider_status() -> dict[str, Any]:
    settings = get_settings()
    configured = (
        settings.ai_provider == "openai_compatible"
        and bool(settings.ai_api_key)
        and bool(settings.ai_base_url)
        and bool(settings.ai_model)
    )
    return {
        "available": configured,
        "provider": settings.ai_provider,
        "model": settings.ai_model if configured else None,
        "reason": None if configured else "AI provider is not configured.",
    }


def generate_text(
    *,
    system_prompt: str,
    user_prompt: str,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    """Generate text through a configured OpenAI-compatible chat endpoint."""
    settings = get_settings()
    if not provider_status()["available"]:
        raise AIProviderUnavailableError()

    endpoint = settings.ai_base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": settings.ai_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": min(
            max(1, max_output_tokens or settings.ai_max_output_tokens),
            settings.ai_max_output_tokens,
        ),
        "temperature": 0.4,
    }
    try:
        response = httpx.post(
            endpoint,
            json=payload,
            headers={"Authorization": f"Bearer {settings.ai_api_key}"},
            timeout=settings.ai_timeout,
        )
        response.raise_for_status()
        body = response.json()
        choices = body.get("choices") or []
        message = choices[0].get("message", {}) if choices else {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise AIProviderUnavailableError("The AI provider returned an empty response.")
        usage = body.get("usage") or {}
        return {
            "text": content.strip(),
            "provider": settings.ai_provider,
            "model": settings.ai_model,
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
        }
    except AIProviderUnavailableError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        logger.exception("Configured AI provider request failed")
        raise AIProviderUnavailableError() from None
