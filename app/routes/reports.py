
from fastapi import APIRouter

from app.core.dependencies import DbSession, EventReportAccess
from app.routes.responses import FORBIDDEN, NOT_FOUND, UNAUTHORIZED
from app.schemas.event import EventReport
from app.services import report_service


router = APIRouter(prefix="/events", tags=["Reports"])


@router.get(
    "/{event_id}/report",
    response_model=EventReport,
    summary="Sales report for an event",
    description=(
        "The event organiser, accepted Managers and accepted Finance crew "
        "members can view this report. It includes tickets sold, tickets "
        "remaining, check-ins and revenue in kobo. Refunded orders are "
        "not counted."
    ),
    responses={
        **UNAUTHORIZED,
        **FORBIDDEN,
        **NOT_FOUND,
    },
)
def event_report(
    event: EventReportAccess,
    db: DbSession,
):
    return report_service.get_event_report(db, event)
