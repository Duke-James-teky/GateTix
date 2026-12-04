"""API shapes for subscriptions, plans, credits, AI features and admin tools."""

from datetime import date, datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class PlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    audience: str
    name: str
    tagline: str = ""
    description: str = ""
    price_minor: int
    annual_price_minor: int
    currency: str
    ai_credits_monthly: int
    benefits: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    rank: int = 0
    sort_order: int = 0
    is_active: bool = True
    is_recommended: bool = False


class PlanCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(min_length=3, max_length=40, pattern=r"^[a-z0-9_]+$")
    audience: str = Field(pattern=r"^(attendee|organiser)$")
    name: str = Field(min_length=2, max_length=80)
    tagline: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    price_minor: int = Field(ge=0)
    annual_price_minor: int | None = Field(default=None, ge=0)
    currency: str = Field(default="NGN", min_length=3, max_length=3)
    ai_credits_monthly: int = Field(default=0, ge=0)
    benefits: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    rank: int = Field(default=0, ge=0)
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True
    is_recommended: bool = False

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, value: str) -> str:
        return value.upper()


class PlanUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=80)
    tagline: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    price_minor: int | None = Field(default=None, ge=0)
    annual_price_minor: int | None = Field(default=None, ge=0)
    ai_credits_monthly: int | None = Field(default=None, ge=0)
    benefits: list[str] | None = None
    capabilities: list[str] | None = None
    rank: int | None = Field(default=None, ge=0)
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None
    is_recommended: bool | None = None


class SubscriptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_id: int
    plan_code: str = ""
    plan_name: str = ""
    audience: str
    status: str
    billing_period: str
    price_minor: int
    currency: str
    started_at: AwareDatetime | None = None
    current_period_start: AwareDatetime | None = None
    current_period_end: AwareDatetime | None = None
    cancel_at_period_end: bool = False
    cancelled_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    ai_credits_monthly: int = 0


class SubscriptionPaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subscription_id: int
    reference: str
    status: str
    provider: str
    amount_minor: int
    currency: str
    period_start: AwareDatetime | None = None
    period_end: AwareDatetime | None = None
    authorization_url: str | None = None
    gateway_response: str | None = None
    created_at: AwareDatetime | None = None
    paid_at: AwareDatetime | None = None


class StartSubscriptionRequest(BaseModel):
    plan_code: str = Field(min_length=3, max_length=40)
    billing_period: str = Field(default="monthly", pattern=r"^(monthly|annual)$")


class StartSubscriptionResponse(BaseModel):
    activated: bool
    checkout_url: str | None = None
    reference: str | None = None
    subscription: SubscriptionRead
    payment: SubscriptionPaymentRead | None = None


class VerifySubscriptionRequest(BaseModel):
    reference: str = Field(min_length=4, max_length=120)


class CancelSubscriptionRequest(BaseModel):
    immediate: bool = False


class CreditSummary(BaseModel):
    audience: str
    plan_code: str
    plan_name: str
    allowance: int
    used: int
    adjusted: int
    remaining: int
    period_start: AwareDatetime | None = None
    period_end: AwareDatetime | None = None


class EntitlementRead(BaseModel):
    attendee_plan_code: str
    attendee_plan_name: str
    attendee_rank: int
    organiser_plan_code: str
    organiser_plan_name: str
    organiser_rank: int
    attendee_status: str | None = None
    organiser_status: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    credits: dict[str, CreditSummary] = Field(default_factory=dict)


class MembershipOverview(BaseModel):
    attendee: SubscriptionRead | None = None
    organiser: SubscriptionRead | None = None
    history: list[SubscriptionRead] = Field(default_factory=list)
    payments: list[SubscriptionPaymentRead] = Field(default_factory=list)
    entitlements: EntitlementRead
    credits: dict[str, CreditSummary] = Field(default_factory=dict)
    ai_available: bool = False


class UsageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    feature: str
    audience: str
    credits_used: int
    status: str
    provider: str = ""
    model: str = ""
    created_at: AwareDatetime | None = None


class SubscriptionEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    detail: str = ""
    created_at: AwareDatetime | None = None


# ------------------------------------------------------------------ AI shapes
class EventCard(BaseModel):
    id: int
    title: str
    venue: str
    city: str
    category: str
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    currency: str
    min_price_minor: int | None = None
    tickets_remaining: int | None = None
    availability: str
    url: str


class ConciergeMessage(BaseModel):
    role: str = Field(pattern=r"^(user|assistant)$")
    content: str = Field(min_length=1, max_length=2000)


class ConciergeRequest(BaseModel):
    message: str = Field(min_length=2, max_length=1000)
    history: list[ConciergeMessage] = Field(default_factory=list, max_length=12)


class AiReply(BaseModel):
    reply: str
    events: list[EventCard] = Field(default_factory=list)
    credits: CreditSummary
    provider: str = ""


class PlannerRequest(BaseModel):
    destination: str = Field(default="", max_length=120)
    starts_on: date | None = None
    ends_on: date | None = None
    interests: list[str] = Field(default_factory=list, max_length=10)
    categories: list[str] = Field(default_factory=list, max_length=10)
    budget_minor: int | None = Field(default=None, ge=0)
    currency: str = Field(default="NGN", min_length=3, max_length=3)
    participants: int = Field(default=1, ge=1, le=12)
    title: str = Field(default="", max_length=160)

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, value: str) -> str:
        return value.upper()


class ExperiencePlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    destination: str
    starts_on: date | None = None
    ends_on: date | None = None
    budget_minor: int | None = None
    currency: str
    participants: int
    interests: list[str] = Field(default_factory=list)
    itinerary: dict = Field(default_factory=dict)
    summary: str = ""
    created_at: AwareDatetime | None = None


class GroupPlanCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    destination: str = Field(default="", max_length=120)
    starts_on: date | None = None
    ends_on: date | None = None
    interests: list[str] = Field(default_factory=list, max_length=10)


class GroupPlanRead(BaseModel):
    id: int
    name: str
    destination: str
    starts_on: date | None = None
    ends_on: date | None = None
    status: str
    invite_token: str
    invite_url: str
    owner_id: int
    is_owner: bool
    members: list[dict] = Field(default_factory=list)
    suggestions: list[dict] = Field(default_factory=list)
    agreed_event: EventCard | None = None
    created_at: AwareDatetime | None = None


class GroupSuggestionRequest(BaseModel):
    event_id: int


class GroupVoteRequest(BaseModel):
    event_id: int


class GroupAgreeRequest(BaseModel):
    event_id: int


class MarketingRequest(BaseModel):
    feature: str = Field(min_length=2, max_length=40)
    event_id: int
    tone: str = Field(default="confident", max_length=40)
    notes: str = Field(default="", max_length=1000)


class GeneratedText(BaseModel):
    output: str
    feature: str
    credits: CreditSummary
    provider: str = ""


class AnalyticsExplainRequest(BaseModel):
    event_id: int


class ForecastRead(BaseModel):
    available: bool
    is_estimate: bool = True
    reason: str = ""
    projected_tickets: int | None = None
    projected_revenue_minor: int | None = None
    currency: str = "NGN"
    based_on_days: int = 0


# ------------------------------------------------------------------ admin
class AdminSubscriptionRead(BaseModel):
    id: int
    user_id: int
    user_name: str = ""
    user_email: str = ""
    plan_code: str
    plan_name: str
    audience: str
    status: str
    billing_period: str
    price_minor: int
    currency: str
    started_at: AwareDatetime | None = None
    current_period_end: AwareDatetime | None = None
    cancel_at_period_end: bool = False


class CreditAdjustment(BaseModel):
    user_id: int
    audience: str = Field(pattern=r"^(attendee|organiser)$")
    delta: int = Field(ge=-100000, le=100000)
    reason: str = Field(min_length=3, max_length=200)


class SubscriptionRevenueRead(BaseModel):
    by_currency_minor: dict[str, int] = Field(default_factory=dict)
    successful_payments: int = 0
    active_subscriptions: int = 0
    by_plan: list[dict] = Field(default_factory=list)
    ai_requests: int = 0
    ai_credits_used: int = 0
    estimated_ai_cost_minor: int = 0
    estimated_cost_note: str = "Estimated from recorded token usage and the configured rate."
    revenue_is_live: bool = False
    revenue_note: str = (
        "GateTix only supports simulated and Paystack test payments. "
        "Recorded payment totals are test records, not actual collected revenue."
    )
