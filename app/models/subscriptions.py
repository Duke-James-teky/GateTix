"""Subscription plans, member subscriptions, AI credits and planner records.

Two audiences share this schema and are never mixed:

* ``attendee`` — GateTix Membership (Free, Plus, Premium, Elite).
* ``organiser`` — GateTix Organiser Plans (Starter, Growth, Pro, Business).

Prices live in the database (minor units, like every other amount), so an
administrator can change them without a code change. AI credits are owned by a
``(user, audience)`` balance and every movement is written to an append-only
ledger.
"""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


SUBSCRIPTION_STATUSES = (
    "'pending','active','cancelled','expired','suspended'"
)


class SubscriptionPlan(Base):
    """A purchasable plan. Administrators edit these rows, not the code."""

    __tablename__ = "subscription_plans"
    __table_args__ = (
        CheckConstraint(
            "audience IN ('attendee','organiser')",
            name="ck_subscription_plan_audience",
        ),
        CheckConstraint(
            "price_minor >= 0 AND annual_price_minor >= 0",
            name="ck_subscription_plan_price_not_negative",
        ),
        CheckConstraint(
            "ai_credits_monthly >= 0",
            name="ck_subscription_plan_credits_not_negative",
        ),
        CheckConstraint("length(currency) = 3", name="ck_subscription_plan_currency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # Stable identifier used by the API: attendee_plus, organiser_growth, ...
    code: Mapped[str] = mapped_column(String(40), unique=True)
    audience: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(80))
    tagline: Mapped[str] = mapped_column(String(200), default="", server_default="")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")

    price_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    annual_price_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0"
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="NGN", server_default="NGN"
    )

    ai_credits_monthly: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )

    # Human-readable benefit lines and machine-readable capability flags.
    benefits: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    capabilities: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")

    # 0 = free, 1 = first paid tier, and so on. Used for upgrade/downgrade rules.
    rank: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    is_recommended: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserSubscription(Base):
    """One user's subscription to one plan for one audience."""

    __tablename__ = "user_subscriptions"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({SUBSCRIPTION_STATUSES})",
            name="ck_user_subscription_status",
        ),
        CheckConstraint(
            "billing_period IN ('monthly','annual')",
            name="ck_user_subscription_billing_period",
        ),
        CheckConstraint(
            "price_minor >= 0", name="ck_user_subscription_price"
        ),
        CheckConstraint(
            "length(currency) = 3", name="ck_user_subscription_currency"
        ),
        # A user can never hold two live subscriptions for the same audience.
        Index(
            "uq_active_subscription_per_audience",
            "user_id",
            "audience",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id"))

    audience: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    billing_period: Mapped[str] = mapped_column(
        String(20), default="monthly", server_default="monthly"
    )

    # Price snapshot: changing the plan later never rewrites history.
    price_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    currency: Mapped[str] = mapped_column(
        String(3), default="NGN", server_default="NGN"
    )

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )

    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SubscriptionPayment(Base):
    """One subscription charge attempt. Only a verified success activates."""

    __tablename__ = "subscription_payments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','successful','failed','abandoned')",
            name="ck_subscription_payment_status",
        ),
        CheckConstraint(
            "amount_minor >= 0", name="ck_subscription_payment_amount"
        ),
        CheckConstraint(
            "length(currency) = 3", name="ck_subscription_payment_currency"
        ),
        UniqueConstraint("reference", name="uq_subscription_payment_reference"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("user_subscriptions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    provider: Mapped[str] = mapped_column(
        String(20), default="paystack", server_default="paystack"
    )
    reference: Mapped[str] = mapped_column(String(80))
    access_code: Mapped[str | None] = mapped_column(String(80))
    authorization_url: Mapped[str | None] = mapped_column(String(512))

    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))

    # The period this charge pays for. For a renewal this starts when the
    # current period ends, so the user never loses paid days.
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    channel: Mapped[str | None] = mapped_column(String(40))
    gateway_response: Mapped[str | None] = mapped_column(String(255))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SubscriptionEvent(Base):
    """Append-only subscription history (created, activated, cancelled, ...)."""

    __tablename__ = "subscription_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_subscriptions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    audience: Mapped[str] = mapped_column(String(20), default="attendee")
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[str] = mapped_column(Text, default="", server_default="")
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AiCreditBalance(Base):
    """Current credit allowance and usage for one user and audience."""

    __tablename__ = "ai_credit_balances"
    __table_args__ = (
        UniqueConstraint("user_id", "audience", name="uq_ai_balance_user_audience"),
        CheckConstraint(
            "audience IN ('attendee','organiser')", name="ck_ai_balance_audience"
        ),
        CheckConstraint(
            "allowance >= 0 AND used >= 0",
            name="ck_ai_balance_non_negative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    audience: Mapped[str] = mapped_column(String(20))

    allowance: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Signed administrative adjustment for the current period.
    adjusted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AiUsageRecord(Base):
    """One AI request. No prompts or personal data are stored here."""

    __tablename__ = "ai_usage_records"
    __table_args__ = (
        CheckConstraint("credits_used >= 0", name="ck_ai_usage_credits"),
        CheckConstraint(
            "audience IN ('attendee','organiser')", name="ck_ai_usage_audience"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_subscriptions.id", ondelete="SET NULL")
    )
    audience: Mapped[str] = mapped_column(String(20))
    feature: Mapped[str] = mapped_column(String(40), index=True)
    credits_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    provider: Mapped[str] = mapped_column(String(40), default="", server_default="")
    model: Mapped[str] = mapped_column(String(80), default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="success", server_default="success"
    )
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(60))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AiCreditLedger(Base):
    """Append-only movement of credits, with a running balance."""

    __tablename__ = "ai_credit_ledger"
    __table_args__ = (
        CheckConstraint(
            "audience IN ('attendee','organiser')", name="ck_ai_ledger_audience"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    audience: Mapped[str] = mapped_column(String(20))
    delta: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(120))
    usage_id: Mapped[int | None] = mapped_column(
        ForeignKey("ai_usage_records.id", ondelete="SET NULL")
    )
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ExperiencePlan(Base):
    """A saved AI itinerary built from real published events."""

    __tablename__ = "experience_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    destination: Mapped[str] = mapped_column(String(120), default="", server_default="")
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    budget_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    participants: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    interests: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    itinerary: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class GroupPlan(Base):
    """A shared plan coordinated through an unguessable invite token."""

    __tablename__ = "group_plans"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open','agreed','closed')", name="ck_group_plan_status"
        ),
        UniqueConstraint("invite_token", name="uq_group_plan_invite_token"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    destination: Mapped[str] = mapped_column(String(120), default="", server_default="")
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    interests: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    invite_token: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open", index=True
    )
    agreed_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("events.id", ondelete="SET NULL")
    )
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class GroupPlanMember(Base):
    __tablename__ = "group_plan_members"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_plan_member"),
        CheckConstraint("role IN ('owner','member')", name="ck_group_member_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("group_plans.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(
        String(20), default="member", server_default="member"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GroupPlanEvent(Base):
    """An event put forward as a group suggestion."""

    __tablename__ = "group_plan_events"
    __table_args__ = (
        UniqueConstraint("group_id", "event_id", name="uq_group_plan_event"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("group_plans.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    added_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GroupPlanVote(Base):
    __tablename__ = "group_plan_votes"
    __table_args__ = (
        UniqueConstraint("group_event_id", "member_id", name="uq_group_plan_vote"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_event_id: Mapped[int] = mapped_column(
        ForeignKey("group_plan_events.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("group_plan_members.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
