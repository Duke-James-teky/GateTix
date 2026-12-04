"""Idempotent baseline plan catalogue seed helper."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError
from app.models.subscriptions import SubscriptionPlan


DEFAULT_PLANS = (
    {
        "code": "attendee_free",
        "audience": "attendee",
        "name": "Free",
        "tagline": "The essentials for discovering events",
        "description": "Free GateTix attendee access.",
        "price_minor": 0,
        "annual_price_minor": 0,
        "currency": "NGN",
        "ai_credits_monthly": 0,
        "benefits": ["Discover and browse public events", "Manage your tickets"],
        "capabilities": [],
        "rank": 0,
        "sort_order": 0,
        "is_active": True,
        "is_recommended": False,
    },
    {
        "code": "organiser_starter",
        "audience": "organiser",
        "name": "Starter",
        "tagline": "The starting point for organisers",
        "description": "Baseline organiser plan. Organiser approval is still required.",
        "price_minor": 0,
        "annual_price_minor": 0,
        "currency": "NGN",
        "ai_credits_monthly": 0,
        "benefits": ["Create and manage events within platform limits"],
        "capabilities": [],
        "rank": 0,
        "sort_order": 0,
        "is_active": True,
        "is_recommended": False,
    },
)


def ensure_default_plans(db: Session) -> list[SubscriptionPlan]:
    """Insert missing free baseline plans without overwriting admin edits."""
    for values in DEFAULT_PLANS:
        exists = db.scalar(
            select(SubscriptionPlan.id).where(
                SubscriptionPlan.code == values["code"]
            )
        )
        if exists is None:
            db.add(SubscriptionPlan(**values))

    try:
        db.commit()
    except IntegrityError:
        # Two administrators may seed at the same time. The unique plan code
        # decides the winner; reload after the losing transaction rolls back.
        db.rollback()

    plans = list(
        db.scalars(
            select(SubscriptionPlan).where(
                SubscriptionPlan.code.in_(
                    [item["code"] for item in DEFAULT_PLANS]
                )
            )
        )
    )
    by_code = {plan.code: plan for plan in plans}
    for values in DEFAULT_PLANS:
        plan = by_code.get(values["code"])
        if plan is None:
            raise ConflictError(
                f"The baseline plan {values['code']} could not be created."
            )
        protected = (
            "audience",
            "price_minor",
            "annual_price_minor",
            "ai_credits_monthly",
            "capabilities",
            "rank",
            "is_active",
        )
        if any(getattr(plan, field) != values[field] for field in protected):
            raise ConflictError(
                f"The built-in plan {values['code']} has invalid protected "
                "settings. Restore its free baseline settings before seeding."
            )

    return plans
