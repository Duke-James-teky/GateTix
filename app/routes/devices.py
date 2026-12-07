from fastapi import APIRouter, status
from fastapi.responses import Response

from app.core.rate_limit import offline_sync_limit
from app.core.dependencies import (
    CheckInEvent,
    CurrentUser,
    DbSession,
    EventManageAccess,
    EventReportAccess,
)
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.device import (
    DeviceCreate,
    DeviceRead,
    DeviceRegistration,
    OfflineScanRead,
    OfflineSyncRequest,
    OfflineSyncSummary,
)
from app.schemas.pagination import Page
from app.services import device_service
from app.utils.pagination import PageQuery

router = APIRouter(tags=["Check-in devices"])


@router.post(
    "/events/{event_id}/check-in/devices",
    response_model=DeviceRegistration,
    status_code=status.HTTP_201_CREATED,
    summary="Register a check-in device",
    description=(
        "The event organiser or an accepted Manager. The device key is "
        "returned exactly once and only its hash is stored, so keep it on "
        "the device. Use it for offline scan uploads."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def register_device(
    data: DeviceCreate,
    event: EventManageAccess,
    actor: CurrentUser,
    db: DbSession,
):
    device, device_key = device_service.register_device(db, event, actor, data)

    return DeviceRegistration(
        id=device.id,
        event_id=device.event_id,
        user_id=device.user_id,
        label=device.label,
        is_active=device.is_active,
        last_synced_at=device.last_synced_at,
        created_at=device.created_at,
        device_key=device_key,
    )


@router.get(
    "/events/{event_id}/check-in/devices",
    response_model=list[DeviceRead],
    summary="List check-in devices",
    description="The event organiser or an accepted Manager.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def list_devices(event: EventManageAccess, db: DbSession):
    return device_service.list_devices(db, event)


@router.delete(
    "/events/{event_id}/check-in/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a check-in device",
    description=(
        "The event organiser or an accepted Manager. The device key stops "
        "working immediately; scans it already uploaded stay recorded."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def revoke_device(event: EventManageAccess, device_id: int, db: DbSession):
    device_service.revoke_device(db, event, device_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/events/{event_id}/check-in/sync",
    response_model=OfflineSyncSummary,
    summary="Upload offline scans from a device",
    dependencies=[offline_sync_limit],
    description=(
        "The organiser, an accepted Manager or Check-in Staff. Every scan is "
        "applied once: a repeated `client_scan_id` is ignored, and a ticket "
        "that was already checked in becomes a `conflict` instead of being "
        "overwritten."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def sync_offline_scans(
    data: OfflineSyncRequest,
    event: CheckInEvent,
    actor: CurrentUser,
    db: DbSession,
):
    return device_service.sync_offline_scans(db, event, actor, data)


@router.get(
    "/events/{event_id}/check-in/scans",
    response_model=Page[OfflineScanRead],
    summary="List uploaded offline scans",
    description=(
        "The organiser, an accepted Manager or accepted Finance crew member. "
        "Newest first, one page at a time."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def list_offline_scans(
    event: EventReportAccess,
    db: DbSession,
    page_params: PageQuery,
):
    return device_service.list_offline_scans(db, event, page_params)
