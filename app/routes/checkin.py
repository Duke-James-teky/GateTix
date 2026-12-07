
from fastapi import APIRouter

from app.core.dependencies import CheckInEvent, DbSession
from app.core.rate_limit import checkin_limit
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.ticket import CheckInRequest, CheckInResponse
from app.services import checkin_service


router = APIRouter(prefix="/events", tags=["Check-in"])


@router.post(
    "/{event_id}/check-in",
    response_model=CheckInResponse,
    summary="Check in a ticket by its code",
    dependencies=[checkin_limit],
    description=(
        "The event organiser and accepted Managers or Check-in Staff can "
        "check in tickets. Check-in is only available on the event day. "
        "A valid ticket is marked used. Scanning the same code twice is "
        "rejected, even if two scans arrive simultaneously. Refunded "
        "tickets cannot be checked in."
    ),
    responses={
        **BAD_REQUEST,
        **UNAUTHORIZED,
        **FORBIDDEN,
        **NOT_FOUND,
        **CONFLICT,
    },
)
def check_in(
    data: CheckInRequest,
    event: CheckInEvent,
    db: DbSession,
):
    ticket = checkin_service.check_in_ticket(
        db,
        event,
        data.code,
    )

    return {
        "message": "Ticket checked in",
        "ticket": ticket,
    }
