from fastapi import APIRouter, status
from fastapi.responses import Response

from app.core.dependencies import BuyerUser, DbSession, OwnedEvent
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.order import OrderWithTickets
from app.schemas.pagination import Page
from app.schemas.waitlist import (
    MyWaitlistEntryRead,
    WaitlistEntryRead,
    WaitlistJoin,
)
from app.services import waitlist_service
from app.utils.pagination import PageQuery

router = APIRouter(tags=["Waitlist"])


@router.post(
    "/events/{event_id}/waitlist",
    response_model=MyWaitlistEntryRead,
    status_code=status.HTTP_201_CREATED,
    summary="Join an event waitlist",
    description=(
        "Ticket holders. Only available for a sold-out tier whose sales have "
        "started but not ended. One entry per user per tier."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def join_waitlist(
    event_id: int,
    data: WaitlistJoin,
    buyer: BuyerUser,
    db: DbSession,
):
    entry = waitlist_service.join_waitlist(db, buyer, event_id, data)

    return MyWaitlistEntryRead(
        id=entry.id,
        event_id=entry.event_id,
        tier_id=entry.tier_id,
        user_id=entry.user_id,
        quantity=entry.quantity,
        status=entry.status,
        offered_until=entry.offered_until,
        created_at=entry.created_at,
        position=waitlist_service.position_for(db, entry),
    )


@router.get(
    "/waitlist/me",
    response_model=list[MyWaitlistEntryRead],
    summary="List my waitlist entries",
    description="Your own active waitlist entries with your place in each queue.",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def my_waitlist(buyer: BuyerUser, db: DbSession):
    return [
        MyWaitlistEntryRead(
            id=entry.id,
            event_id=entry.event_id,
            tier_id=entry.tier_id,
            user_id=entry.user_id,
            quantity=entry.quantity,
            status=entry.status,
            offered_until=entry.offered_until,
            created_at=entry.created_at,
            position=position,
        )
        for entry, position in waitlist_service.my_entries(db, buyer)
    ]


@router.delete(
    "/waitlist/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Leave a waitlist",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def leave_waitlist(entry_id: int, buyer: BuyerUser, db: DbSession):
    waitlist_service.leave_waitlist(db, buyer, entry_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/waitlist/{entry_id}/claim",
    response_model=OrderWithTickets,
    status_code=status.HTTP_201_CREATED,
    summary="Claim an offered waitlist place",
    description=(
        "Creates a normal reservation for the offered quantity. If the last "
        "tickets were taken first, this fails with `Sold out` and the offer "
        "stays open until it expires."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def claim_offer(entry_id: int, buyer: BuyerUser, db: DbSession):
    return waitlist_service.claim_offer(db, buyer, entry_id)


@router.get(
    "/events/{event_id}/waitlist",
    response_model=Page[WaitlistEntryRead],
    summary="List an event's waitlist",
    description="Owning organiser only, in queue order.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def event_waitlist(
    event: OwnedEvent,
    db: DbSession,
    page_params: PageQuery,
):
    return waitlist_service.event_waitlist(db, event, page_params)
