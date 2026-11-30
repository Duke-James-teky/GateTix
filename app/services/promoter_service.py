
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.enums import ApplicationStatus
from app.models.growth import PromoterProfile
from app.models.user import User
from app.schemas.promoter import PromoterApplicationDecision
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

    db.commit()

    return application
