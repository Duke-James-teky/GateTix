from fastapi import APIRouter, status

from app.core.dependencies import CurrentUser, DbSession
from app.routes.responses import FORBIDDEN, NOT_FOUND, UNAUTHORIZED
from app.schemas.notification import (
    NotificationRead,
    NotificationUnreadCount,
    ReadAllResponse,
)
from app.schemas.pagination import Page
from app.services import notification_service
from app.utils.pagination import PageQuery

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get(
    "",
    response_model=Page[NotificationRead],
    summary="List my notifications",
    description=(
        "Your own notifications, newest first. `unread_only=true` filters them."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_notifications(
    user: CurrentUser,
    db: DbSession,
    page_params: PageQuery,
    unread_only: bool = False,
):
    return notification_service.list_my_notifications(
        db, user, page_params, unread_only
    )


@router.get(
    "/unread-count",
    response_model=NotificationUnreadCount,
    summary="Count my unread notifications",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def unread_count(user: CurrentUser, db: DbSession):
    return NotificationUnreadCount(
        unread=notification_service.unread_count(db, user)
    )


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationRead,
    summary="Mark one notification as read",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def mark_read(notification_id: int, user: CurrentUser, db: DbSession):
    return notification_service.mark_read(db, user, notification_id)


@router.post(
    "/read-all",
    response_model=ReadAllResponse,
    status_code=status.HTTP_200_OK,
    summary="Mark every notification as read",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def mark_all_read(user: CurrentUser, db: DbSession):
    return ReadAllResponse(
        marked_read=notification_service.mark_all_read(db, user)
    )
