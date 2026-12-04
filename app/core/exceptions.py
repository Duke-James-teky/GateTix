from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base class for every error our services raise on purpose.

    ``headers`` lets an error add response headers (for example ``Retry-After``
    on a cooldown) and ``extra`` adds machine-readable fields next to
    ``detail`` so the frontend can react without parsing prose.
    """

    status_code: int = 400
    default_message: str = "Bad request"

    def __init__(
        self,
        message: str | None = None,
        *,
        headers: dict[str, str] | None = None,
        extra: dict[str, object] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.headers = headers or {}
        self.extra = extra or {}
        super().__init__(self.message)


class BadRequestError(AppError):
    status_code = 400
    default_message = "Bad request"


class UnauthorizedError(AppError):
    status_code = 401
    default_message = "Not authenticated"


class ForbiddenError(AppError):
    status_code = 403
    default_message = "You do not have permission to do this"


class NotFoundError(AppError):
    status_code = 404
    default_message = "Not found"


class ConflictError(AppError):
    status_code = 409
    default_message = "Conflict with the current state of the resource"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the handler that turns AppError into a JSON response."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        headers = dict(exc.headers)

        if exc.status_code == 401:
            headers.setdefault("WWW-Authenticate", "Bearer")

        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, **exc.extra},
            headers=headers or None,
        )