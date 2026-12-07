from fastapi import APIRouter, status

from app.core.dependencies import AdminUser, BuyerUser, DbSession
from app.core.rate_limit import refund_limit
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.pagination import Page
from app.schemas.payments import (
    RefundDecision,
    RefundRequestCreate,
    RefundRequestRead,
)
from app.services import refund_service
from app.utils.pagination import PageQuery

router = APIRouter(prefix="/refunds", tags=["Refunds"])


@router.post(
    "",
    response_model=RefundRequestRead,
    status_code=status.HTTP_201_CREATED,
    summary="Request a refund",
    dependencies=[refund_limit],
    description=(
        "Ticket holders and organisers. The order must be paid, its tickets "
        "unused, and the event must start more than 48 hours from now. "
        "An administrator reviews every request."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def request_refund(data: RefundRequestCreate, buyer: BuyerUser, db: DbSession):
    return refund_service.request_refund(db, buyer, data)


@router.get(
    "",
    response_model=Page[RefundRequestRead],
    summary="List my refund requests",
    description="Your own refund requests only, newest first.",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_refunds(buyer: BuyerUser, db: DbSession, page_params: PageQuery):
    return refund_service.list_my_refund_requests(db, buyer, page_params)


@router.get(
    "/{refund_id}",
    response_model=RefundRequestRead,
    summary="Get one refund request",
    description="The requester or an administrator only.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def get_refund(refund_id: int, db: DbSession, buyer: BuyerUser):
    return refund_service.get_refund_request(db, buyer, refund_id)


@router.patch(
    "/{refund_id}",
    response_model=RefundRequestRead,
    summary="Approve or reject a refund request",
    description=(
        "Admin only. Approving asks Paystack for a refund in TEST MODE and "
        "then voids the order's tickets. A provider refund that is still "
        "pending stays `processing` until a signed webhook confirms it."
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
