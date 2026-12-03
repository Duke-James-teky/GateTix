from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from app.core.dependencies import AdminUser, DbSession, OrganiserUser
from app.routes.responses import BAD_REQUEST, FORBIDDEN, NOT_FOUND, UNAUTHORIZED
from app.schemas.insights import AdminInsights, OrganiserInsights
from app.services import insights_service

router = APIRouter(prefix="/insights", tags=["GateTix Insights"])


@router.get(
    "/organiser",
    response_model=OrganiserInsights,
    summary="My organiser analytics",
    description=(
        "Organisers only. Totals for your own events: ticket sales, revenue "
        "per currency, reservations, refunds, check-ins, tier performance and "
        "referral commissions. Revenue never mixes currencies."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def organiser_insights(
    organiser: OrganiserUser,
    db: DbSession,
    starts_after: Annotated[
        AwareDatetime | None,
        Query(description="Only events starting at or after this time"),
    ] = None,
    starts_before: Annotated[
        AwareDatetime | None,
        Query(description="Only events starting at or before this time"),
    ] = None,
    event_id: Annotated[
        int | None,
        Query(description="Restrict the report to one of your events"),
    ] = None,
):
    return insights_service.organiser_insights(
        db,
        organiser,
        starts_after=starts_after,
        starts_before=starts_before,
        event_id=event_id,
    )


@router.get(
    "/admin",
    response_model=AdminInsights,
    summary="Platform analytics",
    description=(
        "Admin only. Accounts, events, communities, ticket sales, paid "
        "revenue per currency and refund statuses across the platform. "
        "No private account data is included."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def admin_insights(admin: AdminUser, db: DbSession):
    return insights_service.admin_insights(db)
