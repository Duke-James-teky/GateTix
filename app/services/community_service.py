"""Communities: profiles, membership, announcements and community events.

A community is an ``EventSeries`` owned by one organiser. The owner always has
administrative rights; everyone else acts through a ``CommunityMembership``.
"""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.models.enums import UserRole
from app.models.event import Event
from app.models.growth import (
    CommunityAnnouncement,
    CommunityMembership,
    EventInvitation,
    EventSeries,
    OrganiserFollow,
    SeriesEvent,
)
from app.models.user import User
from app.schemas.community import (
    AnnouncementCreate,
    CommunityCreate,
    CommunityMemberInvite,
    CommunityUpdate,
    InvitationCreate,
)
from app.services import email_templates, media_service, notification_service
from app.utils.pagination import PageParams, paginate


ACTIVE_MEMBER = "active"


# ---------------------------------------------------------------
# Lookups and permissions
# ---------------------------------------------------------------


def get_community(db: Session, community_id: int) -> EventSeries:
    """Return a community or raise 404."""
    community = db.get(EventSeries, community_id)

    if community is None:
        raise NotFoundError("Community not found")

    return community


def get_viewable_community(
    db: Session, community_id: int, user: User | None = None
) -> EventSeries:
    """Return a public community or a private one the user was invited to or joined."""
    community = get_community(db, community_id)

    if community.is_public:
        return community

    if user is not None and community.organiser_id == user.id:
        return community

    if user is not None:
        membership_id = db.scalar(
            select(CommunityMembership.id).where(
                CommunityMembership.community_id == community.id,
                CommunityMembership.user_id == user.id,
                CommunityMembership.status.in_((ACTIVE_MEMBER, "invited")),
            )
        )
        if membership_id is not None:
            return community

    # Keep private communities indistinguishable from missing communities.
    raise NotFoundError("Community not found")


def get_my_membership(
    db: Session, community_id: int, user: User
) -> CommunityMembership | None:
    """Return only the signed-in user's membership, if one exists."""
    get_viewable_community(db, community_id, user)
    return db.scalar(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.user_id == user.id,
        )
    )


def _lock_community(db: Session, community_id: int) -> EventSeries:
    community = db.scalar(
        select(EventSeries)
        .where(EventSeries.id == community_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if community is None:
        raise NotFoundError("Community not found")

    return community


def is_admin(db: Session, community: EventSeries, user: User | None) -> bool:
    """Return True when the user may administer this community."""
    if user is None:
        return False

    if community.organiser_id == user.id:
        return True

    membership = db.scalar(
        select(CommunityMembership.id).where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.user_id == user.id,
            CommunityMembership.role == "admin",
            CommunityMembership.status == ACTIVE_MEMBER,
        )
    )

    return membership is not None


def _require_admin(
    db: Session, community: EventSeries, user: User
) -> None:
    if not is_admin(db, community, user):
        raise ForbiddenError(
            "Only community administrators can manage this community"
        )


def member_ids(db: Session, community_id: int) -> list[int]:
    """Return the active member ids of a community."""
    return list(
        db.scalars(
            select(CommunityMembership.user_id).where(
                CommunityMembership.community_id == community_id,
                CommunityMembership.status == ACTIVE_MEMBER,
            )
        ).all()
    )


# ---------------------------------------------------------------
# Communities
# ---------------------------------------------------------------


def create_community(
    db: Session, organiser: User, data: CommunityCreate
) -> EventSeries:
    community = EventSeries(
        organiser_id=organiser.id,
        title=data.title,
        description=data.description,
        is_public=data.is_public,
        recurrence="none",
    )
    db.add(community)
    db.commit()
    db.refresh(community)

    return community


def list_public_communities(db: Session) -> list[EventSeries]:
    statement = (
        select(EventSeries)
        .where(EventSeries.is_public.is_(True))
        .order_by(EventSeries.created_at.desc())
    )

    return list(db.scalars(statement).all())


def list_my_communities(
    db: Session, organiser: User
) -> list[EventSeries]:
    statement = (
        select(EventSeries)
        .where(EventSeries.organiser_id == organiser.id)
        .order_by(EventSeries.created_at.desc())
    )

    return list(db.scalars(statement).all())


def list_communities_i_joined(
    db: Session, user: User
) -> list[EventSeries]:
    """List communities the user is an active member of."""
    statement = (
        select(EventSeries)
        .join(
            CommunityMembership,
            CommunityMembership.community_id == EventSeries.id,
        )
        .where(
            CommunityMembership.user_id == user.id,
            CommunityMembership.status == ACTIVE_MEMBER,
        )
        .order_by(EventSeries.created_at.desc())
    )

    return list(db.scalars(statement).all())


def list_my_community_invitations(
    db: Session, user: User
) -> list[dict]:
    """List community invitations addressed to the signed-in user."""
    rows = db.execute(
        select(CommunityMembership, EventSeries, User)
        .join(EventSeries, EventSeries.id == CommunityMembership.community_id)
        .join(User, User.id == EventSeries.organiser_id)
        .where(
            CommunityMembership.user_id == user.id,
            CommunityMembership.status == "invited",
        )
        .order_by(CommunityMembership.created_at.desc(), CommunityMembership.id.desc())
    ).all()

    return [
        {
            "id": membership.id,
            "community_id": community.id,
            "community_title": community.title,
            "community_description": community.description,
            "community_image_url": community.image_url,
            "organiser_name": organiser.name,
            "role": membership.role,
            "created_at": membership.created_at,
        }
        for membership, community, organiser in rows
    ]


def get_public_community(db: Session, community_id: int) -> EventSeries:
    community = get_community(db, community_id)

    if not community.is_public:
        raise NotFoundError("Community not found")

    return community


def community_members_count(db: Session, community_id: int) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(CommunityMembership)
            .where(
                CommunityMembership.community_id == community_id,
                CommunityMembership.status == ACTIVE_MEMBER,
            )
        )
        or 0
    )


def update_community(
    db: Session,
    community_id: int,
    organiser: User,
    data: CommunityUpdate,
) -> EventSeries:
    community = _lock_community(db, community_id)

    _require_admin(db, community, organiser)

    updates = data.model_dump(exclude_unset=True)

    if not updates:
        raise ConflictError("Provide at least one field to update")

    for field, value in updates.items():
        setattr(community, field, value)

    db.commit()
    db.refresh(community)

    return community


def set_community_image(
    db: Session,
    community_id: int,
    actor: User,
    data: bytes,
    content_type: str | None,
) -> EventSeries:
    """Upload a community image to Cloudinary and store its reference."""
    community = _lock_community(db, community_id)

    _require_admin(db, community, actor)

    result = media_service.upload_image(
        data,
        content_type=content_type,
        kind="community",
        public_id=f"community-{community.id}",
    )

    previous = community.image_public_id
    community.image_url = result["url"][:512]
    community.image_public_id = result["public_id"][:255]

    db.commit()
    db.refresh(community)

    if previous and previous != community.image_public_id:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    return community


# ---------------------------------------------------------------
# Membership
# ---------------------------------------------------------------


def join_community(
    db: Session, user: User, community_id: int
) -> CommunityMembership:
    """Join a public community."""
    community = get_community(db, community_id)

    if not community.is_public:
        raise ForbiddenError(
            "This community is private. Ask an administrator for an invitation."
        )

    if community.organiser_id == user.id:
        raise ConflictError("You own this community")

    existing = db.scalar(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.user_id == user.id,
        )
    )

    if existing is not None and existing.status == ACTIVE_MEMBER:
        raise ConflictError("You are already a member of this community")

    if existing is not None:
        existing.status = ACTIVE_MEMBER
        existing.role = "member"
        membership = existing
    else:
        membership = CommunityMembership(
            community_id=community.id,
            user_id=user.id,
            role="member",
            status=ACTIVE_MEMBER,
        )
        db.add(membership)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("You are already a member of this community") from None

    db.refresh(membership)

    return membership


def leave_community(
    db: Session, user: User, community_id: int
) -> None:
    community = get_community(db, community_id)

    if community.organiser_id == user.id:
        raise ConflictError("The owner cannot leave their own community")

    membership = db.scalar(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.user_id == user.id,
            CommunityMembership.status == ACTIVE_MEMBER,
        )
    )

    if membership is None:
        raise NotFoundError("You are not a member of this community")

    membership.status = "removed"
    db.commit()


def list_members(
    db: Session,
    community_id: int,
    params: PageParams,
    actor: User | None = None,
) -> dict:
    """List active members after validating the caller can view the community."""
    get_viewable_community(db, community_id, actor)

    query = (
        select(CommunityMembership)
        .where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.status == ACTIVE_MEMBER,
        )
        .order_by(CommunityMembership.id)
    )

    return paginate(db, query, params)


def invite_member(
    db: Session,
    community: EventSeries,
    actor: User,
    data: CommunityMemberInvite,
) -> CommunityMembership:
    """Invite a user to a community and notify them."""
    _require_admin(db, community, actor)

    invitee = db.get(User, data.user_id)

    if invitee is None or not invitee.is_active:
        raise NotFoundError("User not found")

    if invitee.id == community.organiser_id:
        raise ConflictError("This user owns the community")

    if data.role not in ("admin", "member"):
        raise ConflictError("Unsupported community role")

    existing = db.scalar(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.user_id == invitee.id,
        )
    )

    if existing is not None and existing.status != "removed":
        raise ConflictError("This user is already a member or was invited")

    if existing is not None:
        existing.status = "invited"
        existing.role = data.role
        existing.invited_by = actor.id
        membership = existing
    else:
        membership = CommunityMembership(
            community_id=community.id,
            user_id=invitee.id,
            role=data.role,
            status="invited",
            invited_by=actor.id,
        )
        db.add(membership)

    notification_service.notify(
        db,
        user_id=invitee.id,
        notification_type="community.invitation",
        title=f"You are invited to {community.title}",
        body=(
            f"{actor.name} invited you to join {community.title}. "
            "Accept the invitation from your community page."
        ),
        resource_type="community",
        resource_id=community.id,
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This user is already a member or was invited") from None

    db.refresh(membership)

    return membership


def accept_invitation(
    db: Session, user: User, community_id: int
) -> CommunityMembership:
    """Accept an invitation to join a community."""
    membership = db.scalar(
        select(CommunityMembership)
        .where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.user_id == user.id,
            CommunityMembership.status == "invited",
        )
        .with_for_update()
    )

    if membership is None:
        raise NotFoundError("Community invitation not found")

    membership.status = ACTIVE_MEMBER
    db.commit()
    db.refresh(membership)

    return membership


def update_member_role(
    db: Session,
    community: EventSeries,
    actor: User,
    member_id: int,
    role: str,
) -> CommunityMembership:
    """Change a member's role. Only community administrators may do this."""
    _require_admin(db, community, actor)

    if role not in ("admin", "member"):
        raise ConflictError("Unsupported community role")

    membership = db.scalar(
        select(CommunityMembership)
        .where(
            CommunityMembership.id == member_id,
            CommunityMembership.community_id == community.id,
        )
        .with_for_update()
    )

    if membership is None:
        raise NotFoundError("Community member not found")

    if membership.status != ACTIVE_MEMBER:
        raise ConflictError("This membership is not active")

    membership.role = role
    db.commit()
    db.refresh(membership)

    return membership


def remove_member(
    db: Session,
    community: EventSeries,
    actor: User,
    member_id: int,
) -> None:
    """Remove a member from a community."""
    _require_admin(db, community, actor)

    membership = db.scalar(
        select(CommunityMembership)
        .where(
            CommunityMembership.id == member_id,
            CommunityMembership.community_id == community.id,
        )
        .with_for_update()
    )

    if membership is None:
        raise NotFoundError("Community member not found")

    if membership.status == "removed":
        raise ConflictError("This member has already been removed")

    membership.status = "removed"
    db.commit()


# ---------------------------------------------------------------
# Community events
# ---------------------------------------------------------------


def associate_event(
    db: Session,
    community: EventSeries,
    actor: User,
    event_id: int,
) -> SeriesEvent:
    """Add one of the community owner's events to a community."""
    _require_admin(db, community, actor)

    event = db.get(Event, event_id)

    if event is None:
        raise NotFoundError("Event not found")

    if event.organiser_id != community.organiser_id:
        raise ForbiddenError(
            "A community can only include events of its owner"
        )

    existing = db.scalar(
        select(SeriesEvent).where(
            SeriesEvent.series_id == community.id,
            SeriesEvent.event_id == event.id,
        )
    )

    if existing is not None:
        raise ConflictError("This event is already part of the community")

    link = SeriesEvent(series_id=community.id, event_id=event.id)
    db.add(link)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "This event is already part of the community"
        ) from None

    db.refresh(link)

    return link


def dissociate_event(
    db: Session,
    community: EventSeries,
    actor: User,
    event_id: int,
) -> None:
    _require_admin(db, community, actor)

    link = db.scalar(
        select(SeriesEvent).where(
            SeriesEvent.series_id == community.id,
            SeriesEvent.event_id == event_id,
        )
    )

    if link is None:
        raise NotFoundError("This event is not part of the community")

    db.delete(link)
    db.commit()


def list_community_events(
    db: Session, community_id: int, actor: User | None = None
) -> list[Event]:
    """List the events associated with a viewable community, soonest first."""
    get_viewable_community(db, community_id, actor)
    return list(
        db.scalars(
            select(Event)
            .join(SeriesEvent, SeriesEvent.event_id == Event.id)
            .where(SeriesEvent.series_id == community_id)
            .order_by(Event.starts_at, Event.id)
        ).all()
    )


# ---------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------


def publish_announcement(
    db: Session,
    organiser: User,
    data: AnnouncementCreate,
) -> CommunityAnnouncement:
    if data.series_id is not None:
        community = get_community(db, data.series_id)

        _require_admin(db, community, organiser)

    announcement = CommunityAnnouncement(
        organiser_id=organiser.id,
        series_id=data.series_id,
        title=data.title,
        body=data.body,
        published_at=datetime.now(timezone.utc),
    )

    db.add(announcement)
    db.flush()

    if data.series_id is not None:
        for user_id in member_ids(db, data.series_id):
            notification_service.notify(
                db,
                user_id=user_id,
                notification_type="community.announcement",
                title=f"{community.title}: {data.title}",
                body=data.body,
                resource_type="community",
                resource_id=community.id,
                email=email_templates.community_announcement(
                    _name(db, user_id),
                    community.title,
                    data.title,
                    data.body,
                ),
            )

    db.commit()
    db.refresh(announcement)

    return announcement


def list_community_announcements(
    db: Session, community_id: int, actor: User | None = None
) -> list[CommunityAnnouncement]:
    get_viewable_community(db, community_id, actor)

    statement = (
        select(CommunityAnnouncement)
        .where(
            CommunityAnnouncement.series_id == community_id,
            CommunityAnnouncement.published_at.is_not(None),
        )
        .order_by(CommunityAnnouncement.published_at.desc())
    )

    return list(db.scalars(statement).all())


def _name(db: Session, user_id: int) -> str:
    user = db.get(User, user_id)

    return user.name if user is not None else "there"


# ---------------------------------------------------------------
# Following organisers and event invitations
# ---------------------------------------------------------------


def follow_organiser(
    db: Session, attendee: User, organiser_id: int
) -> OrganiserFollow:
    if attendee.id == organiser_id:
        raise ConflictError("You cannot follow yourself")

    organiser = db.get(User, organiser_id)

    if organiser is None or not organiser.is_active:
        raise NotFoundError("Organiser not found")

    if organiser.role != UserRole.ORGANISER:
        raise ConflictError("This user is not an organiser")

    existing = db.scalar(
        select(OrganiserFollow).where(
            OrganiserFollow.follower_id == attendee.id,
            OrganiserFollow.organiser_id == organiser_id,
        )
    )

    if existing is not None:
        raise ConflictError("You already follow this organiser")

    follow = OrganiserFollow(
        follower_id=attendee.id,
        organiser_id=organiser_id,
    )
    db.add(follow)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("You already follow this organiser") from None

    db.refresh(follow)

    return follow


def unfollow_organiser(
    db: Session, attendee: User, organiser_id: int
) -> None:
    follow = db.scalar(
        select(OrganiserFollow).where(
            OrganiserFollow.follower_id == attendee.id,
            OrganiserFollow.organiser_id == organiser_id,
        )
    )

    if follow is None:
        raise NotFoundError("You are not following this organiser")

    db.delete(follow)
    db.commit()


def list_followed_organisers(
    db: Session, attendee: User
) -> list[OrganiserFollow]:
    statement = (
        select(OrganiserFollow)
        .where(OrganiserFollow.follower_id == attendee.id)
        .order_by(OrganiserFollow.created_at.desc())
    )

    return list(db.scalars(statement).all())


def invite_to_event(
    db: Session,
    organiser: User,
    event_id: int,
    data: InvitationCreate,
) -> EventInvitation:
    event = db.get(Event, event_id)

    if event is None:
        raise NotFoundError("Event not found")

    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only invite users to your own events")

    invitee = db.get(User, data.invitee_id)

    if invitee is None or not invitee.is_active:
        raise NotFoundError("Attendee not found")

    if invitee.id == organiser.id:
        raise ConflictError("You cannot invite yourself")

    if invitee.role != UserRole.ATTENDEE:
        raise ConflictError("Invitations can only be sent to attendees")

    existing = db.scalar(
        select(EventInvitation).where(
            EventInvitation.event_id == event_id,
            EventInvitation.invitee_id == invitee.id,
        )
    )

    if existing is not None:
        raise ConflictError("This user has already been invited")

    invitation = EventInvitation(
        event_id=event_id,
        inviter_id=organiser.id,
        invitee_id=invitee.id,
    )
    db.add(invitation)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This user has already been invited") from None

    db.refresh(invitation)

    return invitation


def list_my_invitations(
    db: Session, attendee: User
) -> list[EventInvitation]:
    statement = (
        select(EventInvitation)
        .where(EventInvitation.invitee_id == attendee.id)
        .order_by(EventInvitation.created_at.desc())
    )

    return list(db.scalars(statement).all())
