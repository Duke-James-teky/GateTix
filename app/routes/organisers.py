from fastapi import APIRouter, status
from sqlalchemy import select

from app.core.dependencies import AttendeeUser, CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.models.organiser_application import OrganiserApplication
from app.routes.responses import CONFLICT, FORBIDDEN, UNAUTHORIZED
from app.schemas.organiser import OrganiserApplicationCreate, OrganiserApplicationRead
from app.services import organiser_service

router = APIRouter(prefix="/organisers", tags=["Organisers"])


@router.post(
    "/apply",
    response_model=OrganiserApplicationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Apply to become an organiser",
    description=(
        "Only attendees can apply. You may have one pending application at a time. "
        "An admin approves or rejects it."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **CONFLICT},
)
def apply(data: OrganiserApplicationCreate, user: AttendeeUser, db: DbSession):
    return organiser_service.apply_to_become_organiser(db, user, data)


@router.get(
    "/me/application",
    response_model=OrganiserApplicationRead,
    summary="Show my latest organiser application",
    description=(
        "Returns the caller's most recent organiser application so the "
        "status (pending, approved or rejected) can be shown. 404 when the "
        "user has never applied."
    ),
    responses={**UNAUTHORIZED, 404: {"description": "No application found"}},
)
def my_application(user: CurrentUser, db: DbSession):
    application = db.scalar(
        select(OrganiserApplication)
        .where(OrganiserApplication.user_id == user.id)
        .order_by(OrganiserApplication.id.desc())
    )

    if application is None:
        raise NotFoundError("No organiser application found")

    return application
