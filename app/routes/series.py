from fastapi import APIRouter, status

from app.core.dependencies import (
    DbSession,
    OptionalUser,
    OrganiserUser,
    OwnedEvent,
)
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.event import EventRead
from app.schemas.series import (
    SeriesCancellation,
    SeriesCreate,
    SeriesDetail,
    SeriesRead,
    SeriesUpdate,
)
from app.services import series_service

router = APIRouter(tags=["GateTix Repeat"])


def _detail(db, series) -> SeriesDetail:
    payload = SeriesRead.model_validate(series).model_dump()
    payload["occurrences"] = [
        EventRead.model_validate(occurrence)
        for occurrence in series_service.series_occurrences(db, series)
    ]

    return SeriesDetail(**payload)


@router.post(
    "/events/{event_id}/series",
    response_model=SeriesDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Repeat an event on a schedule",
    description=(
        "Owning organiser only. The event becomes the first occurrence and "
        "future occurrences are created as drafts, in the series time zone. "
        "Generating the same schedule twice never creates a duplicate."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def create_series(
    data: SeriesCreate,
    event: OwnedEvent,
    organiser: OrganiserUser,
    db: DbSession,
):
    return _detail(db, series_service.create_series(db, event, organiser, data))


@router.get(
    "/series",
    response_model=list[SeriesRead],
    summary="List my event series",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_series(organiser: OrganiserUser, db: DbSession):
    return series_service.list_my_series(db, organiser)


@router.get(
    "/series/{series_id}",
    response_model=SeriesDetail,
    summary="Get a series and its occurrences",
    description="Public series are open to everyone; private ones to their owner.",
    responses={**NOT_FOUND},
)
def get_series(series_id: int, db: DbSession, viewer: OptionalUser):
    return _detail(db, series_service.get_series(db, series_id, viewer))


@router.patch(
    "/series/{series_id}",
    response_model=SeriesRead,
    summary="Update a series",
    description=(
        "Owning organiser only. Occurrences that already exist are never "
        "deleted: use `propagate` to copy the title and description to "
        "future occurrences."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def update_series(
    series_id: int,
    data: SeriesUpdate,
    organiser: OrganiserUser,
    db: DbSession,
):
    return series_service.update_series(db, series_id, organiser, data)


@router.post(
    "/series/{series_id}/generate",
    response_model=list[EventRead],
    summary="Generate missing occurrences",
    description=(
        "Owning organiser only. Adds at most 60 future occurrences and skips "
        "any that already exist, so it is safe to call repeatedly."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def generate_occurrences(
    series_id: int,
    organiser: OrganiserUser,
    db: DbSession,
):
    return series_service.generate_occurrences(db, series_id, organiser)


@router.post(
    "/series/{series_id}/cancel-future",
    response_model=SeriesCancellation,
    summary="Cancel future draft occurrences",
    description=(
        "Owning organiser only. Published occurrences are left untouched "
        "because tickets may already be sold; cancel those individually."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def cancel_future_occurrences(
    series_id: int,
    organiser: OrganiserUser,
    db: DbSession,
):
    cancelled = series_service.cancel_future_occurrences(
        db, series_id, organiser
    )

    return SeriesCancellation(cancelled=cancelled)
