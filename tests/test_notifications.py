"""In-app notifications and the email outbox."""

API = "/api/v1"


def buy_and_pay(client, headers, tier_id, quantity=1):
    order = client.post(
        f"{API}/orders",
        json={"tier_id": tier_id, "quantity": quantity},
        headers=headers,
    ).json()
    paid = client.post(f"{API}/orders/{order['id']}/pay", headers=headers)
    assert paid.status_code == 200

    return order


def test_a_confirmed_payment_notifies_the_buyer(
    client, make_user, make_event, make_tier, auth
):
    from app.models.enums import UserRole

    organiser = make_user(role=UserRole.ORGANISER)
    tier = make_tier(make_event(organiser), price_minor=100000, quantity=5)
    buyer = make_user()

    buy_and_pay(client, auth(buyer), tier.id, 2)

    body = client.get(f"{API}/notifications", headers=auth(buyer)).json()

    assert body["total"] == 1
    assert body["items"][0]["notification_type"] == "payment.confirmed"
    assert body["items"][0]["read_at"] is None

    count = client.get(
        f"{API}/notifications/unread-count", headers=auth(buyer)
    ).json()
    assert count["unread"] == 1


def test_free_registration_issues_passes_and_sends_confirmation(
    client, make_user, make_event, make_tier, auth, sent_emails
):
    from app.models.enums import OrderStatus, UserRole

    organiser = make_user(role=UserRole.ORGANISER)
    tier = make_tier(make_event(organiser), price_minor=0, quantity=5)
    attendee = make_user()

    response = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 2},
        headers=auth(attendee),
    )

    assert response.status_code == 201
    order = response.json()
    assert order["status"] == OrderStatus.PAID.value
    assert order["total_minor"] == 0
    assert len(order["tickets"]) == 2
    codes = [ticket["code"] for ticket in order["tickets"]]
    assert len(set(codes)) == 2

    inbox = client.get(f"{API}/notifications", headers=auth(attendee)).json()
    assert inbox["total"] == 1
    assert inbox["items"][0]["notification_type"] == "registration.confirmed"

    confirmation = next(
        email for email in sent_emails
        if email["recipient"] == attendee.email
        and "registration" in email["subject"].lower()
    )
    assert all(code in confirmation["body"] for code in codes)
    assert "/my-tickets" in confirmation["body"]


def test_the_payment_email_goes_through_the_outbox(
    client, make_user, make_event, make_tier, auth, sent_emails
):
    from app.models.enums import UserRole

    organiser = make_user(role=UserRole.ORGANISER)
    tier = make_tier(make_event(organiser), quantity=5)
    buyer = make_user()

    buy_and_pay(client, auth(buyer), tier.id)

    assert any(email["recipient"] == buyer.email for email in sent_emails)


def test_marking_one_notification_read(
    client, db, make_user, make_event, make_tier, auth
):
    from app.models.enums import UserRole
    from app.services import notification_service

    organiser = make_user(role=UserRole.ORGANISER)
    tier = make_tier(make_event(organiser), quantity=5)
    buyer = make_user()
    buy_and_pay(client, auth(buyer), tier.id)

    notification_service.notify(
        db,
        user_id=buyer.id,
        notification_type="test.second",
        title="Second",
        body="A second notification",
    )
    db.commit()

    items = client.get(f"{API}/notifications", headers=auth(buyer)).json()["items"]
    assert len(items) == 2

    marked = client.patch(
        f"{API}/notifications/{items[0]['id']}/read", headers=auth(buyer)
    )
    assert marked.status_code == 200
    assert marked.json()["read_at"] is not None

    assert (
        client.get(
            f"{API}/notifications/unread-count", headers=auth(buyer)
        ).json()["unread"]
        == 1
    )


def test_marking_everything_read(
    client, db, make_user, make_event, make_tier, auth
):
    from app.models.enums import UserRole
    from app.services import notification_service

    organiser = make_user(role=UserRole.ORGANISER)
    tier = make_tier(make_event(organiser), quantity=5)
    buyer = make_user()
    buy_and_pay(client, auth(buyer), tier.id)
    notification_service.notify(
        db,
        user_id=buyer.id,
        notification_type="test.second",
        title="Second",
        body="A second notification",
    )
    db.commit()

    response = client.post(f"{API}/notifications/read-all", headers=auth(buyer))

    assert response.status_code == 200
    assert response.json()["marked_read"] == 2
    assert (
        client.get(
            f"{API}/notifications/unread-count", headers=auth(buyer)
        ).json()["unread"]
        == 0
    )


def test_notifications_are_private(
    client, make_user, make_event, make_tier, auth
):
    from app.models.enums import UserRole

    organiser = make_user(role=UserRole.ORGANISER)
    tier = make_tier(make_event(organiser), quantity=5)
    buyer = make_user()
    buy_and_pay(client, auth(buyer), tier.id)

    notification_id = client.get(
        f"{API}/notifications", headers=auth(buyer)
    ).json()["items"][0]["id"]

    other = make_user()

    assert (
        client.patch(
            f"{API}/notifications/{notification_id}/read", headers=auth(other)
        ).status_code
        == 404
    )
    assert client.get(f"{API}/notifications", headers=auth(other)).json()["total"] == 0
    assert client.get(f"{API}/notifications").status_code == 401
