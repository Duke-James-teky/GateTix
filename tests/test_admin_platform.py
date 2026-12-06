"""Platform administration: users, moderation and the audit trail."""

from app.models.enums import UserRole

API = "/api/v1"


def test_administrators_can_search_users(client, auth, make_user):
    admin = make_user(role=UserRole.ADMIN)
    make_user(name="Ada Obi", email="ada.obi@example.com")
    make_user(name="Bob Eze", email="bob.eze@example.com")

    body = client.get(
        f"{API}/admin/users", params={"search": "ada"}, headers=auth(admin)
    ).json()

    assert [row["email"] for row in body["items"]] == ["ada.obi@example.com"]


def test_user_listings_never_expose_credentials(client, auth, make_user):
    admin = make_user(role=UserRole.ADMIN)
    make_user()

    body = client.get(f"{API}/admin/users", headers=auth(admin)).json()

    assert body["items"]
    assert "hashed_password" not in body["items"][0]


def test_deactivating_an_account_revokes_its_sessions(
    client, db, auth, make_user
):
    admin = make_user(role=UserRole.ADMIN)
    user = make_user()
    user_headers = auth(user)

    response = client.patch(
        f"{API}/admin/users/{user.id}",
        json={"is_active": False},
        headers=auth(admin),
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert client.get(f"{API}/auth/me", headers=user_headers).status_code == 401


def test_an_administrator_cannot_deactivate_themselves(
    client, auth, make_user
):
    admin = make_user(role=UserRole.ADMIN)

    response = client.patch(
        f"{API}/admin/users/{admin.id}",
        json={"is_active": False},
        headers=auth(admin),
    )

    assert response.status_code == 403


def test_administrative_actions_are_logged(client, auth, make_user):
    admin = make_user(role=UserRole.ADMIN)
    user = make_user()

    client.patch(
        f"{API}/admin/users/{user.id}",
        json={"is_active": False},
        headers=auth(admin),
    )

    activity = client.get(f"{API}/admin/activity", headers=auth(admin)).json()

    assert activity
    assert activity[0]["actor_id"] == admin.id


def test_orders_refunds_and_events_are_listed_for_administrators(
    client, auth, make_user
):
    admin = make_user(role=UserRole.ADMIN)

    for path in ("/admin/orders", "/admin/refunds", "/admin/events"):
        response = client.get(f"{API}{path}", headers=auth(admin))

        assert response.status_code == 200
        assert "items" in response.json()


def test_non_administrators_cannot_use_admin_endpoints(
    client, auth, make_user
):
    attendee = make_user()
    organiser = make_user(role=UserRole.ORGANISER)

    admin_paths = (
        "/admin/users",
        "/admin/orders",
        "/admin/refunds",
        "/admin/activity",
        "/admin/analytics",
        "/admin/communities",
        "/admin/checkin-devices",
        "/admin/sessions",
    )

    for headers in (auth(attendee), auth(organiser)):
        for path in admin_paths:
            assert client.get(f"{API}{path}", headers=headers).status_code == 403

    for path in admin_paths:
        assert client.get(f"{API}{path}").status_code == 401


def test_administrators_can_load_their_personal_tickets_and_orders(
    client, auth, make_user
):
    admin = make_user(role=UserRole.ADMIN)

    for path in ("/tickets", "/orders"):
        response = client.get(f"{API}{path}", headers=auth(admin))

        assert response.status_code == 200
        assert "items" in response.json()



def test_administrator_accounts_cannot_be_deactivated_from_user_management(
    client, auth, make_user
):
    admin = make_user(role=UserRole.ADMIN)
    other_admin = make_user(role=UserRole.ADMIN)

    response = client.patch(
        f"{API}/admin/users/{other_admin.id}",
        json={"is_active": False},
        headers=auth(admin),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Administrator accounts cannot be deactivated through user management"
    )
    assert client.get(f"{API}/auth/me", headers=auth(other_admin)).status_code == 200


def test_admin_analytics_returns_complete_daily_series(client, auth, make_user):
    admin = make_user(role=UserRole.ADMIN)

    response = client.get(
        f"{API}/admin/analytics",
        params={"days": 7},
        headers=auth(admin),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["days"] == 7
    assert len(body["sales_by_day"]) == 7
    assert len(body["checkins_by_day"]) == 7
    assert body["sales_by_day"][0]["day"] == body["checkins_by_day"][0]["day"]
    assert body["sales_by_day"][-1]["day"] == body["checkins_by_day"][-1]["day"]


def test_admin_analytics_rejects_unsupported_date_windows(client, auth, make_user):
    admin = make_user(role=UserRole.ADMIN)

    too_short = client.get(
        f"{API}/admin/analytics", params={"days": 2}, headers=auth(admin)
    )
    too_long = client.get(
        f"{API}/admin/analytics", params={"days": 366}, headers=auth(admin)
    )

    assert too_short.status_code == 422
    assert too_long.status_code == 422



def test_admin_can_list_active_sessions_and_revoke_a_users_sessions(
    client, auth, make_user
):
    admin = make_user(role=UserRole.ADMIN)
    target = make_user()
    target_headers = auth(target)
    before = client.get(f"{API}/auth/me", headers=target_headers)
    assert before.status_code == 200

    sessions = client.get(f"{API}/admin/sessions", headers=auth(admin))
    assert sessions.status_code == 200
    assert all("refresh_token_hash" not in row for row in sessions.json()["items"])

    revoked = client.post(
        f"{API}/admin/users/{target.id}/revoke-sessions",
        headers=auth(admin),
    )
    assert revoked.status_code == 200
    assert revoked.json()["user_id"] == target.id
    assert revoked.json()["revoked_sessions"] >= 1
    assert client.get(f"{API}/auth/me", headers=target_headers).status_code == 401


def test_admin_can_review_and_hide_a_community_without_deleting_members(
    client, auth, db, make_user
):
    from app.models.growth import EventSeries, CommunityMembership

    admin = make_user(role=UserRole.ADMIN)
    owner = make_user(role=UserRole.ORGANISER)
    member = make_user()
    community = EventSeries(
        organiser_id=owner.id,
        title="Bonny Island Community",
        description="Local events and updates",
        is_public=True,
    )
    db.add(community)
    db.flush()
    db.add(CommunityMembership(
        community_id=community.id,
        user_id=member.id,
        role="member",
        status="active",
    ))
    db.commit()

    listed = client.get(f"{API}/admin/communities", headers=auth(admin))
    assert listed.status_code == 200
    record = next(row for row in listed.json()["items"] if row["id"] == community.id)
    assert record["member_count"] == 1

    hidden = client.patch(
        f"{API}/admin/communities/{community.id}/visibility",
        json={"is_public": False},
        headers=auth(admin),
    )
    assert hidden.status_code == 200
    assert hidden.json()["is_public"] is False
    assert hidden.json()["member_count"] == 1



def test_administrator_checkin_device_controls_revoke_device_key(
    client, auth, db, make_user, make_event
):
    from app.models.growth import CheckinDevice

    admin = make_user(role=UserRole.ADMIN)
    owner = make_user(role=UserRole.ORGANISER)
    event = make_event(owner)
    device = CheckinDevice(
        event_id=event.id,
        user_id=owner.id,
        device_key_hash="a" * 64,
        label="Front gate tablet",
        is_active=True,
    )
    db.add(device)
    db.commit()
    db.refresh(device)

    listed = client.get(
        f"{API}/admin/checkin-devices",
        params={"is_active": True},
        headers=auth(admin),
    )
    assert listed.status_code == 200
    assert any(item["id"] == device.id for item in listed.json()["items"])
    assert all("device_key_hash" not in item for item in listed.json()["items"])

    revoked = client.patch(
        f"{API}/admin/checkin-devices/{device.id}",
        json={"is_active": False},
        headers=auth(admin),
    )
    assert revoked.status_code == 200
    assert revoked.json()["is_active"] is False


def test_admin_event_audit_preserves_the_actual_previous_status(
    client, auth, make_user, make_event
):
    admin = make_user(role=UserRole.ADMIN)
    event = make_event(make_user(role=UserRole.ORGANISER))

    response = client.patch(
        f"{API}/admin/events/{event.id}",
        json={"status": "suspended"},
        headers=auth(admin),
    )
    assert response.status_code == 200

    activity = client.get(
        f"{API}/admin/activity", headers=auth(admin)
    ).json()
    moderation = next(
        item for item in activity if item["action"] == "event.suspended"
    )
    assert moderation["details"]["previous_status"] == "published"
    assert moderation["details"]["new_status"] == "suspended"
