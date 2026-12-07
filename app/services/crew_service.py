
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.models.enums import UserRole
from app.models.event import Event
from app.models.growth import EventTeamMember
from app.models.user import User
from app.schemas.crew import CrewRole
from app.services import email_templates, notification_service
from app.services.audit_service import log_event_action


def _get_event(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)

    if event is None:
        raise NotFoundError("Event not found")

    return event


def _require_event_owner(event: Event, actor: User) -> None:
    if event.organiser_id != actor.id:
        raise ForbiddenError(
            "Only the event organiser can manage the event team"
        )


def _commit(db: Session) -> None:
    """Commit a crew operation and safely handle database errors."""
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "This operation conflicts with existing team data"
        ) from exc
    except Exception:
        db.rollback()
        raise


def invite_member(
    db: Session,
    event_id: int,
    actor: User,
    user_id: int | None,
    role: CrewRole,
    email: str | None = None,
) -> EventTeamMember:
    event = _get_event(db, event_id)
    _require_event_owner(event, actor)

    if user_id is None and email:
        invitee = db.query(User).filter(
            func.lower(User.email) == email.strip().lower()
        ).first()
        if invitee is None:
            raise NotFoundError("No active GateTix account was found for that email")
        user_id = invitee.id

    if user_id is None:
        raise ConflictError("Provide a GateTix user ID or account email")

    if user_id == actor.id:
        raise ConflictError(
            "You cannot invite yourself to your own event team"
        )

    invitee = db.get(User, user_id)

    if invitee is None or not invitee.is_active:
        raise NotFoundError("User not found or inactive")

    if invitee.role != UserRole.ATTENDEE:
        raise ConflictError(
            "Only attendees can be invited to an event team"
        )

    existing = (
        db.query(EventTeamMember)
        .filter(
            EventTeamMember.event_id == event_id,
            EventTeamMember.user_id == user_id,
        )
        .first()
    )

    if existing is not None:
        if existing.status != "rejected":
            raise ConflictError(
                "This user already has an active or accepted team invitation"
            )

        existing.role = role
        existing.status = "pending"
        existing.invited_by = actor.id
        existing.accepted_at = None
        existing.responded_at = None

        member = existing
        action = "crew.invitation.resent"

    else:
        member = EventTeamMember(
            event_id=event_id,
            user_id=user_id,
            role=role,
            status="pending",
            invited_by=actor.id,
        )

        db.add(member)
        action = "crew.invitation.sent"

    log_event_action(
        db,
        event_id=event_id,
        actor_id=actor.id,
        action=action,
        details={
            "invited_user_id": user_id,
            "role": role,
        },
    )

    notification_service.notify(
        db,
        user_id=user_id,
        notification_type="crew.invitation",
        title=f"You are invited to join the {event.title} team",
        body=(
            f"{actor.name} invited you to join this event as {role}. "
            "Open your GateTix invitations to accept or decline."
        ),
        resource_type="event",
        resource_id=event_id,
        email=email_templates.crew_invitation(
            invitee.name,
            event.title,
            actor.name,
            role,
        ),
    )

    _commit(db)
    db.refresh(member)

    return member


def respond_to_invitation(
    db: Session,
    invitation_id: int,
    actor: User,
    response: str,
) -> EventTeamMember:
    if response not in ("accepted", "rejected"):
        raise ConflictError("Invalid invitation response")

    invitation = (
        db.query(EventTeamMember)
        .filter(EventTeamMember.id == invitation_id)
        .with_for_update()
        .first()
    )

    if invitation is None:
        raise NotFoundError("Team invitation not found")

    if invitation.user_id != actor.id:
        raise ForbiddenError(
            "You can only respond to your own team invitations"
        )

    if invitation.status != "pending":
        raise ConflictError(
            "This invitation has already been responded to"
        )

    now = datetime.now(timezone.utc)

    invitation.status = response
    invitation.responded_at = now

    if response == "accepted":
        invitation.accepted_at = now

    log_event_action(
        db,
        event_id=invitation.event_id,
        actor_id=actor.id,
        action=f"crew.invitation.{response}",
        details={
            "team_member_id": invitation.id,
            "role": invitation.role,
        },
    )

    _commit(db)
    db.refresh(invitation)

    return invitation


def list_team_members(
    db: Session,
    event_id: int,
    actor: User,
) -> list[EventTeamMember]:
    event = _get_event(db, event_id)
    _require_event_owner(event, actor)

    return (
        db.query(EventTeamMember)
        .filter(EventTeamMember.event_id == event_id)
        .order_by(EventTeamMember.created_at.desc())
        .all()
    )


def update_member_role(
    db: Session,
    event_id: int,
    member_id: int,
    actor: User,
    role: CrewRole,
) -> EventTeamMember:
    event = _get_event(db, event_id)
    _require_event_owner(event, actor)

    member = db.get(EventTeamMember, member_id)

    if member is None or member.event_id != event_id:
        raise NotFoundError("Team member not found")

    if member.status != "accepted":
        raise ConflictError(
            "You can only change the role of an accepted team member"
        )

    old_role = member.role
    member.role = role

    log_event_action(
        db,
        event_id=event_id,
        actor_id=actor.id,
        action="crew.member.role_updated",
        details={
            "team_member_id": member.id,
            "user_id": member.user_id,
            "old_role": old_role,
            "new_role": role,
        },
    )

    _commit(db)
    db.refresh(member)

    return member


def remove_member(
    db: Session,
    event_id: int,
    member_id: int,
    actor: User,
) -> None:
    event = _get_event(db, event_id)
    _require_event_owner(event, actor)

    member = db.get(EventTeamMember, member_id)

    if member is None or member.event_id != event_id:
        raise NotFoundError("Team member not found")

    log_event_action(
        db,
        event_id=event_id,
        actor_id=actor.id,
        action="crew.member.removed",
        details={
            "team_member_id": member.id,
            "user_id": member.user_id,
            "role": member.role,
        },
    )

    db.delete(member)
    _commit(db)


def list_my_pending_invitations(
    db: Session,
    actor: User,
) -> list[EventTeamMember]:
    """List pending event-team invitations sent to the current user."""
    return (
        db.query(EventTeamMember)
        .filter(
            EventTeamMember.user_id == actor.id,
            EventTeamMember.status == "pending",
        )
        .order_by(EventTeamMember.created_at.desc())
        .all()
    )



def list_my_assignments(db: Session, actor: User) -> list[dict]:
    """Return only events where the current user accepted a crew invitation."""
    rows = (
        db.query(EventTeamMember, Event, User)
        .join(Event, Event.id == EventTeamMember.event_id)
        .join(User, User.id == Event.organiser_id)
        .filter(
            EventTeamMember.user_id == actor.id,
            EventTeamMember.status == "accepted",
        )
        .order_by(Event.starts_at.asc(), Event.id.asc())
        .all()
    )

    return [
        {
            "event_id": event.id,
            "event_title": event.title,
            "starts_at": event.starts_at,
            "ends_at": event.ends_at,
            "venue": event.venue,
            "city": event.city,
            "organiser_name": organiser.name,
            "role": member.role,
        }
        for member, event, organiser in rows
    ]
