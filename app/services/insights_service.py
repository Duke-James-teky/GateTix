"""GateTix Insights: analytics for organisers and administrators.

Money is always grouped by currency and summed in integer minor units, so a
report never adds two different currencies together. Only aggregates are
returned: no attendee names, emails or payment secrets are exposed.
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import EventStatus, OrderStatus, TicketStatus, UserRole
from app.models.event import Event
from app.models.growth import (
    CommissionLedger,
    CommunityMembership,
    EventSeries,
    PromoterAttribution,
    PromoterLink,
)
from app.models.order import Order
from app.models.payments import RefundRequest
from app.models.ticket import Ticket
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.schemas.insights import (
    AdminInsights,
    AdminInsightTotals,
    CurrencyAmount,
    EventActivity,
    EventInsightTotals,
    OrganiserInsights,
    ReferralPerformance,
    StatusCount,
    TierRevenue,
)


def _currency_amounts(rows) -> list[CurrencyAmount]:
    return [
        CurrencyAmount(currency=str(currency), amount_minor=int(amount or 0))
        for currency, amount in rows
    ]


def _revenue_rows(db: Session, event_ids: list[int]) -> dict[int, dict[str, int]]:
    """Return paid revenue per event and currency."""
    if not event_ids:
        return {}

    rows = db.execute(
        select(Order.event_id, Order.currency, func.sum(Order.total_minor))
        .where(
            Order.event_id.in_(event_ids),
            Order.status == OrderStatus.PAID,
            Order.total_minor > 0,
        )
        .group_by(Order.event_id, Order.currency)
    ).all()

    revenue: dict[int, dict[str, int]] = {}

    for event_id, currency, total in rows:
        revenue.setdefault(event_id, {})[str(currency)] = int(total or 0)

    return revenue


def _order_rows(db: Session, event_ids: list[int]):
    """Return order counts per event, split into paid and refunded."""
    if not event_ids:
        return {}

    rows = db.execute(
        select(
            Order.event_id,
            Order.currency,
            Order.status,
            Order.total_minor,
            func.count(Order.id),
            func.coalesce(func.sum(Order.quantity), 0),
        )
        .where(
            Order.event_id.in_(event_ids),
            Order.status.in_([OrderStatus.PAID, OrderStatus.REFUNDED]),
        )
        .group_by(
            Order.event_id,
            Order.currency,
            Order.status,
            Order.total_minor,
        )
    ).all()

    totals: dict[int, dict] = {}

    for event_id, currency, status, total_minor, order_count, quantity in rows:
        bucket = totals.setdefault(
            event_id,
            {
                "paid_orders": 0,
                "free_registration_orders": 0,
                "paid_tickets_sold": 0,
                "free_registrations": 0,
                "refunded_orders": 0,
                "tickets_sold": 0,
                "refunded_tickets": 0,
                "revenue": {},
                "refunded": {},
            },
        )

        if status == OrderStatus.PAID:
            # A zero-total completed order represents free registrations, not
            # paid sales. Keep both quantities explicit in every report.
            bucket["tickets_sold"] += int(quantity)
            if int(total_minor or 0) == 0:
                bucket["free_registration_orders"] += int(order_count)
                bucket["free_registrations"] += int(quantity)
            else:
                bucket["paid_orders"] += int(order_count)
                bucket["paid_tickets_sold"] += int(quantity)
        else:
            bucket["refunded_orders"] += int(order_count)
            bucket["refunded_tickets"] += int(quantity)
            bucket["refunded"][str(currency)] = (
                bucket["refunded"].get(str(currency), 0)
            )

    return totals


def _checked_in_rows(db: Session, event_ids: list[int]) -> dict[int, int]:
    if not event_ids:
        return {}

    rows = db.execute(
        select(Order.event_id, func.count(Ticket.id))
        .join(Ticket, Ticket.order_id == Order.id)
        .where(
            Order.event_id.in_(event_ids),
            Ticket.status == TicketStatus.USED,
        )
        .group_by(Order.event_id)
    ).all()

    return {int(event_id): int(count) for event_id, count in rows}


def organiser_insights(
    db: Session,
    organiser: User,
    *,
    starts_after: datetime | None = None,
    starts_before: datetime | None = None,
    event_id: int | None = None,
) -> OrganiserInsights:
    """Return analytics for one organiser's events."""
    filters = [Event.organiser_id == organiser.id]

    if event_id is not None:
        filters.append(Event.id == event_id)

    if starts_after is not None:
        filters.append(Event.starts_at >= starts_after)

    if starts_before is not None:
        filters.append(Event.starts_at <= starts_before)

    events = db.scalars(
        select(Event).where(*filters).order_by(Event.starts_at, Event.id)
    ).all()
    event_ids = [event.id for event in events]

    revenue = _revenue_rows(db, event_ids)
    orders = _order_rows(db, event_ids)
    checked_in = _checked_in_rows(db, event_ids)

    published = sum(1 for event in events if event.status == EventStatus.PUBLISHED)
    draft = sum(1 for event in events if event.status == EventStatus.DRAFT)

    revenue_by_currency: dict[str, int] = {}

    for per_currency in revenue.values():
        for currency, amount in per_currency.items():
            revenue_by_currency[currency] = revenue_by_currency.get(currency, 0) + amount

    tiers = (
        db.scalars(
            select(TicketTier)
            .where(TicketTier.event_id.in_(event_ids))
            .order_by(TicketTier.event_id, TicketTier.id)
        ).all()
        if event_ids
        else []
    )

    tier_revenue: dict[int, dict[str, int]] = {}

    if event_ids:
        rows = db.execute(
            select(Order.tier_id, Order.currency, func.sum(Order.total_minor))
            .where(
                Order.event_id.in_(event_ids),
                Order.status == OrderStatus.PAID,
                Order.total_minor > 0,
            )
            .group_by(Order.tier_id, Order.currency)
        ).all()

        for tier_id, currency, amount in rows:
            tier_revenue.setdefault(int(tier_id), {})[str(currency)] = int(amount or 0)

    reserved = db.scalar(
        select(func.coalesce(func.sum(TicketTier.reserved), 0)).where(
            TicketTier.event_id.in_(event_ids)
        )
    ) if event_ids else 0

    tickets_sold = sum(bucket["tickets_sold"] for bucket in orders.values())
    refunded_orders = sum(bucket["refunded_orders"] for bucket in orders.values())
    refunded_tickets = sum(bucket["refunded_tickets"] for bucket in orders.values())
    paid_orders = sum(bucket["paid_orders"] for bucket in orders.values())
    paid_tickets_sold = sum(bucket["paid_tickets_sold"] for bucket in orders.values())
    free_registration_orders = sum(
        bucket["free_registration_orders"] for bucket in orders.values()
    )
    free_registrations = sum(
        bucket["free_registrations"] for bucket in orders.values()
    )

    referrals = _referral_performance(db, event_ids)

    return OrganiserInsights(
        organiser_id=organiser.id,
        starts_after=starts_after,
        starts_before=starts_before,
        totals=EventInsightTotals(
            events=len(events),
            published_events=published,
            draft_events=draft,
            paid_orders=paid_orders,
            paid_tickets_sold=paid_tickets_sold,
            free_registration_orders=free_registration_orders,
            free_registrations=free_registrations,
            tickets_sold=tickets_sold,
            tickets_checked_in=sum(checked_in.values()),
            reserved_tickets=int(reserved or 0),
            refunded_orders=refunded_orders,
            refunded_tickets=refunded_tickets,
            revenue_by_currency=[
                CurrencyAmount(currency=currency, amount_minor=amount)
                for currency, amount in sorted(revenue_by_currency.items())
            ],
        ),
        by_event=[
            EventActivity(
                event_id=event.id,
                title=event.title,
                status=str(event.status),
                currency=event.currency,
                tickets_sold=orders.get(event.id, {}).get("tickets_sold", 0),
                paid_tickets_sold=orders.get(event.id, {}).get("paid_tickets_sold", 0),
                free_registrations=orders.get(event.id, {}).get("free_registrations", 0),
                tickets_checked_in=checked_in.get(event.id, 0),
                paid_orders=orders.get(event.id, {}).get("paid_orders", 0),
                refunded_orders=orders.get(event.id, {}).get("refunded_orders", 0),
                revenue_minor=sum(revenue.get(event.id, {}).values()),
            )
            for event in events
        ],
        by_tier=[
            TierRevenue(
                event_id=tier.event_id,
                tier_id=tier.id,
                name=tier.name,
                sold=tier.sold,
                remaining=tier.quantity - tier.sold - tier.reserved,
                revenue_minor=sum(tier_revenue.get(tier.id, {}).values()),
            )
            for tier in tiers
        ],
        referrals=referrals,
    )


def _referral_performance(
    db: Session, event_ids: list[int]
) -> ReferralPerformance:
    """Return referral attribution and commission totals."""
    if not event_ids:
        return ReferralPerformance(
            attributed_orders=0,
            active_links=0,
            commission_by_currency=[],
            reversed_commission_by_currency=[],
        )

    attributed = db.scalar(
        select(func.count())
        .select_from(PromoterAttribution)
        .join(Order, PromoterAttribution.order_id == Order.id)
        .where(Order.event_id.in_(event_ids))
    )

    active_links = db.scalar(
        select(func.count())
        .select_from(PromoterLink)
        .where(
            PromoterLink.event_id.in_(event_ids),
            PromoterLink.is_active.is_(True),
        )
    )

    commission_rows = db.execute(
        select(CommissionLedger.currency, func.sum(CommissionLedger.amount_minor))
        .where(
            CommissionLedger.event_id.in_(event_ids),
            CommissionLedger.status.in_(["pending", "approved", "paid"]),
        )
        .group_by(CommissionLedger.currency)
    ).all()

    reversed_rows = db.execute(
        select(CommissionLedger.currency, func.sum(CommissionLedger.amount_minor))
        .where(
            CommissionLedger.event_id.in_(event_ids),
            CommissionLedger.status == "reversed",
        )
        .group_by(CommissionLedger.currency)
    ).all()

    return ReferralPerformance(
        attributed_orders=int(attributed or 0),
        active_links=int(active_links or 0),
        commission_by_currency=_currency_amounts(commission_rows),
        reversed_commission_by_currency=_currency_amounts(reversed_rows),
    )


def _count(db: Session, model, *conditions) -> int:
    statement = select(func.count()).select_from(model)

    if conditions:
        statement = statement.where(*conditions)

    return int(db.scalar(statement) or 0)


def admin_insights(db: Session) -> AdminInsights:
    """Return platform-wide analytics for administrators."""
    revenue_rows = db.execute(
        select(Order.currency, func.sum(Order.total_minor))
        .where(
            Order.status == OrderStatus.PAID,
            Order.total_minor > 0,
        )
        .group_by(Order.currency)
    ).all()

    tickets_sold = int(
        db.scalar(
            select(func.coalesce(func.sum(Order.quantity), 0)).where(
                Order.status == OrderStatus.PAID
            )
        )
        or 0
    )
    paid_tickets_sold = int(
        db.scalar(
            select(func.coalesce(func.sum(Order.quantity), 0)).where(
                Order.status == OrderStatus.PAID,
                Order.total_minor > 0,
            )
        )
        or 0
    )
    free_registrations = int(
        db.scalar(
            select(func.coalesce(func.sum(Order.quantity), 0)).where(
                Order.status == OrderStatus.PAID,
                Order.total_minor == 0,
            )
        )
        or 0
    )
    free_registration_orders = _count(
        db, Order, Order.status == OrderStatus.PAID, Order.total_minor == 0
    )

    events = db.scalars(
        select(Event).order_by(Event.starts_at.desc()).limit(50)
    ).all()
    event_ids = [event.id for event in events]
    event_revenue = _revenue_rows(db, event_ids)
    event_orders = _order_rows(db, event_ids)
    checked_in = _checked_in_rows(db, event_ids)

    status_rows = db.execute(
        select(Event.status, func.count(Event.id)).group_by(Event.status)
    ).all()

    refund_rows = db.execute(
        select(RefundRequest.status, func.count(RefundRequest.id)).group_by(
            RefundRequest.status
        )
    ).all()

    open_refunds = _count(
        db,
        RefundRequest,
        RefundRequest.status.in_(["pending", "approved", "processing"]),
    )

    totals = AdminInsightTotals(
        users=_count(db, User),
        attendees=_count(db, User, User.role == UserRole.ATTENDEE),
        organisers=_count(db, User, User.role == UserRole.ORGANISER),
        admins=_count(db, User, User.role == UserRole.ADMIN),
        active_users=_count(db, User, User.is_active.is_(True)),
        events=_count(db, Event),
        published_events=_count(
            db, Event, Event.status == EventStatus.PUBLISHED
        ),
        communities=_count(db, EventSeries),
        community_members=_count(
            db, CommunityMembership, CommunityMembership.status == "active"
        ),
        paid_orders=_count(
            db, Order, Order.status == OrderStatus.PAID, Order.total_minor > 0
        ),
        free_registration_orders=free_registration_orders,
        paid_tickets_sold=paid_tickets_sold,
        free_registrations=free_registrations,
        refunded_orders=_count(db, Order, Order.status == OrderStatus.REFUNDED),
        tickets_sold=tickets_sold,
        tickets_checked_in=_count(db, Ticket, Ticket.status == TicketStatus.USED),
        open_refund_requests=open_refunds,
        revenue_by_currency=_currency_amounts(revenue_rows),
    )

    return AdminInsights(
        totals=totals,
        events_by_status=[
            StatusCount(key=str(status), count=int(count))
            for status, count in status_rows
        ],
        refunds_by_status=[
            StatusCount(key=str(status), count=int(count))
            for status, count in refund_rows
        ],
        top_events=[
            EventActivity(
                event_id=event.id,
                title=event.title,
                status=str(event.status),
                currency=event.currency,
                tickets_sold=event_orders.get(event.id, {}).get("tickets_sold", 0),
                paid_tickets_sold=event_orders.get(event.id, {}).get("paid_tickets_sold", 0),
                free_registrations=event_orders.get(event.id, {}).get("free_registrations", 0),
                tickets_checked_in=checked_in.get(event.id, 0),
                paid_orders=event_orders.get(event.id, {}).get("paid_orders", 0),
                refunded_orders=0,
                revenue_minor=sum(event_revenue.get(event.id, {}).values()),
            )
            for event in sorted(
                events,
                key=lambda item: sum(event_revenue.get(item.id, {}).values()),
                reverse=True,
            )[:10]
        ],
    )
