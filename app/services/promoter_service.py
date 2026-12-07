
from datetime import datetime, timezone
import secrets
import string

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models.enums import ApplicationStatus, OrderStatus
from app.models.event import Event
from app.models.growth import (
    CommissionLedger,
    PromoterAttribution,
    PromoterLink,
    PromoterProfile,
)
from app.models.order import Order
from app.models.user import User
from app.schemas.promoter import PromoterApplicationDecision, PromoterLinkCreate
from app.services import email_templates, notification_service
from app.services.audit_service import record_admin_action
from app.utils.pagination import PageParams, paginate


def apply_to_become_promoter(
    db: Session, user: User
) -> PromoterProfile:
    """Create a promoter application. Only one pending application is allowed."""

    existing_pending = db.scalar(
        select(PromoterProfile).where(
            PromoterProfile.user_id == user.id,
            PromoterProfile.status == ApplicationStatus.PENDING,
        )
    )

    if existing_pending is not None:
        raise ConflictError("You already have a pending promoter application")

    existing_approved = db.scalar(
        select(PromoterProfile).where(
            PromoterProfile.user_id == user.id,
            PromoterProfile.status == ApplicationStatus.APPROVED,
        )
    )

    if existing_approved is not None:
        raise ConflictError("You are already an approved GateTix promoter")

    application = PromoterProfile(user_id=user.id)

    db.add(application)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "You already have a pending promoter application"
        ) from None

    return application


def list_approved_promoters(db: Session) -> list[dict]:
    """List active, approved promoters without exposing private account details."""
    rows = db.execute(
        select(User.id, User.name)
        .join(PromoterProfile, PromoterProfile.user_id == User.id)
        .where(
            PromoterProfile.status == ApplicationStatus.APPROVED,
            User.is_active.is_(True),
        )
        .group_by(User.id, User.name)
        .order_by(func.lower(User.name), User.id)
    ).all()
    return [{"user_id": user_id, "name": name} for user_id, name in rows]


def list_promoter_applications(
    db: Session,
    params: PageParams,
    status: ApplicationStatus | None = None,
) -> dict:
    """List promoter applications for administrative review."""

    query = select(PromoterProfile)

    if status is not None:
        query = query.where(PromoterProfile.status == status)

    query = query.order_by(PromoterProfile.id)

    return paginate(db, query, params)


def review_promoter_application(
    db: Session,
    application_id: int,
    admin: User,
    decision: PromoterApplicationDecision,
) -> PromoterProfile:
    """Approve or reject a pending promoter application."""

    if decision.status not in (
        ApplicationStatus.APPROVED,
        ApplicationStatus.REJECTED,
    ):
        raise ConflictError("Invalid promoter application decision")

    application = db.scalar(
        select(PromoterProfile)
        .where(PromoterProfile.id == application_id)
        .with_for_update()
    )

    if application is None:
        raise NotFoundError("Promoter application not found")

    if application.status != ApplicationStatus.PENDING:
        raise ConflictError("This promoter application has already been reviewed")

    application.status = decision.status
    application.reviewed_by = admin.id
    application.reviewed_at = datetime.now(timezone.utc)

    applicant = db.get(User, application.user_id)
    approved = application.status == ApplicationStatus.APPROVED

    if applicant is not None:
        notification_service.notify(
            db,
            user_id=applicant.id,
            notification_type="promoter.decision",
            title=(
                "You are now an approved GateTix promoter"
                if approved
                else "Your promoter application was reviewed"
            ),
            body=(
                "You can now be assigned event referral links."
                if approved
                else "Your promoter application was not approved this time."
            ),
            resource_type="promoter_application",
            resource_id=application.id,
            email=email_templates.promoter_decision(applicant.name, approved),
        )

    record_admin_action(
        db,
        actor_id=admin.id,
        action=f"promoter_application.{application.status.value}",
        target_type="promoter_application",
        target_id=application.id,
        details={
            "user_id": application.user_id,
            "status": application.status.value,
        },
    )

    db.commit()

    return application



def _new_referral_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "GT" + "".join(secrets.choice(alphabet) for _ in range(8))


def create_promoter_link(
    db: Session, event: Event, organiser: User, data: PromoterLinkCreate
) -> PromoterLink:
    """Create an event referral link for an approved promoter."""
    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only create links for your own events")

    approved = db.scalar(
        select(PromoterProfile.id).where(
            PromoterProfile.user_id == data.promoter_id,
            PromoterProfile.status == ApplicationStatus.APPROVED,
        )
    )
    if approved is None:
        raise ConflictError("This user is not an approved GateTix promoter")

    code = (data.code or _new_referral_code()).upper()
    link = PromoterLink(
        event_id=event.id,
        promoter_id=data.promoter_id,
        code=code,
        commission_bps=data.commission_bps,
        is_active=True,
    )
    db.add(link)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This referral code is already in use for this event") from None
    db.refresh(link)
    return link


def list_event_promoter_links(
    db: Session, event: Event, organiser: User
) -> list[PromoterLink]:
    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only view links for your own events")
    return list(
        db.scalars(
            select(PromoterLink)
            .where(PromoterLink.event_id == event.id)
            .order_by(PromoterLink.id.desc())
        ).all()
    )


def list_my_promoter_links(db: Session, promoter: User) -> list[PromoterLink]:
    approved = db.scalar(
        select(PromoterProfile.id).where(
            PromoterProfile.user_id == promoter.id,
            PromoterProfile.status == ApplicationStatus.APPROVED,
        )
    )
    if approved is None:
        raise ForbiddenError("Only approved promoters can view promoter links")
    return list(
        db.scalars(
            select(PromoterLink)
            .where(PromoterLink.promoter_id == promoter.id)
            .order_by(PromoterLink.created_at.desc())
        ).all()
    )


def deactivate_promoter_link(
    db: Session, link_id: int, organiser: User
) -> PromoterLink:
    link = db.get(PromoterLink, link_id)
    if link is None:
        raise NotFoundError("Promoter link not found")
    event = db.get(Event, link.event_id)
    if event is None:
        raise NotFoundError("Event not found")
    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only manage links for your own events")
    if not link.is_active:
        raise ConflictError("This promoter link is already inactive")
    link.is_active = False
    db.commit()
    db.refresh(link)
    return link


def list_my_commissions(db: Session, promoter: User) -> list[CommissionLedger]:
    return list(
        db.scalars(
            select(CommissionLedger)
            .where(CommissionLedger.promoter_id == promoter.id)
            .order_by(CommissionLedger.created_at.desc())
        ).all()
    )


def record_commission_for_verified_payment(db: Session, order: Order) -> CommissionLedger | None:
    """Create a commission only from a trusted, verified successful-payment flow.

    This function deliberately is not called by the simulated /pay endpoint.
    The payment-provider webhook/verification service must call it in the same
    transaction that marks the order paid.
    """
    if order.status != OrderStatus.PAID or order.total_minor <= 0:
        return None

    attribution = db.scalar(
        select(PromoterAttribution).where(
            PromoterAttribution.order_id == order.id
        )
    )
    if attribution is None:
        return None

    existing = db.scalar(
        select(CommissionLedger).where(CommissionLedger.order_id == order.id)
    )
    if existing is not None:
        return existing

    link = db.get(PromoterLink, attribution.promoter_link_id)
    if link is None or link.commission_bps <= 0:
        return None

    amount_minor = (order.total_minor * link.commission_bps) // 10000
    if amount_minor <= 0:
        return None

    ledger = CommissionLedger(
        promoter_id=link.promoter_id,
        event_id=order.event_id,
        order_id=order.id,
        amount_minor=amount_minor,
        currency=order.currency,
        commission_bps=link.commission_bps,
        status="pending",
    )
    db.add(ledger)
    db.flush()
    return ledger


def reverse_commission_for_refund(db: Session, order_id: int) -> None:
    """Mark an order's commission as reversed when its paid order is refunded."""
    db.execute(
        update(CommissionLedger)
        .where(
            CommissionLedger.order_id == order_id,
            CommissionLedger.status.in_(["pending", "approved", "paid"]),
        )
        .values(status="reversed")
    )


def activate_promoter_link(
    db: Session, link_id: int, organiser: User
) -> PromoterLink:
    """Re-activate a referral link. Financial history is never deleted."""
    link = db.get(PromoterLink, link_id)

    if link is None:
        raise NotFoundError("Promoter link not found")

    event = db.get(Event, link.event_id)

    if event is None:
        raise NotFoundError("Event not found")

    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only manage links for your own events")

    if link.is_active:
        raise ConflictError("This promoter link is already active")

    link.is_active = True
    db.commit()
    db.refresh(link)

    return link


def _require_approved_promoter(db: Session, promoter: User) -> None:
    """Refuse promoter-only reads unless the account is approved."""
    approved = db.scalar(
        select(PromoterProfile.id).where(
            PromoterProfile.user_id == promoter.id,
            PromoterProfile.status == ApplicationStatus.APPROVED,
        )
    )

    if approved is None:
        raise ForbiddenError("Only approved promoters can do this")


def promoter_status(db: Session, user: User) -> dict:
    """Return the caller's application state and referral activity."""
    latest = db.scalar(
        select(PromoterProfile)
        .where(PromoterProfile.user_id == user.id)
        .order_by(PromoterProfile.id.desc())
    )

    approved = db.scalar(
        select(PromoterProfile.id).where(
            PromoterProfile.user_id == user.id,
            PromoterProfile.status == ApplicationStatus.APPROVED,
        )
    )

    active_links = db.scalar(
        select(func.count())
        .select_from(PromoterLink)
        .where(
            PromoterLink.promoter_id == user.id,
            PromoterLink.is_active.is_(True),
        )
    )

    attributed = db.scalar(
        select(func.count())
        .select_from(PromoterAttribution)
        .join(
            PromoterLink,
            PromoterAttribution.promoter_link_id == PromoterLink.id,
        )
        .where(PromoterLink.promoter_id == user.id)
    )

    status = None

    if latest is not None:
        status = getattr(latest.status, "value", str(latest.status))

    return {
        "is_approved": approved is not None,
        "status": status,
        "application_id": latest.id if latest is not None else None,
        "reviewed_at": latest.reviewed_at if latest is not None else None,
        "active_links": active_links or 0,
        "attributed_orders": attributed or 0,
    }


def list_attributed_orders(
    db: Session,
    promoter: User,
    params: PageParams,
) -> dict:
    """List the orders a promoter's links brought in, newest first."""
    _require_approved_promoter(db, promoter)

    total = db.scalar(
        select(func.count())
        .select_from(PromoterAttribution)
        .join(
            PromoterLink,
            PromoterAttribution.promoter_link_id == PromoterLink.id,
        )
        .where(PromoterLink.promoter_id == promoter.id)
    )

    rows = db.execute(
        select(PromoterAttribution, Order, Event, PromoterLink, CommissionLedger)
        .join(Order, PromoterAttribution.order_id == Order.id)
        .join(Event, Order.event_id == Event.id)
        .join(
            PromoterLink,
            PromoterAttribution.promoter_link_id == PromoterLink.id,
        )
        .outerjoin(CommissionLedger, CommissionLedger.order_id == Order.id)
        .where(PromoterLink.promoter_id == promoter.id)
        .order_by(PromoterAttribution.id.desc())
        .limit(params.size)
        .offset(params.offset)
    ).all()

    items = [
        {
            "order_id": order.id,
            "event_id": event.id,
            "event_title": event.title,
            "link_id": link.id,
            "referral_code": link.code,
            "quantity": order.quantity,
            "total_minor": order.total_minor,
            "currency": order.currency,
            "order_status": getattr(order.status, "value", str(order.status)),
            "commission_amount_minor": (
                ledger.amount_minor if ledger is not None else 0
            ),
            "commission_status": (
                ledger.status if ledger is not None else None
            ),
            "attributed_at": attribution.attributed_at,
        }
        for attribution, order, event, link, ledger in rows
    ]

    return {
        "items": items,
        "total": total or 0,
        "page": params.page,
        "size": params.size,
    }


def event_promoter_performance(
    db: Session,
    event: Event,
    organiser: User,
) -> dict:
    """Referral performance per link on one of the organiser's events."""
    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only view performance for your own events")

    paid = Order.status == OrderStatus.PAID
    refunded = Order.status == OrderStatus.REFUNDED
    reversed_commission = CommissionLedger.status == "reversed"

    rows = db.execute(
        select(
            PromoterLink.id,
            PromoterLink.code,
            PromoterLink.promoter_id,
            User.name,
            PromoterLink.is_active,
            PromoterLink.commission_bps,
            func.count(PromoterAttribution.id).label("attributed"),
            func.count(case((paid, Order.id))).label("paid_orders"),
            func.count(case((refunded, Order.id))).label("refunded_orders"),
            func.coalesce(
                func.sum(case((paid, Order.total_minor), else_=0)), 0
            ).label("revenue"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CommissionLedger.id.is_not(None)
                            & ~reversed_commission,
                            CommissionLedger.amount_minor,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("commission"),
            func.coalesce(
                func.sum(
                    case(
                        (reversed_commission, CommissionLedger.amount_minor),
                        else_=0,
                    )
                ),
                0,
            ).label("reversed_commission"),
        )
        .join(User, User.id == PromoterLink.promoter_id)
        .outerjoin(
            PromoterAttribution,
            PromoterAttribution.promoter_link_id == PromoterLink.id,
        )
        .outerjoin(Order, PromoterAttribution.order_id == Order.id)
        .outerjoin(CommissionLedger, CommissionLedger.order_id == Order.id)
        .where(PromoterLink.event_id == event.id)
        .group_by(PromoterLink.id, User.name)
        .order_by(PromoterLink.id)
    ).all()

    links = [
        {
            "link_id": row.id,
            "code": row.code,
            "promoter_id": row.promoter_id,
            "promoter_name": row.name,
            "is_active": row.is_active,
            "commission_bps": row.commission_bps,
            "attributed_orders": row.attributed,
            "paid_orders": row.paid_orders,
            "refunded_orders": row.refunded_orders,
            "revenue_minor": int(row.revenue or 0),
            "commission_minor": int(row.commission or 0),
            "reversed_commission_minor": int(row.reversed_commission or 0),
        }
        for row in rows
    ]

    return {
        "event_id": event.id,
        "currency": event.currency,
        "total_attributed_orders": sum(link["attributed_orders"] for link in links),
        "total_paid_orders": sum(link["paid_orders"] for link in links),
        "total_revenue_minor": sum(link["revenue_minor"] for link in links),
        "total_commission_minor": sum(link["commission_minor"] for link in links),
        "total_reversed_commission_minor": sum(
            link["reversed_commission_minor"] for link in links
        ),
        "links": links,
    }
