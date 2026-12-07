"""Membership subscriptions, AI credit summaries and admin controls."""

from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.dependencies import AdminUser, CurrentUser, DbSession
from app.core.exceptions import ConflictError, NotFoundError
from app.core.rate_limit import ai_limit, subscription_limit
from app.models.subscriptions import (
    AiUsageRecord,
    SubscriptionPayment,
    SubscriptionPlan,
    UserSubscription,
)
from app.models.user import User
from app.schemas.subscriptions import (
    AdminSubscriptionRead,
    AiReply,
    ConciergeRequest,
    CancelSubscriptionRequest,
    CreditSummary,
    CreditAdjustment,
    PlanCreate,
    PlanRead,
    PlanUpdate,
    MembershipOverview,
    StartSubscriptionRequest,
    StartSubscriptionResponse,
    SubscriptionPaymentRead,
    SubscriptionRead,
    SubscriptionRevenueRead,
    UsageRead,
    VerifySubscriptionRequest,
)
from app.services import ai_service, subscription_service
from app.services.subscription_seed import ensure_default_plans
from app.services.ai_service import AIProviderUnavailableError
from app.services.audit_service import record_admin_action


router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])
admin_router = APIRouter(prefix="/admin/subscriptions", tags=["Admin subscriptions"])


class AdminSubscriptionStatusRequest(BaseModel):
    status: Literal["active", "suspended"]


@router.get("/plans", response_model=list[PlanRead], summary="List available plans")
def list_plans(
    db: DbSession,
    audience: Literal["attendee", "organiser"] | None = None,
):
    """Public plan catalogue. Inactive plans are never shown here."""
    return subscription_service.list_plans(db, audience)


@router.get("/me", response_model=MembershipOverview, summary="My membership and organiser entitlements")
def my_membership(current_user: CurrentUser, db: DbSession):
    return subscription_service.overview(db, current_user)


@router.get("/history", response_model=list[SubscriptionRead])
def my_subscription_history(current_user: CurrentUser, db: DbSession):
    return subscription_service.history(db, current_user.id)


@router.get("/payments", response_model=list[SubscriptionPaymentRead])
def my_subscription_payments(current_user: CurrentUser, db: DbSession):
    return subscription_service.payments(db, current_user.id)


@router.get("/credits/{audience}", response_model=CreditSummary)
def my_ai_credits(
    audience: Literal["attendee", "organiser"],
    current_user: CurrentUser,
    db: DbSession,
):
    return subscription_service.credits_summary(db, current_user, audience)


@router.get("/usage", response_model=list[UsageRead])
def my_ai_usage(
    current_user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=100),
):
    return subscription_service.usage(db, current_user.id, limit)



@router.post("/ai/concierge", response_model=AiReply, dependencies=[ai_limit])
def ai_concierge(
    data: ConciergeRequest,
    current_user: CurrentUser,
    db: DbSession,
    audience: Literal["attendee", "organiser"] = "attendee",
):
    """AI concierge. One credit is charged only after a successful response."""
    subscription_service.assert_ai_access(db, current_user, audience)
    subscription_service.assert_ai_rate(db, current_user.id)

    conversation = []
    for item in data.history[-12:]:
        conversation.append(f"{item.role}: {item.content}")
    conversation.append(f"user: {data.message}")

    try:
        result = ai_service.generate_text(
            system_prompt=(
                "You are the GateTix event-discovery and platform-help assistant. "
                "Be clear, practical and concise. Do not invent event listings, "
                "ticket availability, prices, platform policies or payment status. "
                "If a user needs current event inventory, direct them to search "
                "the live GateTix event catalogue. Never claim to have booked or "
                "paid for anything."
            ),
            user_prompt="\n".join(conversation),
        )
    except AIProviderUnavailableError:
        subscription_service.record_ai_failure(
            db, current_user, audience, "concierge", "provider_unavailable"
        )
        raise

    credits = subscription_service.consume_credits(
        db,
        current_user,
        audience,
        "concierge",
        1,
        provider=result.get("provider", ""),
        model=result.get("model", ""),
        prompt_tokens=result.get("prompt_tokens"),
        completion_tokens=result.get("completion_tokens"),
    )
    return AiReply(
        reply=result["text"],
        events=[],
        credits=credits,
        provider=result.get("provider", ""),
    )

@router.post(
    "/start",
    response_model=StartSubscriptionResponse,
    dependencies=[subscription_limit],
)
def start_subscription(
    data: StartSubscriptionRequest,
    current_user: CurrentUser,
    db: DbSession,
):
    return subscription_service.start_subscription(
        db, current_user, data.plan_code, data.billing_period
    )


@router.post(
    "/verify",
    response_model=SubscriptionRead,
    dependencies=[subscription_limit],
)
def verify_subscription_payment(
    data: VerifySubscriptionRequest,
    current_user: CurrentUser,
    db: DbSession,
):
    return subscription_service.verify_subscription_payment(
        db, current_user, data.reference
    )


@router.post("/{subscription_id}/cancel", response_model=SubscriptionRead)
def cancel_subscription(
    subscription_id: int,
    current_user: CurrentUser,
    db: DbSession,
    data: CancelSubscriptionRequest = CancelSubscriptionRequest(),
):
    return subscription_service.cancel_subscription(
        db, current_user, subscription_id, immediate=data.immediate
    )


@router.post(
    "/{subscription_id}/renew",
    response_model=StartSubscriptionResponse,
    dependencies=[subscription_limit],
)
def renew_subscription(
    subscription_id: int,
    current_user: CurrentUser,
    db: DbSession,
):
    return subscription_service.renew_subscription(db, current_user, subscription_id)


# ---------------------------------------------------------------- admin


@admin_router.get("/plans", response_model=list[PlanRead])
def admin_list_plans(admin: AdminUser, db: DbSession):
    return subscription_service.list_plans(db, include_inactive=True)


@admin_router.post("/plans", response_model=PlanRead, status_code=201)
def admin_create_plan(data: PlanCreate, admin: AdminUser, db: DbSession):
    if data.code in {"attendee_free", "organiser_starter"}:
        raise ConflictError("That plan code is reserved for a built-in free plan")
    if db.scalar(select(SubscriptionPlan.id).where(SubscriptionPlan.code == data.code)):
        raise ConflictError("A plan with this code already exists")

    values = data.model_dump()
    if values["annual_price_minor"] is None:
        values["annual_price_minor"] = values["price_minor"]

    plan = SubscriptionPlan(**values)
    db.add(plan)
    record_admin_action(
        db, actor_id=admin.id, action="subscription.plan_created",
        target_type="subscription_plan", details={"code": plan.code, "audience": plan.audience}
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A plan with this code already exists") from None
    db.refresh(plan)
    return plan


@admin_router.patch("/plans/{plan_id}", response_model=PlanRead)
def admin_update_plan(
    plan_id: int, data: PlanUpdate, admin: AdminUser, db: DbSession
):
    plan = db.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise NotFoundError("Subscription plan not found")

    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    if plan.code in {"attendee_free", "organiser_starter"}:
        protected = {
            "price_minor",
            "annual_price_minor",
            "ai_credits_monthly",
            "capabilities",
            "rank",
            "is_active",
        }
        if protected.intersection(changes):
            raise ConflictError(
                "Built-in free plans must remain free and active. "
                "Their price, AI credits, capabilities, rank and active state "
                "cannot be changed."
            )
    for key, value in changes.items():
        setattr(plan, key, value)
    record_admin_action(
        db, actor_id=admin.id, action="subscription.plan_updated",
        target_type="subscription_plan", target_id=plan.id,
        details={"changed_fields": sorted(changes.keys())}
    )

    db.commit()
    db.refresh(plan)
    return plan


@admin_router.get("", response_model=list[AdminSubscriptionRead])
def admin_list_subscriptions(
    admin: AdminUser,
    db: DbSession,
    audience: Literal["attendee", "organiser"] | None = None,
    status: Literal["pending", "active", "cancelled", "expired", "suspended"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    statement = (
        select(UserSubscription, User, SubscriptionPlan)
        .join(User, User.id == UserSubscription.user_id)
        .join(SubscriptionPlan, SubscriptionPlan.id == UserSubscription.plan_id)
        .order_by(UserSubscription.created_at.desc(), UserSubscription.id.desc())
        .limit(limit)
    )
    if audience:
        statement = statement.where(UserSubscription.audience == audience)
    if status:
        statement = statement.where(UserSubscription.status == status)

    rows = db.execute(statement).all()
    return [
        AdminSubscriptionRead(
            id=sub.id,
            user_id=user.id,
            user_name=user.name,
            user_email=user.email,
            plan_code=plan.code,
            plan_name=plan.name,
            audience=sub.audience,
            status=sub.status,
            billing_period=sub.billing_period,
            price_minor=sub.price_minor,
            currency=sub.currency,
            started_at=sub.started_at,
            current_period_end=sub.current_period_end,
            cancel_at_period_end=sub.cancel_at_period_end,
        )
        for sub, user, plan in rows
    ]


@admin_router.patch("/{subscription_id}/status", response_model=SubscriptionRead)
def admin_change_subscription_status(
    subscription_id: int,
    data: AdminSubscriptionStatusRequest,
    admin: AdminUser,
    db: DbSession,
):
    subscription = db.get(UserSubscription, subscription_id)
    if subscription is None:
        raise NotFoundError("Subscription not found")

    if data.status == "active":
        if subscription.status != "suspended":
            raise ConflictError("Only a suspended subscription can be resumed")
        existing = subscription_service.active_subscription(
            db, subscription.user_id, subscription.audience
        )
        if existing is not None and existing.id != subscription.id:
            raise ConflictError(
                "This user already has an active subscription for this audience"
            )

    return subscription_service.set_subscription_status(
        db, admin, subscription_id, status=data.status
    )


@admin_router.post("/credits/adjust")
def admin_adjust_credits(
    data: CreditAdjustment,
    admin: AdminUser,
    db: DbSession,
):
    return subscription_service.adjust_credits(
        db,
        admin,
        data.user_id,
        data.audience,
        data.delta,
        data.reason,
    )


@admin_router.get("/revenue", response_model=SubscriptionRevenueRead)
def admin_subscription_revenue(admin: AdminUser, db: DbSession):
    revenue_rows = db.execute(
        select(SubscriptionPayment.currency, func.coalesce(func.sum(SubscriptionPayment.amount_minor), 0))
        .where(SubscriptionPayment.status == "successful")
        .group_by(SubscriptionPayment.currency)
    ).all()
    plan_rows = db.execute(
        select(SubscriptionPlan.code, SubscriptionPlan.name, func.count(UserSubscription.id))
        .join(UserSubscription, UserSubscription.plan_id == SubscriptionPlan.id)
        .where(UserSubscription.status == "active")
        .group_by(SubscriptionPlan.id, SubscriptionPlan.code, SubscriptionPlan.name)
        .order_by(SubscriptionPlan.name)
    ).all()
    ai_requests, ai_credits = db.execute(
        select(
            func.count(AiUsageRecord.id),
            func.coalesce(func.sum(AiUsageRecord.credits_used), 0),
        )
    ).one()
    settings = get_settings()
    token_total = int(db.scalar(
        select(func.coalesce(func.sum(
            func.coalesce(AiUsageRecord.prompt_tokens, 0)
            + func.coalesce(AiUsageRecord.completion_tokens, 0)
        ), 0))
    ) or 0)
    estimated_cost = token_total * settings.ai_estimated_cost_per_1k_tokens_minor // 1000
    return SubscriptionRevenueRead(
        by_currency_minor={str(currency): int(amount or 0) for currency, amount in revenue_rows},
        successful_payments=int(db.scalar(
            select(func.count(SubscriptionPayment.id)).where(SubscriptionPayment.status == "successful")
        ) or 0),
        active_subscriptions=int(
            db.scalar(select(func.count(UserSubscription.id)).where(UserSubscription.status == "active")) or 0
        ),
        by_plan=[
            {"code": code, "name": name, "active_subscriptions": int(count)}
            for code, name, count in plan_rows
        ],
        ai_requests=int(ai_requests or 0),
        ai_credits_used=int(ai_credits or 0),
        estimated_ai_cost_minor=estimated_cost,
        estimated_cost_note=(
            "Rough estimate only; configure AI_ESTIMATED_COST_PER_1K_TOKENS_MINOR "
            "to reflect the provider and model. Zero means unknown."
        ),
    )


@admin_router.post("/seed-defaults", response_model=list[PlanRead])
def seed_default_plans(admin: AdminUser, db: DbSession):
    """Create missing free baseline plans without overwriting admin changes."""
    return ensure_default_plans(db)
