"""GateTix Insights payloads.

Every amount is an integer in a currency's minor unit and is always returned
next to its currency, so two currencies are never added together.
"""

from datetime import datetime

from pydantic import BaseModel, Field


class CurrencyAmount(BaseModel):
    currency: str = Field(examples=["NGN"])
    amount_minor: int = Field(examples=[1250000])


class StatusCount(BaseModel):
    key: str = Field(examples=["published"])
    count: int = Field(examples=[4])


class EventInsightTotals(BaseModel):
    events: int
    published_events: int
    draft_events: int
    paid_orders: int
    paid_tickets_sold: int = 0
    free_registration_orders: int = 0
    free_registrations: int = 0
    tickets_sold: int
    tickets_checked_in: int
    reserved_tickets: int
    refunded_orders: int
    refunded_tickets: int
    revenue_by_currency: list[CurrencyAmount] = Field(default_factory=list)


class EventActivity(BaseModel):
    event_id: int
    title: str
    status: str
    currency: str
    tickets_sold: int
    paid_tickets_sold: int = 0
    free_registrations: int = 0
    tickets_checked_in: int
    paid_orders: int
    refunded_orders: int
    revenue_minor: int


class TierRevenue(BaseModel):
    event_id: int
    tier_id: int
    name: str
    sold: int
    remaining: int
    revenue_minor: int


class ReferralPerformance(BaseModel):
    attributed_orders: int
    active_links: int
    commission_by_currency: list[CurrencyAmount] = Field(default_factory=list)
    reversed_commission_by_currency: list[CurrencyAmount] = Field(
        default_factory=list
    )


class OrganiserInsights(BaseModel):
    organiser_id: int
    starts_after: datetime | None = None
    starts_before: datetime | None = None
    totals: EventInsightTotals
    by_event: list[EventActivity] = Field(default_factory=list)
    by_tier: list[TierRevenue] = Field(default_factory=list)
    referrals: ReferralPerformance


class AdminInsightTotals(BaseModel):
    users: int
    attendees: int
    organisers: int
    admins: int
    active_users: int
    events: int
    published_events: int
    communities: int
    community_members: int
    paid_orders: int
    free_registration_orders: int = 0
    paid_tickets_sold: int = 0
    free_registrations: int = 0
    refunded_orders: int
    tickets_sold: int
    tickets_checked_in: int
    open_refund_requests: int
    revenue_by_currency: list[CurrencyAmount] = Field(default_factory=list)


class AdminInsights(BaseModel):
    totals: AdminInsightTotals
    events_by_status: list[StatusCount] = Field(default_factory=list)
    refunds_by_status: list[StatusCount] = Field(default_factory=list)
    top_events: list[EventActivity] = Field(default_factory=list)
