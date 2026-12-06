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

    for headers in (auth(attendee), auth(organiser)):
        for path in ("/admin/users", "/admin/orders", "/admin/refunds", "/admin/activity"):
            assert client.get(f"{API}{path}", headers=headers).status_code == 403

    assert client.get(f"{API}/admin/users").status_code == 401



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
