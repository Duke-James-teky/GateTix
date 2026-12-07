
from datetime import datetime, timedelta, timezone

import pytest

from app.models.enums import EventStatus, UserRole

API = "/api/v1"


def reserve(client, headers, tier_id, quantity=1):
    return client.post(
        f"{API}/orders",
        json={"tier_id": tier_id, "quantity": quantity},
        headers=headers,
    )


@pytest.fixture
def organiser(make_user):
    return make_user(UserRole.ORGANISER)


def test_reserve_holds_the_tickets_for_ten_minutes(
    client, db, auth, make_user, make_event, make_tier, organiser
):
    tier = make_tier(make_event(organiser))
    buyer = make_user()
    before = datetime.now(timezone.utc)

    response = reserve(client, auth(buyer), tier.id, quantity=2)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["quantity"] == 2
    assert body["total_minor"] == 2 * tier.price_minor
    held_for = datetime.fromisoformat(body["expires_at"]) - before
    assert timedelta(minutes=9) < held_for < timedelta(minutes=11)
    db.refresh(tier)
    assert (tier.sold, tier.reserved) == (0, 2)


def test_reserve_rejects_more_than_the_max_per_order(
    client, auth, make_user, make_event, make_tier, organiser
):
    tier = make_tier(make_event(organiser), max_per_order=4)

    response = reserve(client, auth(make_user()), tier.id, quantity=5)

    assert response.status_code == 400
    assert "at most 4 tickets" in response.json()["detail"]


@pytest.mark.parametrize("window", ["not_started", "ended"])
def test_reserve_rejects_outside_the_sales_window(
    client, auth, make_user, make_event, make_tier, organiser, window
):
    now = datetime.now(timezone.utc)
    if window == "not_started":
        dates = dict(sales_start=now + timedelta(days=1), sales_end=now + timedelta(days=5))
    else:
        dates = dict(sales_start=now - timedelta(days=5), sales_end=now - timedelta(days=1))
    tier = make_tier(make_event(organiser), **dates)

    response = reserve(client, auth(make_user()), tier.id)

    assert response.status_code == 400


def test_reserve_rejects_an_event_that_has_already_started(
    client, auth, make_user, make_event, make_tier, organiser
):
    event = make_event(organiser, starts_in=timedelta(hours=-1))
    tier = make_tier(event)

    response = reserve(client, auth(make_user()), tier.id)

    assert response.status_code == 400
    assert response.json()["detail"] == "This event has already started"


def test_reserve_refuses_events_that_are_not_published(
    client, auth, make_user, make_event, make_tier, organiser
):
    tier = make_tier(make_event(organiser, status=EventStatus.DRAFT))

    response = reserve(client, auth(make_user()), tier.id)

    assert response.status_code == 404


def test_draft_event_reservation_does_not_trigger_expiry_cleanup(
    client, auth, make_user, make_event, make_tier, organiser, monkeypatch
):
    event = make_event(organiser, status=EventStatus.DRAFT)
    tier = make_tier(event)
    cleanup_calls = []
    monkeypatch.setattr(
        "app.services.reservation_service.release_expired_reservations",
        lambda db, event_id: cleanup_calls.append(event_id),
    )

    response = reserve(client, auth(make_user()), tier.id)

    assert response.status_code == 404
    assert cleanup_calls == []


def test_an_attendee_can_hold_only_one_pending_reservation_per_event(
    client, auth, make_user, make_event, make_tier, organiser
):
    event = make_event(organiser)
    regular = make_tier(event, name="Regular")
    vip = make_tier(event, name="VIP")
    buyer = make_user()

    assert reserve(client, auth(buyer), regular.id).status_code == 201
    second = reserve(client, auth(buyer), vip.id)

    assert second.status_code == 409
    assert "pending reservation" in second.json()["detail"]


def test_reserve_cannot_exceed_what_is_left(
    client, auth, make_user, make_event, make_tier, organiser
):
    tier = make_tier(make_event(organiser), quantity=3, max_per_order=3)
    first, second, third = make_user(), make_user(), make_user()

    assert reserve(client, auth(first), tier.id, quantity=2).status_code == 201

    too_many = reserve(client, auth(second), tier.id, quantity=2)
    assert too_many.status_code == 409
    assert too_many.json()["detail"] == "Only 1 ticket left"

    assert reserve(client, auth(second), tier.id, quantity=1).status_code == 201

    sold_out = reserve(client, auth(third), tier.id, quantity=1)
    assert sold_out.status_code == 409
    assert sold_out.json()["detail"] == "Sold out"


def test_free_tier_orders_are_paid_immediately_with_their_tickets(
    client, db, auth, make_user, make_event, make_tier, organiser
):
    tier = make_tier(make_event(organiser), price_minor=0)

    response = reserve(client, auth(make_user()), tier.id, quantity=2)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "paid"
    assert body["total_minor"] == 0
    assert len(body["tickets"]) == 2
    assert len({ticket["code"] for ticket in body["tickets"]}) == 2
    db.refresh(tier)
    assert (tier.sold, tier.reserved) == (2, 0)


def test_only_attendees_and_organisers_can_reserve(
    client, auth, make_user, make_event, make_tier, organiser
):
    tier = make_tier(make_event(organiser))
    admin = make_user(UserRole.ADMIN)

    assert reserve(client, auth(admin), tier.id).status_code == 403
    assert reserve(client, {}, tier.id).status_code == 401


def test_custom_registration_answers_are_saved_for_each_free_ticket(
    client, db, auth, make_user, make_event, make_tier, organiser
):
    buyer = make_user()
    event = make_event(organiser)
    event.registration_fields = [
        {
            "id": "dietary_needs",
            "label": "Dietary requirements",
            "type": "dropdown",
            "required": True,
            "options": ["None", "Vegetarian", "Vegan"],
        },
        {
            "id": "emergency_phone",
            "label": "Emergency contact phone",
            "type": "phone",
            "required": False,
            "options": [],
        },
    ]
    db.commit()
    tier = make_tier(event, price_minor=0, quantity=5)

    response = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={
            "tier_id": tier.id,
            "quantity": 2,
            "registration_answers": [
                {"dietary_needs": "Vegetarian", "emergency_phone": "+2348012345678"},
                {"dietary_needs": "Vegan"},
            ],
        },
    )
    assert response.status_code == 201
    order_id = response.json()["id"]

    event_orders = client.get(
        f"{API}/events/{event.id}/orders",
        headers=auth(organiser),
    )
    assert event_orders.status_code == 200
    saved = next(item for item in event_orders.json()["items"] if item["id"] == order_id)
    assert saved["registration_answers"] == [
        {"dietary_needs": "Vegetarian", "emergency_phone": "+2348012345678"},
        {"dietary_needs": "Vegan"},
    ]


def test_custom_registration_rejects_missing_required_field_and_invalid_choice(
    client, db, auth, make_user, make_event, make_tier, organiser
):
    buyer = make_user()
    event = make_event(organiser)
    event.registration_fields = [
        {
            "id": "organisation",
            "label": "Organisation",
            "type": "short_text",
            "required": True,
            "options": [],
        },
        {
            "id": "attendance_type",
            "label": "Attendance type",
            "type": "dropdown",
            "required": True,
            "options": ["In person", "Virtual"],
        },
    ]
    db.commit()
    tier = make_tier(event, quantity=5)

    missing = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={
            "tier_id": tier.id,
            "quantity": 1,
            "registration_answers": [{"attendance_type": "In person"}],
        },
    )
    assert missing.status_code == 400

    invalid_choice = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={
            "tier_id": tier.id,
            "quantity": 1,
            "registration_answers": [
                {"organisation": "Example Ltd", "attendance_type": "VIP"},
            ],
        },
    )
    assert invalid_choice.status_code == 400


def test_custom_registration_requires_one_response_per_ticket(
    client, db, auth, make_user, make_event, make_tier, organiser
):
    buyer = make_user()
    event = make_event(organiser)
    event.registration_fields = [
        {
            "id": "full_name",
            "label": "Full name",
            "type": "short_text",
            "required": True,
            "options": [],
        }
    ]
    db.commit()
    tier = make_tier(event, quantity=5)

    response = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={
            "tier_id": tier.id,
            "quantity": 2,
            "registration_answers": [{"full_name": "First ticket"}],
        },
    )
    assert response.status_code == 400



def test_organiser_can_send_an_event_announcement_to_confirmed_registrants(
    client, db, auth, make_user, make_event, make_tier, organiser
):
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event, price_minor=0, quantity=5)

    order = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 2},
        headers=auth(buyer),
    )
    assert order.status_code == 201

    sent = client.post(
        f"{API}/events/{event.id}/announcements",
        json={
            "title": "Venue update",
            "body": "Please use the east entrance for registration.",
        },
        headers=auth(organiser),
    )
    assert sent.status_code == 201
    assert sent.json()["recipient_count"] == 1

    history = client.get(
        f"{API}/events/{event.id}/announcements",
        headers=auth(organiser),
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["title"] == "Venue update"

    buyer_notifications = client.get(
        f"{API}/notifications",
        headers=auth(buyer),
    )
    assert buyer_notifications.status_code == 200
    assert any(
        item["notification_type"] == "event.announcement"
        for item in buyer_notifications.json()["items"]
    )


def test_other_organiser_cannot_announce_to_an_event(
    client, auth, make_user, make_event, organiser
):
    other_organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.post(
        f"{API}/events/{event.id}/announcements",
        json={"title": "Not allowed", "body": "This is not my event."},
        headers=auth(other_organiser),
    )

    assert response.status_code == 403
