"""Small in-process rate limiter for sensitive endpoints.

The counters live in this process, so they protect a single Uvicorn worker.
A multi-process or multi-host deployment must move the same counters to a
shared store (Redis) so every worker sees one budget per client. That is the
only reason this is not production-grade on its own.
"""

import threading
import time
from collections.abc import Callable

from fastapi import Depends, Request

from app.core.config import get_settings
from app.core.exceptions import AppError


class TooManyRequestsError(AppError):
    """The client sent too many requests inside the allowed window."""

    status_code = 429
    default_message = "Too many requests. Please try again later."


_LOCK = threading.Lock()
_HITS: dict[str, list[float]] = {}
_PRUNE_THRESHOLD = 512
_MAX_IDLE_SECONDS = 3600


def reset_rate_limits() -> None:
    """Clear every counter. Used by the test suite."""
    with _LOCK:
        _HITS.clear()


def _client_key(request: Request, name: str) -> str:
    host = request.client.host if request.client is not None else "unknown"
    return f"{name}:{host}"


def _prune(now: float) -> None:
    stale = [
        key
        for key, hits in _HITS.items()
        if not hits or now - hits[-1] > _MAX_IDLE_SECONDS
    ]
    for key in stale:
        _HITS.pop(key, None)


def rate_limit(name: str, limit: int, window_seconds: int) -> Callable[..., None]:
    """Return a dependency that allows `limit` requests per window per client."""

    def dependency(request: Request) -> None:
        if not get_settings().rate_limit_enabled:
            return

        now = time.monotonic()
        key = _client_key(request, name)

        with _LOCK:
            if len(_HITS) > _PRUNE_THRESHOLD:
                _prune(now)

            hits = [
                stamp
                for stamp in _HITS.get(key, ())
                if now - stamp < window_seconds
            ]

            if len(hits) >= limit:
                raise TooManyRequestsError()

            hits.append(now)
            _HITS[key] = hits

    return Depends(dependency)


# Named budgets for the endpoints that are worth protecting.
auth_login_limit = rate_limit("auth-login", limit=10, window_seconds=60)
auth_register_limit = rate_limit("auth-register", limit=10, window_seconds=60)
auth_email_limit = rate_limit("auth-email", limit=5, window_seconds=60)
admin_email_test_limit = rate_limit("admin-email-test", limit=3, window_seconds=600)
reservation_limit = rate_limit("reservations", limit=20, window_seconds=60)
payment_limit = rate_limit("payments", limit=20, window_seconds=60)
subscription_limit = rate_limit("subscriptions", limit=10, window_seconds=60)
ai_limit = rate_limit("ai", limit=10, window_seconds=60)
checkin_limit = rate_limit("checkin", limit=240, window_seconds=60)
offline_sync_limit = rate_limit("offline-sync", limit=10, window_seconds=60)
upload_limit = rate_limit("uploads", limit=20, window_seconds=60)
refund_limit = rate_limit("refunds", limit=10, window_seconds=60)
