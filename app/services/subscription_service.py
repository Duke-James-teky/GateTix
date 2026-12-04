"""GateTix membership and organiser subscription engine.

Everything that grants a paid capability lives here, and every check reads the
database. The frontend is never trusted: routes call these functions, which
load the live subscription, expire it when the paid period has ended, and only
then answer.

Two audiences are kept apart on purpose:

* ``attendee``  — GateTix Membership (Free, Plus, Premium, Elite)
* ``organiser`` — GateTix Organiser Plans (Starter, Growth, Pro, Business)

A subscription is only activated by ``settle_payment``, which is reached from a
Paystack-verified transaction (or the explicit development simulation). A
frontend redirect alone never activates anything.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.core.rate_limit import TooManyRequestsError
from app.models.enums import UserRole
from app.models.subscriptions import (
    AiCreditBalance,
    AiCreditLedger,
    AiUsageRecord,
    SubscriptionEvent,
    SubscriptionPayment,
    SubscriptionPlan,
    UserSubscription,
)
from app.models.user import User
from app.services import paystack_service
from app.services.audit_service import record_admin_action


logger = logging.getLogger(__name__)

ATTENDEE = "attendee"
ORGANISER = "organiser"
AUDIENCES = (ATTENDEE, ORGANISER)

FREE_PLAN_CODES = {ATTENDEE: "attendee_free", ORGANISER: "organiser_starter"}

PERIOD_DAYS = {"monthly": 30, "annual": 365}

PAYSTACK = "paystack"
SIMULATED = "simulated"


class InsufficientCreditsError(AppError):
    """The member has no AI credits left in this period."""

    status_code = 402
    default_message = "You have used all your AI credits for this billing period."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _period_days(billing_period: str) -> int:
    return PERIOD_DAYS.get(billing_period, PERIOD_DAYS["monthly"])


def _log_event(
    db: Session,
    *,
    subscription: UserSubscription | None,
    user_id: int,
    audience: str,
    event_type: str,
    detail: str = "",
    actor_id: int | None = None,
) -> None:
    db.add(
        SubscriptionEvent(
            subscription_id=subscription.id if subscription is not None else None,
            user_id=user_id,
            audience=audience,
            event_type=event_type,
            detail=detail[:2000],
            actor_id=actor_id,
        )
    )


# --------------------------------------------------------------------- plans
def list_plans(
    db: Session,
    audience: str | None = None,
    *,
    include_inactive: bool = False,
) -> list[SubscriptionPlan]:
    query = select(SubscriptionPlan)

    if audience is not None:
        if audience not in AUDIENCES:
            raise BadRequestError("audience must be attendee or organiser")
        query = query.where(SubscriptionPlan.audience == audience)

    if not include_inactive:
        query = query.where(SubscriptionPlan.is_active.is_(True))

    return list(
        db.scalars(
            query.order_by(
                SubscriptionPlan.audience,
                SubscriptionPlan.sort_order,
                SubscriptionPlan.rank,
                SubscriptionPlan.id,
            )
        )
    )


def get_plan(db: Session, code: str) -> SubscriptionPlan:
    plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.code == code))

    if plan is None:
        raise NotFoundError("Subscription plan not found")

    return plan


def free_plan(db: Session, audience: str) -> SubscriptionPlan | None:
    code = FREE_PLAN_CODES[audience]
    return db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.code == code))


def plan_price(plan: SubscriptionPlan, billing_period: str) -> int:
    if plan.price_minor == 0:
        return 0

    if billing_period == "annual":
        return (
            plan.annual_price_minor
            if plan.annual_price_minor is not None
            else plan.price_minor * 10
        )

    return plan.price_minor


# -------------------------------------------------------------- subscriptions
def active_subscription(
    db: Session, user_id: int, audience: str
) -> UserSubscription | None:
    return db.scalar(
        select(UserSubscription).where(
            UserSubscription.user_id == user_id,
            UserSubscription.audience == audience,
            UserSubscription.status == "active",
        )
    )


def expire_due(db: Session, user_id: int | None = None) -> int:
    """Move every finished paid period onto the free tier.

    Safe to call often: it only touches rows whose paid period has ended, and
    it never deletes the account, its bookings or any event data.
    """
    now = _now()
    query = select(UserSubscription).where(
        UserSubscription.status == "active",
        UserSubscription.current_period_end.is_not(None),
        UserSubscription.current_period_end <= now,
    )

    if user_id is not None:
        query = query.where(UserSubscription.user_id == user_id)

    expired = list(db.scalars(query))
    if not expired:
        return 0

    for subscription in expired:
        # If a renewal checkout was opened before the current period ended,
        # let it finish. The old access still expires now, but a verified
        # renewal can reactivate the subscription for the next paid period.
        pending_renewal = db.scalar(
            select(SubscriptionPayment.id)
            .where(
                SubscriptionPayment.subscription_id == subscription.id,
                SubscriptionPayment.status == "pending",
                SubscriptionPayment.period_start.is_not(None),
                SubscriptionPayment.period_start >= subscription.current_period_end,
            )
            .limit(1)
        )
        subscription.status = (
            "expired"
            if pending_renewal is not None or not subscription.cancel_at_period_end
            else "cancelled"
        )
        subscription.ended_at = now
        _log_event(
            db,
            subscription=subscription,
            user_id=subscription.user_id,
            audience=subscription.audience,
            event_type="expired",
            detail="Paid period ended; free-tier entitlements restored.",
        )

        balance = db.scalar(
            select(AiCreditBalance).where(
                AiCreditBalance.user_id == subscription.user_id,
                AiCreditBalance.audience == subscription.audience,
            )
        )
        if balance is not None:
            balance.allowance = 0
            balance.used = 0
            balance.adjusted = 0
            balance.period_start = now
            balance.period_end = None

    db.commit()
    return len(expired)


def _end_active(
    db: Session,
    user_id: int,
    audience: str,
    *,
    keep_id: int | None = None,
    reason: str,
    actor_id: int | None = None,
) -> None:
    rows = db.scalars(
        select(UserSubscription).where(
            UserSubscription.user_id == user_id,
            UserSubscription.audience == audience,
            UserSubscription.status == "active",
        )
    )

    for row in rows:
        if keep_id is not None and row.id == keep_id:
            continue
        row.status = "cancelled"
        row.ended_at = _now()
        _log_event(
            db,
            subscription=row,
            user_id=user_id,
            audience=audience,
            event_type="ended",
            detail=reason,
            actor_id=actor_id,
        )


def _ensure_balance(db: Session, user_id: int, audience: str) -> AiCreditBalance:
    balance = db.scalar(
        select(AiCreditBalance)
        .where(
            AiCreditBalance.user_id == user_id,
            AiCreditBalance.audience == audience,
        )
        .with_for_update()
    )

    if balance is None:
        balance = AiCreditBalance(
            user_id=user_id,
            audience=audience,
            allowance=0,
            used=0,
            adjusted=0,
        )
        db.add(balance)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            balance = db.scalar(
                select(AiCreditBalance)
                .where(
                    AiCreditBalance.user_id == user_id,
                    AiCreditBalance.audience == audience,
                )
                .with_for_update()
            )
            if balance is None:
                raise

    return balance


def _apply_active_period(
    db: Session,
    balance: AiCreditBalance,
    plan: SubscriptionPlan,
    subscription: UserSubscription,
) -> None:
    """Reset a credit balance for the subscription's current period."""
    now = _now()

    balance.allowance = plan.ai_credits_monthly
    balance.used = 0
    balance.adjusted = 0
    balance.period_start = _aware(subscription.current_period_start) or now
    balance.period_end = _aware(subscription.current_period_end)


def credits_summary(
    db: Session, user: User | int, audience: str
) -> dict:
    """Return the live credit position for one audience."""
    user_id = user.id if isinstance(user, User) else int(user)
    subscription = active_subscription(db, user_id, audience)
    plan = None

    if subscription is not None:
        plan = db.get(SubscriptionPlan, subscription.plan_id)

    if plan is None:
        plan = free_plan(db, audience)

    balance = _ensure_balance(db, user_id, audience)
    now = _now()

    if subscription is None or plan is None or plan.ai_credits_monthly == 0:
        if balance.used or balance.allowance or balance.adjusted:
            balance.allowance = 0
            balance.used = 0
            balance.adjusted = 0
            balance.period_start = now
            balance.period_end = None
            db.commit()
        allowance = 0
        remaining = 0
    else:
        period_end = _aware(subscription.current_period_end)

        # A new paid period starts a new credit allowance.
        if (
            balance.period_end is None
            or _aware(balance.period_end) is None
            or _aware(balance.period_end) <= now
            or balance.allowance != plan.ai_credits_monthly
        ):
            _apply_active_period(db, balance, plan, subscription)
            db.commit()

        allowance = plan.ai_credits_monthly
        remaining = max(0, balance.allowance + balance.adjusted - balance.used)

    return {
        "audience": audience,
        "plan_code": plan.code if plan is not None else FREE_PLAN_CODES[audience],
        "plan_name": plan.name if plan is not None else "Free",
        "allowance": allowance,
        "used": balance.used,
        "adjusted": balance.adjusted,
        "remaining": remaining,
        "period_start": balance.period_start,
        "period_end": balance.period_end,
    }


def entitlements(db: Session, user: User) -> dict:
    """Resolve both audiences from the live database state."""
    expire_due(db, user.id)

    attendee_sub = active_subscription(db, user.id, ATTENDEE)
    organiser_sub = active_subscription(db, user.id, ORGANISER)

    attendee_plan = (
        db.get(SubscriptionPlan, attendee_sub.plan_id)
        if attendee_sub is not None
        else free_plan(db, ATTENDEE)
    )
    organiser_plan = (
        db.get(SubscriptionPlan, organiser_sub.plan_id)
        if organiser_sub is not None
        else free_plan(db, ORGANISER)
    )

    capabilities: list[str] = []
    for plan in (attendee_plan, organiser_plan):
        if plan is None:
            continue
        for capability in plan.capabilities or []:
            if capability not in capabilities:
                capabilities.append(capability)

    credits = {
        ATTENDEE: credits_summary(db, user, ATTENDEE),
        ORGANISER: credits_summary(db, user, ORGANISER),
    }

    return {
        "attendee_plan_code": attendee_plan.code if attendee_plan else FREE_PLAN_CODES[ATTENDEE],
        "attendee_plan_name": attendee_plan.name if attendee_plan else "Free",
        "attendee_rank": attendee_plan.rank if attendee_plan else 0,
        "organiser_plan_code": organiser_plan.code
        if organiser_plan
        else FREE_PLAN_CODES[ORGANISER],
        "organiser_plan_name": organiser_plan.name if organiser_plan else "Starter",
        "organiser_rank": organiser_plan.rank if organiser_plan else 0,
        "attendee_status": attendee_sub.status if attendee_sub is not None else None,
        "organiser_status": organiser_sub.status if organiser_sub is not None else None,
        "capabilities": capabilities,
        "credits": credits,
    }


def has_capability(db: Session, user: User, capability: str) -> bool:
    return capability in entitlements(db, user)["capabilities"]


def require_capability(
    db: Session, user: User, capability: str, audience: str
) -> UserSubscription:
    """Raise unless the user's live plan grants this capability."""
    expire_due(db, user.id)
    subscription = active_subscription(db, user.id, audience)

    if subscription is None:
        plan = free_plan(db, audience)
    else:
        plan = db.get(SubscriptionPlan, subscription.plan_id)

    capabilities = (plan.capabilities or []) if plan is not None else []

    if subscription is None or capability not in capabilities:
        upgrade = (
            "a GateTix Organiser plan"
            if audience == ORGANISER
            else "GateTix Plus or higher"
        )
        raise ForbiddenError(
            f"This feature needs {upgrade}. Upgrade to unlock it.",
            extra={
                "code": "upgrade_required",
                "audience": audience,
                "capability": capability,
            },
        )

    return subscription


def subscription_read(db: Session, subscription: UserSubscription) -> UserSubscription:
    """Attach display fields the response schema expects."""
    plan = db.get(SubscriptionPlan, subscription.plan_id)
    subscription.plan_code = plan.code if plan is not None else ""
    subscription.plan_name = plan.name if plan is not None else ""
    subscription.ai_credits_monthly = plan.ai_credits_monthly if plan else 0
    return subscription


def history(db: Session, user_id: int) -> list[UserSubscription]:
    rows = list(
        db.scalars(
            select(UserSubscription)
            .where(UserSubscription.user_id == user_id)
            .order_by(UserSubscription.created_at.desc(), UserSubscription.id.desc())
        )
    )
    for row in rows:
        subscription_read(db, row)
    return rows


def payments(db: Session, user_id: int) -> list[SubscriptionPayment]:
    return list(
        db.scalars(
            select(SubscriptionPayment)
            .where(SubscriptionPayment.user_id == user_id)
            .order_by(SubscriptionPayment.id.desc())
        )
    )


def usage(db: Session, user_id: int, limit: int = 50) -> list[AiUsageRecord]:
    return list(
        db.scalars(
            select(AiUsageRecord)
            .where(AiUsageRecord.user_id == user_id)
            .order_by(AiUsageRecord.id.desc())
            .limit(limit)
        )
    )


def overview(db: Session, user: User) -> dict:
    from app.services.ai_service import provider_status

    expire_due(db, user.id)
    attendee = active_subscription(db, user.id, ATTENDEE)
    organiser = active_subscription(db, user.id, ORGANISER)

    if attendee is not None:
        subscription_read(db, attendee)
    if organiser is not None:
        subscription_read(db, organiser)

    entitlement = entitlements(db, user)

    return {
        "attendee": attendee,
        "organiser": organiser,
        "history": history(db, user.id),
        "payments": payments(db, user.id),
        "entitlements": entitlement,
        "credits": entitlement["credits"],
        "ai_available": provider_status()["available"],
    }


# ----------------------------------------------------------------- start/stop
def _reusable_pending(
    db: Session, user_id: int, plan: SubscriptionPlan, billing_period: str
) -> tuple[UserSubscription, SubscriptionPayment] | None:
    subscription = db.scalar(
        select(UserSubscription).where(
            UserSubscription.user_id == user_id,
            UserSubscription.plan_id == plan.id,
            UserSubscription.audience == plan.audience,
            UserSubscription.billing_period == billing_period,
            UserSubscription.status == "pending",
        )
        .order_by(UserSubscription.id.desc())
    )

    if subscription is None:
        return None

    payment = db.scalar(
        select(SubscriptionPayment)
        .where(
            SubscriptionPayment.subscription_id == subscription.id,
            SubscriptionPayment.status == "pending",
        )
        .order_by(SubscriptionPayment.id.desc())
    )

    if payment is None:
        return None

    if payment.authorization_url:
        return subscription, payment

    created_at = _aware(payment.created_at)
    if created_at is not None and created_at > _now() - timedelta(minutes=10):
        raise ConflictError(
            "Your checkout is still being prepared. Please retry in a moment."
        )

    payment.status = "abandoned"
    payment.gateway_response = "Checkout preparation expired before a URL was created."
    subscription.status = "cancelled"
    subscription.ended_at = _now()
    db.commit()
    return None

def _create_paid_subscription(
    db: Session,
    user: User,
    plan: SubscriptionPlan,
    billing_period: str,
    price: int,
) -> tuple[UserSubscription, SubscriptionPayment]:
    now = _now()
    days = _period_days(billing_period)

    subscription = UserSubscription(
        user_id=user.id,
        plan_id=plan.id,
        audience=plan.audience,
        status="pending",
        billing_period=billing_period,
        price_minor=price,
        currency=plan.currency,
        current_period_start=now,
        current_period_end=now + timedelta(days=days),
    )
    db.add(subscription)
    db.flush()

    payment = SubscriptionPayment(
        subscription_id=subscription.id,
        user_id=user.id,
        provider=PAYSTACK,
        reference=f"SUB-{uuid4().hex.upper()}",
        status="pending",
        amount_minor=price,
        currency=plan.currency,
        period_start=now,
        period_end=now + timedelta(days=days),
    )
    db.add(payment)
    _log_event(
        db,
        subscription=subscription,
        user_id=user.id,
        audience=plan.audience,
        event_type="created",
        detail=f"{plan.name} ({billing_period}) checkout started.",
    )
    db.commit()
    db.refresh(subscription)
    db.refresh(payment)

    return subscription, payment


def _activate(
    db: Session,
    subscription: UserSubscription,
    plan: SubscriptionPlan,
    *,
    started: datetime | None = None,
) -> UserSubscription:
    now = _now()
    days = _period_days(subscription.billing_period)

    # New purchases begin when the provider confirms payment. Renewals pass
    # the existing period end as the start and therefore extend without
    # overlapping or prematurely ending the paid period.
    start = _aware(started) or now

    _end_active(
        db,
        subscription.user_id,
        subscription.audience,
        keep_id=subscription.id,
        reason=f"Replaced by {plan.name}.",
    )

    subscription.plan_id = plan.id
    subscription.status = "active"
    subscription.price_minor = plan_price(plan, subscription.billing_period)
    subscription.currency = plan.currency
    subscription.started_at = subscription.started_at or now
    subscription.current_period_start = start
    subscription.current_period_end = start + timedelta(days=days)
    subscription.cancel_at_period_end = False
    subscription.cancelled_at = None
    subscription.ended_at = None

    balance = _ensure_balance(db, subscription.user_id, subscription.audience)
    _apply_active_period(db, balance, plan, subscription)

    _log_event(
        db,
        subscription=subscription,
        user_id=subscription.user_id,
        audience=subscription.audience,
        event_type="activated",
        detail=f"{plan.name} active until {subscription.current_period_end:%Y-%m-%d}.",
    )

    db.flush()
    return subscription


def _money_matches(payment: SubscriptionPayment, data: dict) -> bool:
    try:
        paid_amount = int(data.get("amount"))
    except (TypeError, ValueError):
        paid_amount = -1

    expected = paystack_service.to_provider_amount(
        payment.amount_minor, payment.currency
    )

    return (
        str(data.get("reference") or "") == payment.reference
        and paid_amount == expected
        and str(data.get("currency") or "").upper() == payment.currency.upper()
    )


def settle_payment(
    db: Session,
    payment: SubscriptionPayment,
    provider_data: dict | None = None,
) -> UserSubscription:
    """Activate a subscription from a verified payment (idempotent)."""
    payment = db.scalar(
        select(SubscriptionPayment)
        .where(SubscriptionPayment.id == payment.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if payment is None:
        raise NotFoundError("Subscription payment not found")

    subscription = db.scalar(
        select(UserSubscription)
        .where(UserSubscription.id == payment.subscription_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if subscription is None:
        raise NotFoundError("Subscription not found")

    # Serialize simultaneous checkouts for one account so two different paid
    # plans cannot both pass the active-subscription replacement step.
    db.scalar(
        select(User)
        .where(User.id == subscription.user_id)
        .with_for_update()
    )

    plan = db.get(SubscriptionPlan, subscription.plan_id)
    if plan is None:
        raise NotFoundError("Subscription plan not found")

    if provider_data is None:
        if payment.provider != SIMULATED or get_settings().payment_mode != SIMULATED:
            raise ConflictError(
                "A subscription can only be activated after provider verification."
            )
    elif payment.provider != PAYSTACK:
        raise ConflictError("This subscription payment does not use Paystack.")

    if payment.status == "successful":
        if subscription.status == "cancelled":
            raise ConflictError(
                "This payment was received after the subscription was cancelled. "
                "It has not activated the plan. Please contact support."
            )
        if subscription.status == "active":
            return subscription

    now = _now()

    if provider_data is not None:
        provider_status = paystack_service.transaction_status(provider_data)
        if provider_status != "successful":
            if provider_status in {"failed", "abandoned"}:
                payment.status = provider_status
            payment.gateway_response = (
                str(provider_data.get("gateway_response") or "Payment not completed")[:255]
            )
            db.commit()
            raise ConflictError("The payment has not been completed yet")

        if not _money_matches(payment, provider_data):
            # Paystack has confirmed that money moved, even though the
            # transaction details do not match our expected charge. Keep the
            # payment recorded as successful for manual reconciliation; never
            # activate the subscription from a mismatched charge.
            payment.status = "successful"
            payment.verified_at = payment.verified_at or now
            payment.paid_at = payment.paid_at or now
            payment.gateway_response = (
                "Verified provider payment mismatch; manual reconciliation required"
            )
            _log_event(
                db,
                subscription=subscription,
                user_id=subscription.user_id,
                audience=subscription.audience,
                event_type="payment_mismatch",
                detail=(
                    f"Payment {payment.reference} was successful but its amount, "
                    "currency or reference did not match the subscription."
                ),
            )
            db.commit()
            logger.error(
                "Subscription payment %s did not match its record", payment.reference
            )
            raise ConflictError(
                "Payment was received, but its details do not match this subscription. "
                "Your plan was not activated. Please contact support."
            )

    if subscription.status == "cancelled" and provider_data is None:
        raise ConflictError(
            "This checkout was cancelled before verification and cannot be activated."
        )

    payment.status = "successful"
    payment.verified_at = payment.verified_at or now
    payment.paid_at = payment.paid_at or now
    payment.channel = (
        str((provider_data or {}).get("channel") or "")[:40] or payment.channel
    )
    payment.gateway_response = payment.gateway_response or "Payment verified"

    # Preserve a verified late payment for reconciliation, but never reactivate
    # a subscription that the account holder has already cancelled.
    if subscription.status == "cancelled":
        payment.gateway_response = (
            "Payment verified after cancellation; manual reconciliation required"
        )
        _log_event(
            db,
            subscription=subscription,
            user_id=subscription.user_id,
            audience=subscription.audience,
            event_type="payment_after_cancellation",
            detail=(
                f"Payment {payment.reference} was verified after cancellation. "
                "Subscription was not reactivated; support reconciliation is required."
            ),
        )
        db.commit()
        raise ConflictError(
            "Payment was completed after cancellation. Your plan was not activated. "
            "Please contact GateTix support for reconciliation."
        )

    # Initial purchases start when payment is verified; renewals on an
    # already-active subscription start at the next paid period boundary.
    started = payment.period_start if subscription.status == "active" else now

    _activate(db, subscription, plan, started=started)
    # Keep the amount and currency that this exact checkout paid, even if an
    # administrator edited the plan price while the customer was at checkout.
    subscription.price_minor = payment.amount_minor
    subscription.currency = payment.currency

    if payment.period_end is None or payment.period_end < subscription.current_period_end:
        payment.period_end = subscription.current_period_end

    db.commit()
    db.refresh(subscription)

    return subscription


def start_subscription(
    db: Session,
    user: User,
    plan_code: str,
    billing_period: str,
) -> dict:
    """Begin (or switch to) a plan. Paid plans wait for verified payment."""
    plan = get_plan(db, plan_code)

    if not plan.is_active:
        raise ConflictError("This plan is not on sale")

    if plan.audience == ORGANISER and user.role not in (
        UserRole.ORGANISER,
        UserRole.ADMIN,
    ):
        raise ForbiddenError(
            "Organiser plans are available to verified organisers only"
        )

    expire_due(db, user.id)

    db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
    )

    price = plan_price(plan, billing_period)
    current = active_subscription(db, user.id, plan.audience)

    if (
        current is not None
        and current.plan_id == plan.id
        and current.billing_period == billing_period
        and not current.cancel_at_period_end
    ):
        raise ConflictError("You are already on this plan")

    # Free plans activate immediately and end any paid subscription for the
    # same audience. The paid period is not refunded; that policy is stated on
    # the Premium page.
    if price == 0:
        _end_active(
            db,
            user.id,
            plan.audience,
            reason=f"Switched to {plan.name}.",
            actor_id=user.id,
        )

        now = _now()
        subscription = UserSubscription(
            user_id=user.id,
            plan_id=plan.id,
            audience=plan.audience,
            status="active",
            billing_period=billing_period,
            price_minor=0,
            currency=plan.currency,
            started_at=now,
            current_period_start=now,
            current_period_end=now + timedelta(days=_period_days(billing_period)),
        )
        db.add(subscription)
        db.flush()

        balance = _ensure_balance(db, user.id, plan.audience)
        _apply_active_period(db, balance, plan, subscription)
        _log_event(
            db,
            subscription=subscription,
            user_id=user.id,
            audience=plan.audience,
            event_type="activated",
            detail=f"Switched to {plan.name}.",
            actor_id=user.id,
        )
        db.commit()
        db.refresh(subscription)

        return {
            "activated": True,
            "checkout_url": None,
            "reference": None,
            "subscription": subscription_read(db, subscription),
            "payment": None,
        }

    reusable = _reusable_pending(db, user.id, plan, billing_period)
    if reusable is not None:
        subscription, payment = reusable
        return {
            "activated": False,
            "checkout_url": payment.authorization_url,
            "reference": payment.reference,
            "subscription": subscription_read(db, subscription),
            "payment": payment,
        }

    subscription, payment = _create_paid_subscription(
        db, user, plan, billing_period, price
    )

    settings = get_settings()

    # Development simulation: no provider is called, but the activation still
    # goes through the same settle_payment path and leaves an auditable record.
    if settings.payment_mode == SIMULATED:
        payment.provider = SIMULATED
        payment.gateway_response = "Simulated subscription payment (development only)"
        db.commit()
        activation = settle_payment(db, payment)
        return {
            "activated": True,
            "checkout_url": None,
            "reference": payment.reference,
            "subscription": subscription_read(db, activation),
            "payment": payment,
        }

    if not paystack_service.is_configured():
        payment.status = "failed"
        payment.gateway_response = "Paystack is not configured"
        subscription.status = "cancelled"
        db.commit()
        raise paystack_service.PaymentConfigurationError()

    try:
        data = paystack_service.initialize_transaction(
            email=user.email,
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            reference=payment.reference,
            callback_url=(
                f"{settings.frontend_base_url.rstrip('/')}/premium/callback"
            ),
            metadata={
                "purpose": "subscription",
                "subscription_id": subscription.id,
                "plan_code": plan.code,
            },
        )
    except AppError:
        payment.status = "failed"
        payment.gateway_response = "Checkout could not be created"
        subscription.status = "cancelled"
        db.commit()
        raise

    authorization_url = str(data.get("authorization_url") or "")
    if not authorization_url:
        payment.status = "failed"
        payment.gateway_response = "Checkout could not be created"
        subscription.status = "cancelled"
        db.commit()
        raise paystack_service.PaymentProviderError()

    payment.authorization_url = authorization_url[:512]
    payment.access_code = str(data.get("access_code") or "")[:80] or None
    db.commit()
    db.refresh(payment)

    return {
        "activated": False,
        "checkout_url": payment.authorization_url,
        "reference": payment.reference,
        "subscription": subscription_read(db, subscription),
        "payment": payment,
    }


def verify_subscription_payment(
    db: Session, user: User, reference: str
) -> UserSubscription:
    """Verify a subscription reference and activate it, safely twice."""
    payment = db.scalar(
        select(SubscriptionPayment).where(
            SubscriptionPayment.reference == reference,
            SubscriptionPayment.user_id == user.id,
        )
    )

    if payment is None:
        raise NotFoundError("Subscription payment not found")

    if payment.status == "successful":
        subscription = db.get(UserSubscription, payment.subscription_id)
        if subscription is None:
            raise NotFoundError("Subscription not found")
        if subscription.status == "cancelled":
            raise ConflictError(
                "This payment was received after cancellation. Please contact support."
            )
        if subscription.status != "active":
            raise ConflictError(
                "Payment is recorded, but the subscription was not activated. "
                "Please contact support for reconciliation."
            )
        return subscription_read(db, subscription)

    if payment.provider == SIMULATED:
        if get_settings().payment_mode != SIMULATED:
            raise ConflictError("Simulated subscription payments are disabled")
        subscription = settle_payment(db, payment)
        return subscription_read(db, subscription)

    data = paystack_service.verify_transaction(reference)
    subscription = settle_payment(db, payment, data)
    return subscription_read(db, subscription)


def renew_subscription(
    db: Session, user: User, subscription_id: int
) -> dict:
    """Buy the next period without losing the days already paid for."""
    subscription = db.get(UserSubscription, subscription_id)

    if subscription is None or subscription.user_id != user.id:
        raise NotFoundError("Subscription not found")

    if subscription.status == "suspended":
        raise ConflictError("A suspended subscription cannot be renewed")
    if subscription.status == "cancelled":
        raise ConflictError(
            "A cancelled subscription cannot be renewed. Start a new subscription instead."
        )
    if subscription.status not in {"active", "expired"}:
        raise ConflictError("Only an active or expired subscription can be renewed")

    db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
    )

    plan = db.get(SubscriptionPlan, subscription.plan_id)
    if plan is None or plan.rank == 0:
        raise ConflictError("The free plan does not renew")

    now = _now()
    period_start = _aware(subscription.current_period_end) or now
    if period_start < now:
        period_start = now
    period_end = period_start + timedelta(days=_period_days(subscription.billing_period))

    price = plan_price(plan, subscription.billing_period)

    # Reuse an existing checkout instead of creating multiple concurrent
    # charges when the user double-clicks or retries the renewal action.
    pending_payment = db.scalar(
        select(SubscriptionPayment)
        .where(
            SubscriptionPayment.subscription_id == subscription.id,
            SubscriptionPayment.status == "pending",
        )
        .order_by(SubscriptionPayment.id.desc())
    )
    if pending_payment is not None and pending_payment.authorization_url:
        return {
            "activated": False,
            "checkout_url": pending_payment.authorization_url,
            "reference": pending_payment.reference,
            "subscription": subscription_read(db, subscription),
            "payment": pending_payment,
        }
    if pending_payment is not None:
        created_at = _aware(pending_payment.created_at)
        if created_at is not None and created_at > now - timedelta(minutes=10):
            raise ConflictError(
                "Your renewal checkout is still being prepared. Please retry shortly."
            )
        pending_payment.status = "abandoned"
        pending_payment.gateway_response = (
            "Previous renewal checkout preparation expired; a new attempt was started."
        )
        db.flush()

    payment = SubscriptionPayment(
        subscription_id=subscription.id,
        user_id=user.id,
        provider=PAYSTACK,
        reference=f"SUB-{uuid4().hex.upper()}",
        status="pending",
        amount_minor=price,
        currency=plan.currency,
        period_start=period_start,
        period_end=period_end,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)

    if get_settings().payment_mode == SIMULATED:
        payment.provider = SIMULATED
        payment.gateway_response = "Simulated renewal (development only)"
        db.commit()
        # Renewal activation must extend the existing active period.
        subscription.cancel_at_period_end = False
        subscription.current_period_start = period_start
        subscription.current_period_end = period_end
        payment.status = "successful"
        payment.verified_at = _now()
        payment.paid_at = payment.verified_at

        balance = _ensure_balance(db, user.id, subscription.audience)
        _apply_active_period(db, balance, plan, subscription)
        _log_event(
            db,
            subscription=subscription,
            user_id=user.id,
            audience=subscription.audience,
            event_type="renewed",
            detail=f"Renewed until {period_end:%Y-%m-%d} (simulated).",
            actor_id=user.id,
        )
        db.commit()
        db.refresh(subscription)

        return {
            "activated": True,
            "checkout_url": None,
            "reference": payment.reference,
            "subscription": subscription_read(db, subscription),
            "payment": payment,
        }

    if not paystack_service.is_configured():
        payment.status = "failed"
        payment.gateway_response = "Paystack is not configured"
        db.commit()
        raise paystack_service.PaymentConfigurationError()

    settings = get_settings()
    try:
        data = paystack_service.initialize_transaction(
            email=user.email,
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            reference=payment.reference,
            callback_url=f"{settings.frontend_base_url.rstrip('/')}/premium/callback",
            metadata={
                "purpose": "subscription_renewal",
                "subscription_id": subscription.id,
                "plan_code": plan.code,
            },
        )
    except AppError:
        payment.status = "failed"
        payment.gateway_response = "Renewal checkout could not be created"
        db.commit()
        raise

    authorization_url = str(data.get("authorization_url") or "")
    if not authorization_url:
        payment.status = "failed"
        payment.gateway_response = "Checkout could not be created"
        db.commit()
        raise paystack_service.PaymentProviderError()

    payment.authorization_url = authorization_url[:512]
    payment.access_code = str(data.get("access_code") or "")[:80] or None
    db.commit()
    db.refresh(payment)

    return {
        "activated": False,
        "checkout_url": payment.authorization_url,
        "reference": payment.reference,
        "subscription": subscription_read(db, subscription),
        "payment": payment,
    }


def cancel_subscription(
    db: Session, user: User, subscription_id: int, immediate: bool = False
) -> UserSubscription:
    subscription = db.get(UserSubscription, subscription_id)

    if subscription is None or subscription.user_id != user.id:
        raise NotFoundError("Subscription not found")

    if subscription.status not in {"active", "pending"}:
        raise ConflictError("This subscription is not active")

    now = _now()

    # Cancellation applies to every unverified checkout tied to this
    # subscription, including a renewal checkout opened before the user
    # changed their mind.
    pending_payments = db.scalars(
        select(SubscriptionPayment)
        .where(
            SubscriptionPayment.subscription_id == subscription.id,
            SubscriptionPayment.status == "pending",
        )
        .with_for_update()
    )
    for payment in pending_payments:
        payment.status = "abandoned"
        payment.gateway_response = (
            "Checkout cancelled by the account holder before verification."
        )

    if subscription.status == "pending":
        subscription.status = "cancelled"
        subscription.ended_at = now
    elif immediate:
        subscription.status = "cancelled"
        subscription.ended_at = now
        subscription.cancelled_at = now
        subscription.cancel_at_period_end = False
        balance = _ensure_balance(db, user.id, subscription.audience)
        balance.allowance = 0
        balance.used = 0
        balance.adjusted = 0
        balance.period_start = now
        balance.period_end = None
    else:
        subscription.cancel_at_period_end = True
        subscription.cancelled_at = now

    _log_event(
        db,
        subscription=subscription,
        user_id=user.id,
        audience=subscription.audience,
        event_type="cancelled",
        detail=(
            "Cancelled immediately."
            if immediate or subscription.status == "cancelled"
            else "Cancelled; access continues until the period ends."
        ),
        actor_id=user.id,
    )
    db.commit()
    db.refresh(subscription)

    return subscription_read(db, subscription)


# ---------------------------------------------------------------- AI credits
def assert_ai_access(db: Session, user: User, audience: str) -> UserSubscription:
    """Return the live subscription that pays for AI, or raise 402/403."""
    subscription = require_capability(db, user, "ai", audience)

    summary = credits_summary(db, user, audience)

    if summary["remaining"] <= 0:
        raise InsufficientCreditsError(
            "You have used all your AI credits for this billing period.",
            extra={
                "code": "insufficient_credits",
                "audience": audience,
                "remaining": 0,
                "resets_at": summary["period_end"].isoformat()
                if summary["period_end"]
                else None,
            },
        )

    return subscription


def assert_ai_rate(db: Session, user_id: int, *, limit: int = 30, minutes: int = 10) -> None:
    """Per-account guard on top of the per-IP rate limit."""
    since = _now() - timedelta(minutes=minutes)
    recent = db.scalar(
        select(func.count(AiUsageRecord.id)).where(
            AiUsageRecord.user_id == user_id,
            AiUsageRecord.created_at >= since,
        )
    )

    if (recent or 0) >= limit:
        raise TooManyRequestsError(
            "You are using AI very quickly. Please wait a few minutes."
        )


def consume_credits(
    db: Session,
    user: User,
    audience: str,
    feature: str,
    cost: int,
    *,
    provider: str = "",
    model: str = "",
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
) -> dict:
    """Deduct credits atomically, after the provider has answered."""
    subscription = require_capability(db, user, "ai", audience)
    balance = _ensure_balance(db, user.id, audience)
    summary = credits_summary(db, user, audience)

    if summary["remaining"] < cost:
        db.rollback()
        raise InsufficientCreditsError(
            extra={
                "code": "insufficient_credits",
                "audience": audience,
                "remaining": summary["remaining"],
            }
        )

    balance.used += cost
    db.flush()

    record = AiUsageRecord(
        user_id=user.id,
        subscription_id=subscription.id,
        audience=audience,
        feature=feature[:40],
        credits_used=cost,
        provider=provider[:40],
        model=model[:80],
        status="success",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )
    db.add(record)
    db.flush()

    remaining = max(0, balance.allowance + balance.adjusted - balance.used)

    db.add(
        AiCreditLedger(
            user_id=user.id,
            audience=audience,
            delta=-cost,
            balance_after=remaining,
            reason=f"ai:{feature}"[:120],
            usage_id=record.id,
        )
    )

    db.commit()

    return credits_summary(db, user, audience)


def record_ai_failure(
    db: Session,
    user: User,
    audience: str,
    feature: str,
    error_code: str,
) -> None:
    """Keep a usage row for a failed provider call, at zero credits."""
    db.add(
        AiUsageRecord(
            user_id=user.id,
            audience=audience,
            feature=feature[:40],
            credits_used=0,
            provider=get_settings().ai_provider,
            model=get_settings().ai_model,
            status="error",
            error_code=error_code[:60],
        )
    )
    db.commit()


def adjust_credits(
    db: Session,
    admin: User,
    user_id: int,
    audience: str,
    delta: int,
    reason: str,
) -> dict:
    target = db.get(User, user_id)
    if target is None:
        raise NotFoundError("User not found")

    balance = _ensure_balance(db, user_id, audience)
    summary = credits_summary(db, target, audience)
    new_remaining = summary["remaining"] + delta

    if new_remaining < 0:
        raise BadRequestError(
            "That adjustment would make the remaining credits negative"
        )

    balance.adjusted += delta
    db.flush()

    db.add(
        AiCreditLedger(
            user_id=user_id,
            audience=audience,
            delta=delta,
            balance_after=new_remaining,
            reason=reason[:120],
            actor_id=admin.id,
        )
    )
    record_admin_action(
        db,
        actor_id=admin.id,
        action="subscription.credits_adjusted",
        target_type="user",
        target_id=user_id,
        details={"audience": audience, "delta": delta, "reason": reason},
    )
    db.commit()

    return credits_summary(db, target, audience)


def set_subscription_status(
    db: Session, admin: User, subscription_id: int, *, status: str
) -> UserSubscription:
    """Suspend or resume a subscription for a policy reason, with an audit trail."""
    subscription = db.get(UserSubscription, subscription_id)
    if subscription is None:
        raise NotFoundError("Subscription not found")

    if status not in {"active", "suspended"}:
        raise BadRequestError("status must be active or suspended")

    subscription.status = status
    _log_event(
        db,
        subscription=subscription,
        user_id=subscription.user_id,
        audience=subscription.audience,
        event_type=status,
        detail="Set by an administrator.",
        actor_id=admin.id,
    )
    record_admin_action(
        db,
        actor_id=admin.id,
        action=f"subscription.{status}",
        target_type="subscription",
        target_id=subscription.id,
        details={"user_id": subscription.user_id},
    )

    if status == "suspended":
        balance = _ensure_balance(db, subscription.user_id, subscription.audience)
        balance.allowance = 0
        balance.used = 0
        balance.adjusted = 0
        balance.period_start = _now()
        balance.period_end = None

    db.commit()

    return subscription_read(db, subscription)
