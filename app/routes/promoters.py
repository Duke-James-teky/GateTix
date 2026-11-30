
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import AdminUser, CurrentUser, DbSession, require_admin
from app.models.enums import ApplicationStatus
from app.routes.responses import CONFLICT, FORBIDDEN, NOT_FOUND, UNAUTHORIZED
from app.schemas.pagination import Page
from app.schemas.promoter import (
    PromoterApplicationDecision,
    PromoterApplicationRead,
)
from app.services import promoter_service
from app.utils.pagination import PageQuery


router = APIRouter(prefix="/promoters", tags=["Promoters"])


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
