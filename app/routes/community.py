from fastapi import APIRouter, File, UploadFile, status
from fastapi.responses import Response

from app.core.config import get_settings
from app.core.dependencies import (
    AttendeeUser,
    CurrentUser,
    DbSession,
    OrganiserUser,
    OptionalUser,
)
from app.core.rate_limit import upload_limit
from app.routes.responses import (
    BAD_REQUEST,
    CONFLICT,
    FORBIDDEN,
    NOT_FOUND,
    UNAUTHORIZED,
)
from app.schemas.community import (
    AnnouncementCreate,
    AnnouncementRead,
    CommunityCreate,
    CommunityDetail,
    CommunityInvitationRead,
    CommunityMemberInvite,
    CommunityMemberRead,
    CommunityMemberRoleUpdate,
    CommunityRead,
    CommunityUpdate,
    FollowRead,
    InvitationCreate,
    InvitationRead,
)
from app.schemas.event import EventRead
from app.schemas.pagination import Page
from app.services import community_service
from app.utils.pagination import PageQuery

router = APIRouter(prefix="/community", tags=["Community"])


# --------------------------------------------------
# COMMUNITIES
# --------------------------------------------------


@router.post(
    "/communities",
    response_model=CommunityRead,
    status_code=status.HTTP_201_CREATED,
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def create_community(
    data: CommunityCreate,
    organiser: OrganiserUser,
    db: DbSession,
):
    return community_service.create_community(db, organiser, data)


@router.get(
    "/communities",
    response_model=list[CommunityRead],
)
def list_communities(db: DbSession):
    return community_service.list_public_communities(db)


@router.get(
    "/my/communities",
    response_model=list[CommunityRead],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_communities(
    organiser: OrganiserUser,
    db: DbSession,
):
    return community_service.list_my_communities(db, organiser)


@router.get(
    "/my/community-invitations",
    response_model=list[CommunityInvitationRead],
    summary="List pending invitations to join communities",
    responses={**UNAUTHORIZED},
)
def list_my_community_invitations(user: CurrentUser, db: DbSession):
    return community_service.list_my_community_invitations(db, user)


@router.get(
    "/my/joined",
    response_model=list[CommunityRead],
    summary="Communities I am a member of",
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_joined_communities(user: CurrentUser, db: DbSession):
    return community_service.list_communities_i_joined(db, user)


@router.get(
    "/communities/{community_id}",
    response_model=CommunityDetail,
    summary="Get a community profile",
    responses={**NOT_FOUND},
)
def get_community(
    community_id: int, db: DbSession, user: OptionalUser
):
    community = community_service.get_viewable_community(db, community_id, user)

    return CommunityDetail(
        **CommunityRead.model_validate(community).model_dump(),
        members_count=community_service.community_members_count(
            db, community.id
        ),
    )


@router.get(
    "/communities/{community_id}/membership",
    response_model=CommunityMemberRead | None,
    summary="Get my membership in a community",
    responses={**UNAUTHORIZED, **NOT_FOUND},
)
def get_my_community_membership(
    community_id: int, user: CurrentUser, db: DbSession
):
    return community_service.get_my_membership(db, community_id, user)


@router.patch(
    "/communities/{community_id}",
    response_model=CommunityRead,
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def update_community(
    community_id: int,
    data: CommunityUpdate,
    user: CurrentUser,
    db: DbSession,
):
    return community_service.update_community(
        db, community_id, user, data
    )


@router.put(
    "/communities/{community_id}/image",
    response_model=CommunityRead,
    summary="Upload a community image",
    dependencies=[upload_limit],
    responses={
        **BAD_REQUEST,
        **UNAUTHORIZED,
        **FORBIDDEN,
        **NOT_FOUND,
        503: {"description": "Image storage is not configured"},
    },
)
async def upload_community_image(
    community_id: int,
    user: CurrentUser,
    db: DbSession,
    file: UploadFile = File(description="The community image"),
):
    data = await file.read(get_settings().media_max_upload_bytes + 1)

    return community_service.set_community_image(
        db, community_id, user, data, file.content_type
    )


# --------------------------------------------------
# MEMBERSHIP
# --------------------------------------------------


@router.post(
    "/communities/{community_id}/join",
    response_model=CommunityMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Join a public community",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def join_community(community_id: int, user: CurrentUser, db: DbSession):
    return community_service.join_community(db, user, community_id)


@router.post(
    "/communities/{community_id}/accept",
    response_model=CommunityMemberRead,
    summary="Accept a community invitation",
    responses={**UNAUTHORIZED, **NOT_FOUND},
)
def accept_invitation(community_id: int, user: CurrentUser, db: DbSession):
    return community_service.accept_invitation(db, user, community_id)


@router.delete(
    "/communities/{community_id}/leave",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def leave_community(community_id: int, user: CurrentUser, db: DbSession):
    community_service.leave_community(db, user, community_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/communities/{community_id}/members",
    response_model=Page[CommunityMemberRead],
    summary="List community members",
    responses={**NOT_FOUND},
)
def list_members(
    community_id: int,
    db: DbSession,
    page_params: PageQuery,
    user: OptionalUser,
):
    return community_service.list_members(db, community_id, page_params, user)


@router.post(
    "/communities/{community_id}/members",
    response_model=CommunityMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Invite a user into a community",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def invite_member(
    community_id: int,
    data: CommunityMemberInvite,
    user: CurrentUser,
    db: DbSession,
):
    community = community_service.get_community(db, community_id)

    return community_service.invite_member(db, community, user, data)


@router.patch(
    "/communities/{community_id}/members/{member_id}",
    response_model=CommunityMemberRead,
    summary="Change a community member's role",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def update_member_role(
    community_id: int,
    member_id: int,
    data: CommunityMemberRoleUpdate,
    user: CurrentUser,
    db: DbSession,
):
    community = community_service.get_community(db, community_id)

    return community_service.update_member_role(
        db, community, user, member_id, data.role
    )


@router.delete(
    "/communities/{community_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a community member",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def remove_member(
    community_id: int,
    member_id: int,
    user: CurrentUser,
    db: DbSession,
):
    community = community_service.get_community(db, community_id)
    community_service.remove_member(db, community, user, member_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------
# COMMUNITY EVENTS
# --------------------------------------------------


@router.get(
    "/communities/{community_id}/events",
    response_model=list[EventRead],
    summary="List a community's events",
    responses={**NOT_FOUND},
)
def list_community_events(
    community_id: int, db: DbSession, user: OptionalUser
):
    return community_service.list_community_events(db, community_id, user)


@router.post(
    "/communities/{community_id}/events/{event_id}",
    status_code=status.HTTP_201_CREATED,
    summary="Add an event to a community",
    description="Community administrators only, and only the owner's events.",
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND, **CONFLICT},
)
def associate_event(
    community_id: int,
    event_id: int,
    user: CurrentUser,
    db: DbSession,
):
    community = community_service.get_community(db, community_id)
    link = community_service.associate_event(db, community, user, event_id)

    return {"id": link.id, "community_id": community_id, "event_id": event_id}


@router.delete(
    "/communities/{community_id}/events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def dissociate_event(
    community_id: int,
    event_id: int,
    user: CurrentUser,
    db: DbSession,
):
    community = community_service.get_community(db, community_id)
    community_service.dissociate_event(db, community, user, event_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------
# COMMUNITY ANNOUNCEMENTS
# --------------------------------------------------


@router.post(
    "/announcements",
    response_model=AnnouncementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Publish a community announcement",
    description=(
        "Community administrators only. Members of the community are "
        "notified in-app and by email."
    ),
    responses={**UNAUTHORIZED, **FORBIDDEN, **NOT_FOUND},
)
def publish_announcement(
    data: AnnouncementCreate,
    user: CurrentUser,
    db: DbSession,
):
    return community_service.publish_announcement(db, user, data)


@router.get(
    "/communities/{community_id}/announcements",
    response_model=list[AnnouncementRead],
)
def list_community_announcements(
    community_id: int,
    db: DbSession,
    user: OptionalUser,
):
    return community_service.list_community_announcements(
        db, community_id, user
    )


# --------------------------------------------------
# ORGANISER FOLLOWS
# --------------------------------------------------


@router.post(
    "/organisers/{organiser_id}/follow",
    response_model=FollowRead,
    status_code=status.HTTP_201_CREATED,
    responses={**UNAUTHORIZED, **FORBIDDEN, **CONFLICT},
)
def follow_organiser(
    organiser_id: int,
    attendee: AttendeeUser,
    db: DbSession,
):
    return community_service.follow_organiser(
        db, attendee, organiser_id
    )


@router.delete(
    "/organisers/{organiser_id}/follow",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def unfollow_organiser(
    organiser_id: int,
    attendee: AttendeeUser,
    db: DbSession,
):
    community_service.unfollow_organiser(
        db, attendee, organiser_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/my/following",
    response_model=list[FollowRead],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_following(
    attendee: AttendeeUser,
    db: DbSession,
):
    return community_service.list_followed_organisers(
        db, attendee
    )


# --------------------------------------------------
# EVENT INVITATIONS
# --------------------------------------------------


@router.post(
    "/events/{event_id}/invitations",
    response_model=InvitationRead,
    status_code=status.HTTP_201_CREATED,
    responses={**UNAUTHORIZED, **FORBIDDEN, **CONFLICT},
)
def invite_to_event(
    event_id: int,
    data: InvitationCreate,
    organiser: OrganiserUser,
    db: DbSession,
):
    return community_service.invite_to_event(
        db, organiser, event_id, data
    )


@router.get(
    "/my/invitations",
    response_model=list[InvitationRead],
    responses={**UNAUTHORIZED, **FORBIDDEN},
)
def list_my_invitations(
    attendee: AttendeeUser,
    db: DbSession,
):
    return community_service.list_my_invitations(
        db, attendee
    )
