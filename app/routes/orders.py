from fastapi import APIRouter, status

from app.core.dependencies import (
    BuyerUser,
    DashboardViewerUser,
    DbSession,
    OwnOrder,
)
from app.core.exceptions import NotFoundError
from app.core.rate_limit import payment_limit, refund_limit, reservation_limit
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.order import (
    OrderCreate,
    OrderDetail,
    OrderRead,
    OrderWithTickets,
)
from app.schemas.pagination import Page
from app.schemas.payments import PaymentInitializeRead, PaymentVerifyRequest
from app.services import (
    order_service,
    payment_service,
    refund_service,
    reservation_service,
)
from app.utils.pagination import PageQuery

router = APIRouter(prefix="/orders", tags=["Orders"])


@router.post(
    "",
    response_model=OrderWithTickets,
    status_code=status.HTTP_201_CREATED,
    summary="Reserve tickets",
    dependencies=[reservation_limit],
    description=(
        "Attendees and organisers. Holds the tickets for 10 minutes while you "
        "pay. You can hold only one pending reservation per event. "
        "A free tier (price 0) skips payment: the order comes back already "
        "paid, with its tickets."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def reserve(data: OrderCreate, buyer: BuyerUser, db: DbSession):
    return reservation_service.reserve_tickets(db, buyer, data)


@router.get(
    "",
    response_model=Page[OrderRead],
    summary="List my orders",
    description="Your own orders only, newest first, one page at a time.",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_orders(
    buyer: DashboardViewerUser, db: DbSession, page_params: PageQuery
):
    return order_service.list_my_orders(db, buyer, page_params)


@router.get(
    "/{order_id}",
    response_model=OrderDetail,
    summary="Get one of my orders",
    description=(
        "Order's owner only. Includes the tickets and the latest payment "
        "attempt, so the frontend can show whether a payment is pending."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def get_order(order: OwnOrder, db: DbSession):
    return order_service.get_order_detail(db, order)


@router.post(
    "/{order_id}/payment",
    response_model=PaymentInitializeRead,
    summary="Start a Paystack payment (TEST MODE)",
    dependencies=[payment_limit],
    description=(
        "Order's owner only. Creates (or reuses) a Paystack test checkout for "
        "the order and returns the hosted checkout URL. The amount always "
        "comes from the server, never from the request. Requires "
        "`PAYMENT_MODE=test`."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def start_payment(order: OwnOrder, buyer: BuyerUser, db: DbSession):
    return payment_service.start_payment(db, order, buyer)


@router.get(
    "/{order_id}/payment",
    response_model=PaymentInitializeRead,
    summary="Check the payment of an order",
    description=(
        "Order's owner only. Returns the latest payment attempt so the "
        "frontend can poll after the buyer returns from Paystack."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def get_payment(order: OwnOrder, db: DbSession):
    summary = payment_service.order_payment_status(db, order)

    if summary is None:
        raise NotFoundError("No payment has been started for this order")

    return summary


@router.post(
    "/{order_id}/verify-payment",
    response_model=OrderWithTickets,
    summary="Verify a Paystack payment and get the tickets",
    dependencies=[payment_limit],
    description=(
        "Order's owner only. The reference is verified directly with Paystack: "
        "status, amount, currency and reference must all match the order "
        "before tickets are issued. Safe to call twice."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def verify_payment(
    data: PaymentVerifyRequest,
    order: OwnOrder,
    db: DbSession,
):
    return payment_service.verify_payment(db, order, data.reference)


@router.post(
    "/{order_id}/pay",
    response_model=OrderWithTickets,
    summary="Pay for a reservation (simulated, development only)",
    dependencies=[payment_limit],
    description=(
        "Order's owner only. Available only when `PAYMENT_MODE=simulated`. "
        "It pretends the payment succeeded, turns the reservation into a paid "
        "order and issues one ticket per seat. It refuses to run in Paystack "
        "mode, so a simulated success can never create a paid order there. "
        "If the 10 minutes have passed, the reservation expires and the "
        "payment is refused."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def pay(order: OwnOrder, db: DbSession):
    return payment_service.pay_order(db, order)


@router.post(
    "/{order_id}/refund",
    response_model=OrderRead,
    summary="Refund a paid order",
    dependencies=[refund_limit],
    description=(
        "Order's owner only. Allowed until 48 hours before the event starts. "
        "The tickets are voided and the seats go back on sale. Only paid "
        "orders can be refunded. A Paystack payment is refunded through the "
        "provider in TEST MODE, and a provider refund that is still pending "
        "stays `processing`."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def refund(order: OwnOrder, db: DbSession):
    return refund_service.refund_order(db, order)
