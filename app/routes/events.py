from typing import Annotated, Literal

from fastapi import APIRouter, File, Query, UploadFile, status
from pydantic import AwareDatetime

from app.core.config import get_settings
from app.core.dependencies import DbSession, OrganiserUser, OwnedEvent
from app.core.rate_limit import upload_limit
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.models.enums import EventStatus
from app.schemas.event import (
    EventAnnouncementCreate,
    EventAnnouncementRead,
    EventCreate,
    EventDetail,
    EventOrderRead,
    EventRead,
    EventUpdate,
)
from app.schemas.pagination import Page
from app.schemas.ticket_tier import TierCreate, TierRead
from app.services import event_service, refund_service, tier_service
from app.utils.pagination import PageQuery

router = APIRouter(prefix="/events", tags=["Events"])


@router.get(
    "",
    response_model=Page[EventRead],
    summary="Browse events",
    description=(
        "Open to everyone. Lists published public events one page at a time. "
        "Use `period=upcoming` (default), `period=past` for the archive, or "
        "`period=all`. Unlisted events are reachable only by their direct "
        "link. Filter by city, category and start-time range. City and "
        "category match the whole word, ignoring capital "
        "letters. Write times in UTC with a Z, for example "
        "`2027-01-01T00:00:00Z`."
    ),
    responses={**BAD_REQUEST},
)
def list_events(
    db: DbSession,
    page_params: PageQuery,
    city: Annotated[
        str | None, Query(description="Only events in this city", examples=["Lagos"])
    ] = None,
    category: Annotated[
        str | None, Query(description="Only events in this category", examples=["music"])
    ] = None,
    period: Annotated[
        Literal["upcoming", "past", "all"],
        Query(description="Upcoming events (default), the past archive, or all events"),
    ] = "upcoming",
    starts_after: Annotated[
        AwareDatetime | None,
        Query(description="Only events starting at or after this time", examples=["2027-01-01T00:00:00Z"]),
    ] = None,
    starts_before: Annotated[
        AwareDatetime | None,
        Query(description="Only events starting at or before this time", examples=["2027-12-31T23:59:59Z"]),
    ] = None,
):
    return event_service.list_events(
        db, page_params, city, category, period, starts_after, starts_before
    )


@router.get(
    "/mine",
    response_model=Page[EventRead],
    summary="List my events as an organiser",
    description=(
        "Organisers only. Every event you own, drafts and cancelled events "
        "included, newest event date first. Optionally filter by status."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_events(
    organiser: OrganiserUser,
    db: DbSession,
    page_params: PageQuery,
    status: Annotated[
        EventStatus | None, Query(description="Only events with this status")
    ] = None,
):
    return event_service.list_my_events(db, organiser, page_params, status)


@router.post(
    "",
    response_model=EventRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft event",
    description=(
        "Organisers only. The event starts as a draft and is invisible to "
        "attendees until published."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def create_event(data: EventCreate, organiser: OrganiserUser, db: DbSession):
    return event_service.create_event(db, organiser, data)


@router.get(
    "/{event_id}",
    response_model=EventDetail,
    summary="Get one event with its ticket tiers",
    description=(
        "Open to everyone. Only published events are visible. Each tier shows "
        "how many tickets remain."
    ),
    responses={**NOT_FOUND},
)
def get_event(event_id: int, db: DbSession):
    return event_service.get_public_event(db, event_id)


@router.get(
    "/{event_id}/manage",
    response_model=EventDetail,
    summary="Get one of my events for management",
    description=(
        "Owning organiser only. Returns the event and its tiers whatever the "
        "event's status, so drafts can be edited and published from the "
        "dashboard."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def get_managed_event(event: OwnedEvent, db: DbSession):
    return event_service.get_owned_event_detail(db, event)


@router.get(
    "/{event_id}/orders",
    response_model=Page[EventOrderRead],
    summary="List orders placed for one of my events",
    description=(
        "Owning organiser only. Newest first, with the attendee's name and "
        "email, the tier bought and the ticket codes in the order."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def list_event_orders(event: OwnedEvent, db: DbSession, page_params: PageQuery):
    return event_service.list_event_orders(db, event, page_params)


@router.patch(
    "/{event_id}",
    response_model=EventRead,
    summary="Update an event",
    description=(
        "Owning organiser only. Send just the fields you want to change. "
        "Cancelled and suspended events cannot be edited. Attendees with paid "
        "tickets are notified about material changes."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def update_event(data: EventUpdate, event: OwnedEvent, db: DbSession):
    return event_service.update_event(db, event, data)


@router.post(
    "/{event_id}/publish",
    response_model=EventRead,
    summary="Publish an event",
    description=(
        "Owning organiser only. The event must be a draft and have at least "
        "one ticket tier. Followers of the organiser are notified."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def publish_event(event: OwnedEvent, db: DbSession):
    return event_service.publish_event(db, event)


@router.post(
    "/{event_id}/unpublish",
    response_model=EventRead,
    summary="Unpublish an event",
    description=(
        "Owning organiser only. The event goes back to draft: it disappears "
        "from browsing and takes no new reservations, but tickets already "
        "sold stay valid."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def unpublish_event(event: OwnedEvent, db: DbSession):
    return event_service.unpublish_event(db, event)


@router.post(
    "/{event_id}/cancel",
    response_model=EventRead,
    summary="Cancel an event and refund everyone",
    description=(
        "Owning organiser only. Every paid order is refunded automatically, "
        "unpaid reservations are released, and the event is marked cancelled. "
        "This cannot be undone."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def cancel_event(event: OwnedEvent, db: DbSession):
    return refund_service.cancel_event(db, event)


@router.get(
    "/{event_id}/announcements",
    response_model=list[EventAnnouncementRead],
    summary="List an event's organiser announcements",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def list_event_announcements(event: OwnedEvent, db: DbSession):
    return event_service.list_event_announcements(db, event.id)


@router.post(
    "/{event_id}/announcements",
    response_model=EventAnnouncementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Send an in-app announcement to confirmed event registrants",
    description=(
        "Owning organiser only. Sends an in-app notification to each unique "
        "account with a confirmed order. Does not send a bulk email."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **BAD_REQUEST},
)
def send_event_announcement(
    data: EventAnnouncementCreate, event: OwnedEvent, db: DbSession
):
    return event_service.send_event_announcement(
        db, event, data.title, data.body
    )


@router.put(
    "/{event_id}/poster",
    response_model=EventRead,
    summary="Upload an event poster",
    description=(
        "Owning organiser only. JPEG, PNG or WebP within the configured size "
        "limit. The server uploads it to Cloudinary and replaces the previous "
        "poster."
    ),
    dependencies=[upload_limit],
    responses={
        **BAD_REQUEST,
        **UNAUTHORIZED,
        **FORBIDDEN,
        **NOT_FOUND,
        503: {"description": "Image storage is not configured"},
    },
)
async def upload_poster(
    event: OwnedEvent,
    db: DbSession,
    file: UploadFile = File(description="The poster image"),
):
    data = await file.read(get_settings().media_max_upload_bytes + 1)

    return event_service.set_poster(db, event, data, file.content_type)


@router.post(
    "/{event_id}/gallery",
    response_model=EventRead,
    summary="Add an additional event gallery image",
    dependencies=[upload_limit],
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, 503: {"description": "Image storage is not configured"}},
)
async def add_gallery_image(
    event: OwnedEvent,
    db: DbSession,
    file: UploadFile = File(description="One additional gallery image"),
):
    data = await file.read(get_settings().media_max_upload_bytes + 1)
    return event_service.add_gallery_image(db, event, data, file.content_type)


@router.delete(
    "/{event_id}/gallery/{image_index}",
    response_model=EventRead,
    summary="Remove an additional event gallery image",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def remove_gallery_image(
    event: OwnedEvent,
    image_index: int,
    db: DbSession,
):
    return event_service.remove_gallery_image(db, event, image_index)


@router.delete(
    "/{event_id}/poster",
    response_model=EventRead,
    summary="Remove an event poster",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def delete_poster(event: OwnedEvent, db: DbSession):
    return event_service.remove_poster(db, event)


@router.post(
    "/{event_id}/tiers",
    response_model=TierRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a ticket tier to an event",
    description=(
        "Owning organiser only. Prices are whole minor units (1 naira = 100 "
        "kobo). A price of 0 makes the tier free."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def add_tier(data: TierCreate, event: OwnedEvent, db: DbSession):
    return tier_service.add_tier(db, event, data)
