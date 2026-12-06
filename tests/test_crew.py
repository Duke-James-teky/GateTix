
from app.models.enums import UserRole
from app.models.growth import EventTeamMember


API = "/api/v1"


def add_invitation(
    db,
    event,
    organiser,
    user,
    role="checkin",
    status="pending",
):
    invitation = EventTeamMember(
        event_id=event.id,
        user_id=user.id,
        role=role,
        status=status,
        invited_by=organiser.id,
    )
    db.add(invitation)
    db.commit()
    db.refresh(invitation)
    return invitation


# ---------------------------------------------------------
# INVITATION VISIBILITY AND RESPONSES
# ---------------------------------------------------------


def test_user_can_see_their_pending_invitations(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    invitation = add_invitation(db, event, organiser, attendee)

    response = client.get(
        f"{API}/crew/invitations",
        headers=auth(attendee),
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == invitation.id
    assert data[0]["event_id"] == event.id
    assert data[0]["user_id"] == attendee.id
    assert data[0]["status"] == "pending"


def test_user_cannot_see_another_users_invitations(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    invited_user = make_user()
    another_user = make_user()
    event = make_event(organiser)

    add_invitation(db, event, organiser, invited_user)

    response = client.get(
        f"{API}/crew/invitations",
        headers=auth(another_user),
    )

    assert response.status_code == 200
    assert response.json() == []


def test_pending_invitations_exclude_accepted_and_rejected(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    add_invitation(db, event, organiser, attendee)
    add_invitation(
        db, event, organiser, make_user(), status="accepted"
    )
    add_invitation(
        db, event, organiser, make_user(), status="rejected"
    )

    response = client.get(
        f"{API}/crew/invitations",
        headers=auth(attendee),
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 1
    assert data[0]["user_id"] == attendee.id
    assert data[0]["status"] == "pending"


def test_user_can_accept_their_own_invitation(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    invitation = add_invitation(db, event, organiser, attendee)

    response = client.post(
        f"{API}/crew/invitations/{invitation.id}/respond",
        headers=auth(attendee),
        json={"status": "accepted"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["accepted_at"] is not None


def test_user_can_reject_their_own_invitation(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    invitation = add_invitation(db, event, organiser, attendee)

    response = client.post(
        f"{API}/crew/invitations/{invitation.id}/respond",
        headers=auth(attendee),
        json={"status": "rejected"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"


def test_user_cannot_respond_to_another_users_invitation(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    invited_user = make_user()
    another_user = make_user()
    event = make_event(organiser)

    invitation = add_invitation(db, event, organiser, invited_user)

    response = client.post(
        f"{API}/crew/invitations/{invitation.id}/respond",
        headers=auth(another_user),
        json={"status": "accepted"},
    )

    assert response.status_code == 403


def test_user_cannot_respond_to_an_already_accepted_invitation(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    invitation = add_invitation(
        db, event, organiser, attendee, status="accepted"
    )

    response = client.post(
        f"{API}/crew/invitations/{invitation.id}/respond",
        headers=auth(attendee),
        json={"status": "rejected"},
    )

    assert response.status_code == 409


# ---------------------------------------------------------
# ORGANISER INVITATION MANAGEMENT
# ---------------------------------------------------------


def test_organiser_can_invite_an_attendee(
    client, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    response = client.post(
        f"{API}/crew/events/{event.id}/invitations",
        headers=auth(organiser),
        json={
            "user_id": attendee.id,
            "role": "marketing",
        },
    )

    assert response.status_code == 201
    assert response.json()["user_id"] == attendee.id
    assert response.json()["role"] == "marketing"
    assert response.json()["status"] == "pending"


def test_organiser_cannot_invite_themselves(
    client, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.post(
        f"{API}/crew/events/{event.id}/invitations",
        headers=auth(organiser),
        json={
            "user_id": organiser.id,
            "role": "checkin",
        },
    )

    assert response.status_code == 409


def test_non_owner_cannot_invite_team_members(
    client, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    another_organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    response = client.post(
        f"{API}/crew/events/{event.id}/invitations",
        headers=auth(another_organiser),
        json={
            "user_id": attendee.id,
            "role": "checkin",
        },
    )

    assert response.status_code == 403


def test_organiser_cannot_invite_the_same_user_twice(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    add_invitation(db, event, organiser, attendee)

    response = client.post(
        f"{API}/crew/events/{event.id}/invitations",
        headers=auth(organiser),
        json={
            "user_id": attendee.id,
            "role": "marketing",
        },
    )

    assert response.status_code == 409


def test_organiser_can_resend_a_rejected_invitation(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    add_invitation(
        db, event, organiser, attendee, status="rejected"
    )

    response = client.post(
        f"{API}/crew/events/{event.id}/invitations",
        headers=auth(organiser),
        json={
            "user_id": attendee.id,
            "role": "support",
        },
    )

    assert response.status_code == 201
    assert response.json()["status"] == "pending"
    assert response.json()["role"] == "support"


# ---------------------------------------------------------
# TEAM MEMBER LISTING
# ---------------------------------------------------------


def test_organiser_can_list_event_team(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    invitation = add_invitation(
        db, event, organiser, attendee, status="accepted"
    )

    response = client.get(
        f"{API}/crew/events/{event.id}/members",
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["id"] == invitation.id


def test_non_owner_cannot_list_event_team(
    client, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    another_organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.get(
        f"{API}/crew/events/{event.id}/members",
        headers=auth(another_organiser),
    )

    assert response.status_code == 403


# ---------------------------------------------------------
# TEAM ROLE MANAGEMENT
# ---------------------------------------------------------


def test_organiser_can_update_accepted_member_role(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    member = add_invitation(
        db, event, organiser, attendee,
        role="checkin", status="accepted"
    )

    response = client.patch(
        f"{API}/crew/events/{event.id}/members/{member.id}/role",
        headers=auth(organiser),
        json={"role": "manager"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "manager"


def test_non_owner_cannot_update_member_role(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    another_organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    member = add_invitation(
        db, event, organiser, attendee, status="accepted"
    )

    response = client.patch(
        f"{API}/crew/events/{event.id}/members/{member.id}/role",
        headers=auth(another_organiser),
        json={"role": "manager"},
    )

    assert response.status_code == 403


def test_organiser_cannot_change_role_of_pending_member(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    member = add_invitation(db, event, organiser, attendee)

    response = client.patch(
        f"{API}/crew/events/{event.id}/members/{member.id}/role",
        headers=auth(organiser),
        json={"role": "manager"},
    )

    assert response.status_code == 409


# ---------------------------------------------------------
# TEAM MEMBER REMOVAL
# ---------------------------------------------------------



def test_organiser_can_remove_team_member(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    member = add_invitation(
        db, event, organiser, attendee, status="accepted"
    )

    member_id = member.id

    response = client.delete(
        f"{API}/crew/events/{event.id}/members/{member_id}",
        headers=auth(organiser),
    )

    assert response.status_code == 204

    db.expire_all()
    assert db.get(EventTeamMember, member_id) is None


def test_non_owner_cannot_remove_team_member(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    another_organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    member = add_invitation(
        db, event, organiser, attendee, status="accepted"
    )

    response = client.delete(
        f"{API}/crew/events/{event.id}/members/{member.id}",
        headers=auth(another_organiser),
    )

    assert response.status_code == 403
    assert db.get(EventTeamMember, member.id) is not None



def test_organiser_can_invite_by_account_email(
    client, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    response = client.post(
        f"{API}/crew/events/{event.id}/invitations",
        headers=auth(organiser),
        json={"email": attendee.email.upper(), "role": "checkin"},
    )

    assert response.status_code == 201
    assert response.json()["user_id"] == attendee.id
    assert response.json()["role"] == "checkin"


def test_user_can_list_only_their_accepted_crew_assignments(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    crew_member = make_user()
    another_member = make_user()
    event = make_event(organiser)

    accepted = add_invitation(
        db, event, organiser, crew_member, role="checkin", status="accepted"
    )
    other_event = make_event(organiser)
    add_invitation(
        db, other_event, organiser, crew_member, role="finance", status="pending"
    )
    add_invitation(
        db, event, organiser, another_member, role="manager", status="accepted"
    )

    response = client.get(
        f"{API}/crew/me/events",
        headers=auth(crew_member),
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["event_id"] == event.id
    assert payload[0]["event_title"] == event.title
    assert payload[0]["role"] == accepted.role
    assert payload[0]["organiser_name"] == organiser.name


def test_anonymous_user_cannot_list_crew_assignments(client):
    response = client.get(f"{API}/crew/me/events")
    assert response.status_code == 401
