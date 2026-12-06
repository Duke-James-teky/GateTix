
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenError, NotFoundError, UnauthorizedError
from app.core.security import decode_access_token_claims
from app.database.session import get_db
from app.models.enums import UserRole
from app.models.event import Event
from app.models.growth import EventTeamMember
from app.models.order import Order
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.models.user_session import UserSession


bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    db: DbSession,
) -> User:
    """Load an authenticated user and validate their login session."""

    if credentials is None:
        raise UnauthorizedError("Not authenticated")

    claims = decode_access_token_claims(credentials.credentials)

    if claims is None:
        raise UnauthorizedError("Invalid or expired token")

    user_id, session_id = claims

    # Session-based authentication is required.
    if session_id is None:
        raise UnauthorizedError("Invalid or expired session")

    now = datetime.now(timezone.utc)

    session = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
    )

    if session is None:
        raise UnauthorizedError("Session expired or revoked. Please log in again.")

    user = db.get(User, user_id)

    if user is None or not user.is_active:
        raise UnauthorizedError("Invalid or expired token")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_optional_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    db: DbSession,
) -> User | None:
    """Return the logged-in user, or None for an anonymous visitor."""
    if credentials is None:
        return None

    try:
        return get_current_user(credentials, db)
    except (UnauthorizedError, ForbiddenError):
        return None


OptionalUser = Annotated[User | None, Depends(get_optional_user)]


def require_roles(*allowed_roles: UserRole) -> Callable[..., User]:
    """Require one of the specified global user roles."""

    def role_checker(current_user: CurrentUser) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenError(
                "You do not have permission to do this"
            )

        return current_user

    return role_checker


require_attendee = require_roles(UserRole.ATTENDEE)
require_buyer = require_roles(UserRole.ATTENDEE, UserRole.ORGANISER)
require_dashboard_viewer = require_roles(
    UserRole.ATTENDEE,
    UserRole.ORGANISER,
    UserRole.ADMIN,
)
require_organiser = require_roles(UserRole.ORGANISER)
require_admin = require_roles(UserRole.ADMIN)

AttendeeUser = Annotated[User, Depends(require_attendee)]
BuyerUser = Annotated[User, Depends(require_buyer)]
DashboardViewerUser = Annotated[User, Depends(require_dashboard_viewer)]
OrganiserUser = Annotated[User, Depends(require_organiser)]
AdminUser = Annotated[User, Depends(require_admin)]


def get_owned_event(
    event_id: int,
    organiser: OrganiserUser,
    db: DbSession,
) -> Event:
    """Load an event and ensure the calling organiser owns it."""

    event = db.get(Event, event_id)

    if event is None:
        raise NotFoundError("Event not found")

    if event.organiser_id != organiser.id:
        raise ForbiddenError(
            "You can only manage your own events"
        )

    return event


def get_owned_tier(
    tier_id: int,
    organiser: OrganiserUser,
    db: DbSession,
) -> TicketTier:
    """Load a ticket tier and ensure its event belongs to the organiser."""

    tier = db.get(TicketTier, tier_id)

    if tier is None:
        raise NotFoundError("Ticket tier not found")

    event = db.get(Event, tier.event_id)

    if event is None or event.organiser_id != organiser.id:
        raise ForbiddenError(
            "You can only manage tiers of your own events"
        )

    return tier


def get_own_order(
    order_id: int,
    buyer: BuyerUser,
    db: DbSession,
) -> Order:
    """Load an order and ensure it belongs to the calling user."""

    order = db.get(Order, order_id)

    if order is None:
        raise NotFoundError("Order not found")

    if order.attendee_id != buyer.id:
        raise ForbiddenError(
            "You can only access your own orders"
        )

    return order


def require_event_crew_roles(
    *allowed_crew_roles: str,
) -> Callable[..., Event]:
    """
    Allow the event organiser or an accepted crew member
    with one of the specified event-specific roles.
    """

    def event_role_checker(
        event_id: int,
        current_user: CurrentUser,
        db: DbSession,
    ) -> Event:
        event = db.get(Event, event_id)

        if event is None:
            raise NotFoundError("Event not found")

        # The event owner always retains access.
        if event.organiser_id == current_user.id:
            return event

        membership = (
            db.query(EventTeamMember)
            .filter(
                EventTeamMember.event_id == event_id,
                EventTeamMember.user_id == current_user.id,
                EventTeamMember.status == "accepted",
                EventTeamMember.role.in_(allowed_crew_roles),
            )
            .first()
        )

        if membership is None:
            raise ForbiddenError(
                "You do not have the required crew permission for this event"
            )

        return event

    return event_role_checker


# Event-specific permission aliases.
CheckInEvent = Annotated[
    Event,
    Depends(require_event_crew_roles("manager", "checkin")),
]

EventManageAccess = Annotated[
    Event,
    Depends(require_event_crew_roles("manager")),
]

EventReportAccess = Annotated[
    Event,
    Depends(require_event_crew_roles("manager", "finance")),
]

OwnedEvent = Annotated[Event, Depends(get_owned_event)]
OwnedTier = Annotated[TicketTier, Depends(get_owned_tier)]
OwnOrder = Annotated[Order, Depends(get_own_order)]
