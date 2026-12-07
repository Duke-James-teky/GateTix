from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.enums import ApplicationStatus, UserRole
from app.models.organiser_application import OrganiserApplication
from app.models.user import User
from app.schemas.admin import OrganiserDecision
from app.schemas.organiser import OrganiserApplicationCreate
from app.services import email_templates, notification_service
from app.services.audit_service import record_admin_action
from app.utils.pagination import PageParams, paginate


def apply_to_become_organiser(
    db: Session, user: User, data: OrganiserApplicationCreate
) -> OrganiserApplication:
    """Create a pending application. A user may have only one pending at a time."""
    pending = db.scalar(
        select(OrganiserApplication).where(
            OrganiserApplication.user_id == user.id,
            OrganiserApplication.status == ApplicationStatus.PENDING,
        )
    )
    if pending is not None:
        raise ConflictError("You already have a pending application")

    application = OrganiserApplication(
        user_id=user.id,
        organisation_name=data.organisation_name,
        application_details=data.model_dump(exclude={"organisation_name"}, mode="json"),
    )
    db.add(application)
    try:
        db.commit()
    except IntegrityError:
        # Two applications raced; the database's one-pending-per-user rule caught it.
        db.rollback()
        raise ConflictError("You already have a pending application") from None
    return application


def list_applications(
    db: Session, params: PageParams, status: ApplicationStatus | None = None
) -> dict:
    """List organiser applications, oldest first, optionally filtered by status."""
    query = select(OrganiserApplication)
    if status is not None:
        query = query.where(OrganiserApplication.status == status)
    query = query.order_by(OrganiserApplication.id)
    return paginate(db, query, params)


def review_application(
    db: Session, application_id: int, admin: User, decision: OrganiserDecision
) -> OrganiserApplication:
    """Approve or reject a pending application. Approval makes the applicant an organiser."""
    application = db.scalar(
        select(OrganiserApplication)
        .where(OrganiserApplication.id == application_id)
        .with_for_update()
    )
    if application is None:
        raise NotFoundError("Application not found")

    if application.status != ApplicationStatus.PENDING:
        raise ConflictError("This application has already been reviewed")

    application.status = ApplicationStatus(decision.status)
    application.reviewed_by = admin.id

    applicant = db.get(User, application.user_id)
    approved = application.status == ApplicationStatus.APPROVED

    if applicant is not None and approved:
        applicant.role = UserRole.ORGANISER

    if applicant is not None:
        notification_service.notify(
            db,
            user_id=applicant.id,
            notification_type="organiser.decision",
            title=(
                "Your organiser application was approved"
                if approved
                else "Your organiser application was reviewed"
            ),
            body=(
                f"Your application for {application.organisation_name} was "
                + ("approved." if approved else "not approved this time.")
            ),
            resource_type="organiser_application",
            resource_id=application.id,
            email=email_templates.organiser_decision(
                applicant.name,
                application.organisation_name,
                approved,
            ),
        )

    record_admin_action(
        db,
        actor_id=admin.id,
        action=f"organiser_application.{application.status.value}",
        target_type="organiser_application",
        target_id=application.id,
        details={
            "user_id": application.user_id,
            "organisation_name": application.organisation_name,
            "status": application.status.value,
        },
    )

    db.commit()
    return application