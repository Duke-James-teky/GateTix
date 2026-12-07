from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile

from app.core.config import get_settings
from app.core.dependencies import AdminUser, DbSession, require_admin
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.rate_limit import admin_email_test_limit, upload_limit
from app.models.event import Event
from app.models.enums import ApplicationStatus, EventStatus, OrderStatus, UserRole
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.admin import (
    AdminActivityRead,
    AdminAnalyticsRead,
    AdminCommunityRead,
    AdminCommunityVisibilityUpdate,
    AdminCheckinDeviceRead,
    AdminCheckinDeviceUpdate,
    AdminSessionRead,
    AdminSessionRevokeResponse,
    AdminUserUpdate,
    EventArtworkRead,
    EventArtworkUpdate,
    EventModeration,
    OrganiserDecision,
    PlatformStats,
)
from app.schemas.event import EventRead
from app.schemas.insights import AdminInsights
from app.schemas.order import OrderRead
from app.schemas.organiser import OrganiserApplicationRead
from app.schemas.pagination import Page
from app.schemas.payments import RefundDecision, RefundRequestRead
from app.schemas.user import UserRead
from app.services import admin_service, email_service, insights_service, organiser_service
from app.services import refund_service
from app.utils.pagination import PageQuery

router = APIRouter(prefix="/admin", tags=["Admin"])


def _admin_event(event_id: int, admin: AdminUser, db: DbSession) -> Event:
    """Allow an admin to target any event for moderation and curation."""
    event = db.get(Event, event_id)
    if event is None:
        raise NotFoundError("Event not found")
    return event


@router.get(
    "/organisers",
    response_model=Page[OrganiserApplicationRead],
    summary="List organiser applications",
    description=(
        "Admin only. Oldest first, one page at a time. Use `status=pending` to "
        "see the applications waiting for a decision. The `id` of each one is "
        "what the approve or reject endpoint needs."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_applications(
    db: DbSession,
    page_params: PageQuery,
    status: Annotated[
        ApplicationStatus | None,
        Query(description="Only applications with this status"),
    ] = None,
):
    return organiser_service.list_applications(db, page_params, status)


@router.patch(
    "/organisers/{application_id}",
    response_model=OrganiserApplicationRead,
    summary="Approve or reject an organiser application",
    description=(
        "Admin only. `application_id` is the id of the **application**, not "
        "the user. Approving turns the applicant into an organiser straight "
        "away and notifies them. A decision is final."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def decide_organiser(
    application_id: int, decision: OrganiserDecision, admin: AdminUser, db: DbSession
):
    return organiser_service.review_application(db, application_id, admin, decision)


@router.get(
    "/events",
    response_model=Page[EventRead],
    summary="List events",
    description="Admin only. Soonest first, filterable by status.",
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_events(
    db: DbSession,
    page_params: PageQuery,
    status: Annotated[
        EventStatus | None, Query(description="Only events with this status")
    ] = None,
):
    return admin_service.list_events(db, page_params, status)


@router.patch(
    "/events/{event_id}",
    response_model=EventRead,
    summary="Suspend or restore an event",
    description=(
        "Admin only. `suspended` hides a published event and blocks new "
        "reservations. `published` restores a suspended event. The organiser "
        "is notified and the action is recorded in the admin activity log."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def moderate_event(
    event_id: int,
    decision: EventModeration,
    admin: AdminUser,
    db: DbSession,
):
    return admin_service.moderate_event(db, event_id, decision, admin)


@router.get(
    "/users",
    response_model=Page[UserRead],
    summary="List user accounts",
    description=(
        "Admin only. Filter by role, active state or search the name and "
        "email. Passwords and tokens are never returned."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_users(
    db: DbSession,
    page_params: PageQuery,
    role: Annotated[UserRole | None, Query(description="Only this role")] = None,
    is_active: Annotated[
        bool | None, Query(description="Only active or only deactivated accounts")
    ] = None,
    search: Annotated[
        str | None, Query(max_length=120, description="Part of a name or email")
    ] = None,
):
    return admin_service.list_users(
        db,
        page_params,
        role=role,
        is_active=is_active,
        search=search,
    )


@router.patch(
    "/users/{user_id}",
    response_model=UserRead,
    summary="Activate or deactivate an account",
    description=(
        "Admin only. Deactivating an account also revokes every one of its "
        "sessions. You cannot deactivate your own account."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def update_user(
    user_id: int,
    data: AdminUserUpdate,
    admin: AdminUser,
    db: DbSession,
):
    return admin_service.set_user_active(db, user_id, admin, data)


@router.get(
    "/orders",
    response_model=Page[OrderRead],
    summary="List orders",
    description="Admin only. Newest first, filterable by status.",
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_orders(
    db: DbSession,
    page_params: PageQuery,
    status: Annotated[
        OrderStatus | None, Query(description="Only orders with this status")
    ] = None,
):
    return admin_service.list_orders(db, page_params, status)


@router.get(
    "/refunds",
    response_model=Page[RefundRequestRead],
    summary="List refund requests",
    description=(
        "Admin only. Newest first, filterable by status. Provider references "
        "and statuses are shown separately from the local status."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_refunds(
    db: DbSession,
    page_params: PageQuery,
    status: Annotated[
        str | None,
        Query(
            description=(
                "pending, approved, rejected, processing, successful or failed"
            )
        ),
    ] = None,
):
    return refund_service.list_all_refund_requests(db, page_params, status)


@router.patch(
    "/refunds/{refund_id}",
    response_model=RefundRequestRead,
    summary="Approve or reject a refund request",
    description=(
        "Admin only. Approving refunds the Paystack test payment and voids the "
        "order's tickets. A refund the provider has not finished yet stays "
        "`processing` until a signed webhook confirms it."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def decide_refund(
    refund_id: int,
    decision: RefundDecision,
    admin: AdminUser,
    db: DbSession,
):
    return refund_service.decide_refund_request(db, refund_id, admin, decision)


@router.get(
    "/activity",
    response_model=list[AdminActivityRead],
    summary="Recent administrative actions",
    description=(
        "Admin only. The newest administrative actions first, for review. "
        "No passwords, tokens or payment secrets are recorded."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def recent_activity(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    action: Annotated[str | None, Query(max_length=80)] = None,
    target_type: Annotated[str | None, Query(max_length=40)] = None,
    actor_id: Annotated[int | None, Query(gt=0)] = None,
):
    return admin_service.list_activity(
        db,
        limit,
        action=action,
        target_type=target_type,
        actor_id=actor_id,
    )


@router.get(
    "/stats",
    response_model=PlatformStats,
    summary="Platform statistics",
    description=(
        "Admin only. Total events, tickets sold and revenue per currency in "
        "minor units. Tickets and revenue count paid orders only, so refunds "
        "are excluded."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def platform_stats(db: DbSession):
    return admin_service.get_platform_stats(db)


@router.get(
    "/events/{event_id}/artwork",
    response_model=EventArtworkRead,
    summary="View event artwork and verification state",
    description=(
        "Admin only. Returns the current artwork URL, credit, official flag and"
        " verification state for one event, without exposing any other management "
        "fields."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def view_event_artwork(event_id: int, admin: AdminUser, db: DbSession) -> EventArtworkRead:
    event = _admin_event(event_id, admin, db)
    # The stored column is ``flyer_credit``; the artwork view names it
    # ``poster_credit`` so clients never have to know the older column name.
    return EventArtworkRead(
        id=event.id,
        poster_url=event.poster_url,
        poster_credit=event.flyer_credit,
        flyer_is_official=event.flyer_is_official,
        verification_status=event.verification_status,
        last_verified_at=event.last_verified_at,
    )


@router.put(
    "/events/{event_id}/artwork",
    response_model=EventRead,
    summary="Upload or edit event artwork",
    description=(
        "Admin only. Upload a new artwork for the event, replace an existing one,"
        " attach or change an artwork credit, mark the artwork as official, and/or"
        " set the art-verification status. Uploaded images are validated and stored"
        " through Cloudinary; an external URL may also be set directly. This does"
        " not change the event's title, venue, dates, prices or registration links."
    ),
    dependencies=[Depends(require_admin), upload_limit],
    responses={
        **BAD_REQUEST,
        **UNAUTHORIZED,
        **FORBIDDEN,
        **NOT_FOUND,
        503: {"description": "Image storage is not configured"},
    },
)
async def set_event_artwork(
    event_id: int,
    admin: AdminUser,
    db: DbSession,
    poster_url: Annotated[str | None, Form(max_length=512)] = None,
    poster_credit: Annotated[str | None, Form(max_length=255)] = None,
    flyer_is_official: Annotated[bool | None, Form()] = None,
    verification_status: Annotated[str | None, Form(max_length=32)] = None,
    file: UploadFile | None = File(
        default=None, description="Optional artwork image"
    ),
) -> EventRead:
    """Upload or replace artwork and record its credit and verification state.

    Every field is optional: send only what is changing. An uploaded image is
    validated and stored through Cloudinary and replaces any previous artwork.
    """
    update = EventArtworkUpdate(
        poster_url=poster_url,
        poster_credit=poster_credit,
        flyer_is_official=flyer_is_official,
        verification_status=verification_status,
    )

    if file is None and not (
        (update.poster_url or "").strip()
        or update.poster_credit is not None
        or update.flyer_is_official is not None
        or update.verification_status is not None
    ):
        raise BadRequestError(
            "Upload an image or provide an artwork field to update"
        )

    data: bytes | None = None
    content_type: str | None = None

    if file is not None:
        data = await file.read(get_settings().media_max_upload_bytes + 1)
        content_type = file.content_type

    event = admin_service.set_event_artwork(
        db, event_id, data, content_type, update, admin
    )
    return EventRead.model_validate(event)


@router.delete(
    "/events/{event_id}/artwork",
    response_model=EventRead,
    summary="Remove event artwork",
    description=(
        "Admin only. Removes the event's artwork from the database and from"
        " Cloudinary."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def delete_event_artwork(event_id: int, admin: AdminUser, db: DbSession) -> EventRead:
    event = admin_service.remove_event_artwork(db, event_id, admin)
    return EventRead.model_validate(event)


@router.get(
    "/insights",
    response_model=AdminInsights,
    summary="Platform analytics",
    description=(
        "Admin only. Accounts, events, communities, ticket sales, paid revenue "
        "per currency and refund statuses. Also available at `/insights/admin`."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def admin_insights_endpoint(db: DbSession):
    return insights_service.admin_insights(db)



@router.get(
    "/analytics",
    response_model=AdminAnalyticsRead,
    summary="Daily ticket-sales and check-in analytics",
    description=(
        "Admin only. Returns a complete daily series for the requested number "
        "of days. Paid revenue is grouped by currency and never mixed across "
        "currencies. All calendar days use the Africa/Lagos timezone."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def platform_analytics(
    db: DbSession,
    days: Annotated[int, Query(ge=7, le=365)] = 30,
):
    return admin_service.get_admin_analytics(db, days=days)



@router.get(
    "/communities",
    response_model=Page[AdminCommunityRead],
    summary="List communities and event series",
    description="Admin only. Lists community and recurring-series records with owner and active-member counts.",
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_communities(
    db: DbSession,
    page_params: PageQuery,
    is_public: bool | None = Query(default=None),
):
    return admin_service.list_communities(db, page_params, is_public=is_public)


@router.patch(
    "/communities/{community_id}/visibility",
    response_model=AdminCommunityRead,
    summary="Change community visibility",
    description="Admin only. Hides or restores a community. Membership records are preserved and the owner is notified.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def set_community_visibility(
    community_id: int,
    data: AdminCommunityVisibilityUpdate,
    admin: AdminUser,
    db: DbSession,
):
    return admin_service.set_community_visibility(
        db, community_id, admin, data.is_public
    )


@router.get(
    "/checkin-devices",
    response_model=Page[AdminCheckinDeviceRead],
    summary="List check-in devices across the platform",
    description="Admin only. Device keys and hashes are never returned.",
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_checkin_devices(
    db: DbSession,
    page_params: PageQuery,
    is_active: bool | None = Query(default=None),
):
    return admin_service.list_checkin_devices(db, page_params, is_active=is_active)


@router.patch(
    "/checkin-devices/{device_id}",
    response_model=AdminCheckinDeviceRead,
    summary="Activate or revoke a check-in device",
    description="Admin only. Revoking a device immediately prevents further offline scan uploads with its key. Previously synced scans remain recorded.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def update_checkin_device(
    device_id: int,
    data: AdminCheckinDeviceUpdate,
    admin: AdminUser,
    db: DbSession,
):
    return admin_service.set_checkin_device_active(db, device_id, admin, data)


@router.get(
    "/sessions",
    response_model=Page[AdminSessionRead],
    summary="List active user sessions",
    description="Admin only. Lists active sessions without exposing refresh tokens or hashes.",
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_active_sessions(db: DbSession, page_params: PageQuery):
    return admin_service.list_active_sessions(db, page_params)


@router.post(
    "/users/{user_id}/revoke-sessions",
    response_model=AdminSessionRevokeResponse,
    summary="Sign a user out of all devices",
    description="Admin only. Revokes every currently active session for the selected user and records the action.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def revoke_user_sessions(
    user_id: int,
    admin: AdminUser,
    db: DbSession,
):
    return admin_service.revoke_user_sessions(db, user_id, admin)


@router.get(
    "/email/status",
    summary="Inspect transactional email delivery configuration",
    description=(
        "Admin only. Reports whether the configured email provider is ready. "
        "Secret values and full credentials are never returned."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def email_delivery_status(admin: AdminUser):
    return email_service.email_delivery_status()


@router.post(
    "/email/test",
    summary="Send a test email to the signed-in administrator",
    description=(
        "Admin only. Sends a single diagnostic message to the authenticated "
        "administrator's own account email. The endpoint does not accept an "
        "arbitrary recipient address."
    ),
    dependencies=[admin_email_test_limit],
    responses={**UNAUTHORIZED, **FORBIDDEN, 503: {"description": "Email provider rejected or could not accept the test message"}},
)
def send_admin_email_test(admin: AdminUser):
    email_service.send_email(
        recipient=admin.email,
        subject="GateTix email delivery test",
        body=(
            f"Hello {admin.name},\n\n"
            "This is a diagnostic email sent from the GateTix administration "
            "control centre. Your configured email provider accepted the "
            "message for delivery.\n\n"
            "GateTix Team"
        ),
        cta_label="Open GateTix",
        cta_url=get_settings().frontend_base_url.rstrip("/") + "/admin",
        eyebrow="Email delivery test",
        headline="Your email provider is responding.",
    )
    status = email_service.email_delivery_status()
    return {
        "accepted": True,
        "provider": status["provider"],
        "message": "The email provider accepted the test message for delivery.",
    }
