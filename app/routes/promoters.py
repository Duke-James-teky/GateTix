
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import (
    AdminUser,
    CurrentUser,
    DbSession,
    OrganiserUser,
    OwnedEvent,
    require_admin,
)
from app.models.enums import ApplicationStatus
from app.routes.responses import CONFLICT, FORBIDDEN, NOT_FOUND, UNAUTHORIZED
from app.schemas.pagination import Page
from app.schemas.promoter import (
    AttributedOrderRead,
    CommissionRead,
    EventPromoterPerformanceRead,
    PromoterApplicationDecision,
    PromoterApplicationRead,
    ApprovedPromoterRead,
    PromoterLinkCreate,
    PromoterLinkRead,
    PromoterStatusRead,
)
from app.services import promoter_service
from app.utils.pagination import PageQuery


router = APIRouter(prefix="/promoters", tags=["GateTix Agents"])


@router.post(
    "/applications",
    response_model=PromoterApplicationRead,
    summary="Apply to become a GateTix promoter",
    description=(
        "Submit an application to become a GateTix promoter. "
        "Only one pending application is allowed per user. "
        "Rejected applicants may apply again."
    ),
    responses={**UNAUTHORIZED, **CONFLICT},
)
def apply_to_become_promoter(
    current_user: CurrentUser,
    db: DbSession,
):
    return promoter_service.apply_to_become_promoter(db, current_user)


@router.get(
    "/applications",
    response_model=Page[PromoterApplicationRead],
    summary="List promoter applications",
    description=(
        "Admin only. Lists promoter applications, oldest first. "
        "Use status=pending to see applications awaiting review."
    ),
    dependencies=[Depends(require_admin)],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_promoter_applications(
    db: DbSession,
    page_params: PageQuery,
    status: Annotated[
        ApplicationStatus | None,
        Query(description="Filter applications by status"),
    ] = None,
):
    return promoter_service.list_promoter_applications(
        db, page_params, status
    )


@router.patch(
    "/applications/{application_id}",
    response_model=PromoterApplicationRead,
    summary="Approve or reject a promoter application",
    description=(
        "Admin only. The application ID identifies the application, "
        "not the applicant. Approval grants promoter eligibility "
        "without changing the user's account role. A decision is final."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def review_promoter_application(
    application_id: int,
    decision: PromoterApplicationDecision,
    admin: AdminUser,
    db: DbSession,
):
    return promoter_service.review_promoter_application(
        db, application_id, admin, decision
    )



@router.get(
    "/approved",
    response_model=list[ApprovedPromoterRead],
    summary="List approved promoters an organiser can assign",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_approved_promoters(
    organiser: OrganiserUser,
    db: DbSession,
):
    return promoter_service.list_approved_promoters(db)


@router.post(
    "/events/{event_id}/links",
    response_model=PromoterLinkRead,
    status_code=201,
    summary="Create an event promoter link",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def create_event_promoter_link(
    data: PromoterLinkCreate,
    event: OwnedEvent,
    organiser: OrganiserUser,
    db: DbSession,
):
    return promoter_service.create_promoter_link(db, event, organiser, data)


@router.get(
    "/events/{event_id}/links",
    response_model=list[PromoterLinkRead],
    summary="List promoter links for an event",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def list_event_promoter_links(
    event: OwnedEvent,
    organiser: OrganiserUser,
    db: DbSession,
):
    return promoter_service.list_event_promoter_links(db, event, organiser)


@router.get(
    "/me/links",
    response_model=list[PromoterLinkRead],
    summary="List my promoter links",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_promoter_links(current_user: CurrentUser, db: DbSession):
    return promoter_service.list_my_promoter_links(db, current_user)


@router.patch(
    "/links/{link_id}/deactivate",
    response_model=PromoterLinkRead,
    summary="Deactivate an event promoter link",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def deactivate_promoter_link(
    link_id: int,
    organiser: OrganiserUser,
    db: DbSession,
):
    return promoter_service.deactivate_promoter_link(db, link_id, organiser)


@router.get(
    "/me/commissions",
    response_model=list[CommissionRead],
    summary="View my promoter commissions",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_commissions(current_user: CurrentUser, db: DbSession):
    return promoter_service.list_my_commissions(db, current_user)


@router.get(
    "/me",
    response_model=PromoterStatusRead,
    summary="My GateTix Agents status",
    description=(
        "Your own promoter standing: whether you are approved, the status of "
        "your latest application, how many referral links you have and how "
        "many orders your links brought in."
    ),
    responses={**UNAUTHORIZED},
)
def my_promoter_status(current_user: CurrentUser, db: DbSession):
    return promoter_service.promoter_status(db, current_user)


@router.get(
    "/me/attributed-orders",
    response_model=Page[AttributedOrderRead],
    summary="Orders my referral links brought in",
    description=(
        "Approved promoters only. Every order attributed to one of your links, "
        "newest first, with the commission recorded for it. An order shows a "
        "commission only after a *verified* successful payment; a still-pending "
        "or refunded order is listed without one."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_attributed_orders(
    current_user: CurrentUser,
    db: DbSession,
    page_params: PageQuery,
):
    return promoter_service.list_attributed_orders(
        db, current_user, page_params
    )


@router.get(
    "/events/{event_id}/performance",
    response_model=EventPromoterPerformanceRead,
    summary="Referral performance for one of my events",
    description=(
        "Owning organiser only. Per referral link: attributed orders, paid and "
        "refunded orders, revenue and commission, all in the event's currency "
        "and in minor units."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def event_promoter_performance(
    event: OwnedEvent,
    organiser: OrganiserUser,
    db: DbSession,
):
    return promoter_service.event_promoter_performance(db, event, organiser)


@router.patch(
    "/links/{link_id}/activate",
    response_model=PromoterLinkRead,
    summary="Re-activate an event promoter link",
    description=(
        "Owning organiser only. Turning a link back on never deletes the "
        "attributions or commission already recorded against it."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def activate_promoter_link(
    link_id: int,
    organiser: OrganiserUser,
    db: DbSession,
):
    return promoter_service.activate_promoter_link(db, link_id, organiser)
