from fastapi import APIRouter, Request, status

from app.core.dependencies import DbSession
from app.routes.responses import BAD_REQUEST
from app.schemas.payments import WebhookResponse
from app.services import payment_service

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.post(
    "/webhook/paystack",
    response_model=WebhookResponse,
    summary="Paystack webhook (TEST MODE)",
    description=(
        "Paystack calls this endpoint after a test transaction or refund. "
        "The request is accepted only when its `x-paystack-signature` header "
        "matches an HMAC-SHA512 of the raw body using "
        "`PAYSTACK_WEBHOOK_SECRET`. If that secret is not configured every "
        "event is rejected: an unverified notification can never fulfil an "
        "order. Repeated events are de-duplicated. Successful charges are "
        "re-verified with Paystack before tickets are issued or a subscription "
        "is activated."
    ),
    responses={**BAD_REQUEST, 401: {"description": "Missing or invalid signature"}},
    status_code=status.HTTP_200_OK,
)
async def paystack_webhook(request: Request, db: DbSession):
    raw_body = await request.body()
    signature = request.headers.get("x-paystack-signature")

    return payment_service.process_webhook(db, raw_body, signature)
