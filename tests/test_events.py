
from datetime import datetime, timedelta, timezone

from app.models.enums import EventStatus, OrderStatus, UserRole
from app.models.order import Order

API = "/api/v1"


def event_payload(**overrides):
    now = datetime.now(timezone.utc)
    payload = {
        "title": "Test Event",
        "description": "A test event",
        "venue": "Bonny Civic Centre",
        "city": "Bonny",
        "category": "Technology",
        "starts_at": (now + timedelta(days=30)).isoformat(),
        "ends_at": (now + timedelta(days=30, hours=3)).isoformat(),
    }
    payload.update(overrides)
    return payload


def iso(delta):
    return (datetime.now(timezone.utc) + delta).isoformat()


def test_organiser_can_create_a_draft_event(client, auth, make_user):
    organiser = make_user(UserRole.ORGANISER)

    response = client.post(
        f"{API}/events",
        json=event_payload(),
        headers=auth(organiser),
    )

    assert response.status_code == 201
    assert response.json()["title"] == "Test Event"
    assert response.json()["status"] == "draft"


def test_attendee_cannot_create_an_event(client, auth, make_user):
    attendee = make_user()

    response = client.post(
        f"{API}/events",
        json=event_payload(),
        headers=auth(attendee),
    )

    assert response.status_code == 403


def test_visitor_cannot_create_an_event(client):
    response = client.post(
        f"{API}/events",
        json=event_payload(),
    )

    assert response.status_code == 401


def test_event_end_must_be_after_start(client, auth, make_user):
    organiser = make_user(UserRole.ORGANISER)
    now = datetime.now(timezone.utc)

    response = client.post(
        f"{API}/events",
        json=event_payload(
            starts_at=now.isoformat(),
            ends_at=(now - timedelta(hours=1)).isoformat(),
        ),
        headers=auth(organiser),
    )

    assert response.status_code == 422


def test_only_event_owner_can_edit(client, auth, make_user, make_event):
    organiser = make_user(UserRole.ORGANISER)
    another_organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.patch(
        f"{API}/events/{event.id}",
        json={"title": "Changed title"},
        headers=auth(another_organiser),
    )

    assert response.status_code == 403


def test_organiser_can_update_event_fields(client, auth, make_user, make_event):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.patch(
        f"{API}/events/{event.id}",
        json={"title": "Updated Event"},
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Updated Event"


def test_event_update_rejects_end_before_start(
    client, auth, make_user, make_event
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.patch(
        f"{API}/events/{event.id}",
        json={
            "starts_at": iso(timedelta(days=10)),
            "ends_at": iso(timedelta(days=5)),
        },
        headers=auth(organiser),
    )

    assert response.status_code == 422


def test_empty_event_update_is_rejected(client, auth, make_user, make_event):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.patch(
        f"{API}/events/{event.id}",
        json={},
        headers=auth(organiser),
    )

    assert response.status_code == 400


def test_event_cannot_be_published_without_a_ticket_tier(
    client, auth, make_user, make_event
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser, status=EventStatus.DRAFT)

    response = client.post(
        f"{API}/events/{event.id}/publish",
        headers=auth(organiser),
    )

    assert response.status_code == 400


def test_organiser_can_publish_event_with_a_tier(
    client, auth, make_user, make_event, make_tier
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser, status=EventStatus.DRAFT)
    make_tier(event)

    response = client.post(
        f"{API}/events/{event.id}/publish",
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "published"


def test_published_event_cannot_be_published_again(
    client, auth, make_user, make_event, make_tier
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)
    make_tier(event)

    response = client.post(
        f"{API}/events/{event.id}/publish",
        headers=auth(organiser),
    )

    assert response.status_code == 409


def test_draft_events_are_not_publicly_visible_without_side_effects(
    client, make_user, make_event, monkeypatch
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser, status=EventStatus.DRAFT)
    cleanup_calls = []
    monkeypatch.setattr(
        "app.services.event_service.release_expired_reservations",
        lambda db, event_id: cleanup_calls.append(event_id),
    )

    response = client.get(f"{API}/events/{event.id}")

    assert response.status_code == 404
    assert cleanup_calls == []


def test_public_event_page_shows_ticket_tiers(
    client, make_user, make_event, make_tier
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)
    tier = make_tier(event)

    response = client.get(f"{API}/events/{event.id}")

    assert response.status_code == 200
    assert response.json()["id"] == event.id
    assert len(response.json()["tiers"]) == 1
    assert response.json()["tiers"][0]["id"] == tier.id


def test_event_list_supports_filtering_and_pagination(
    client, db, make_user, make_event
):
    organiser = make_user(UserRole.ORGANISER)

    technology_event = make_event(organiser, title="Technology Conference")
    music_event = make_event(organiser, title="Music Festival")

    technology_event.category = "technology"
    technology_event.status = EventStatus.PUBLISHED

    music_event.category = "music"
    music_event.status = EventStatus.PUBLISHED

    db.commit()

    response = client.get(
        f"{API}/events",
        params={"category": "Music", "page": 1, "size": 1},
    )

    assert response.status_code == 200

    body = response.json()

    assert len(body["items"]) == 1
    assert body["items"][0]["category"] == "music"
    assert body["items"][0]["title"] == "Music Festival"
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["size"] == 1


def test_browsing_rejects_a_reversed_date_range(client):
    response = client.get(
        f"{API}/events",
        params={
            "starts_after": iso(timedelta(days=10)),
            "starts_before": iso(timedelta(days=5)),
        },
    )

    assert response.status_code == 400


# ---------------------------------------------------------
# EVENT CURRENCY TESTS
# ---------------------------------------------------------


def test_currency_can_change_before_ticket_activity(
    client, auth, make_user, make_event
):
    organiser = make_user(UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.patch(
        f"{API}/events/{event.id}",
        json={"currency": "USD"},
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert response.json()["currency"] == "USD"


def test_currency_cannot_change_with_a_pending_reservation(
    client, db, auth, make_user, make_event, make_tier
):
    organiser = make_user(UserRole.ORGANISER)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event)

    reservation = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 1},
        headers=auth(buyer),
    )

    assert reservation.status_code == 201
    assert reservation.json()["status"] == "pending"

    response = client.patch(
        f"{API}/events/{event.id}",
        json={"currency": "USD"},
        headers=auth(organiser),
    )

    assert response.status_code == 409
    assert "cannot be changed" in response.json()["detail"]

    db.refresh(event)
    assert event.currency == "NGN"


def test_currency_cannot_change_after_a_paid_order(
    client, auth, make_user, make_event, make_tier
):
    organiser = make_user(UserRole.ORGANISER)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event, price_minor=0)

    reservation = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 1},
        headers=auth(buyer),
    )

    assert reservation.status_code == 201
    assert reservation.json()["status"] == "paid"

    response = client.patch(
        f"{API}/events/{event.id}",
        json={"currency": "USD"},
        headers=auth(organiser),
    )

    assert response.status_code == 409
    assert "cannot be changed" in response.json()["detail"]


def test_currency_can_change_after_reservation_expires(
    client, db, auth, make_user, make_event, make_tier
):
    organiser = make_user(UserRole.ORGANISER)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event)

    reservation = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 1},
        headers=auth(buyer),
    )

    assert reservation.status_code == 201

    order = db.get(Order, reservation.json()["id"])
    assert order.status == OrderStatus.PENDING

    order.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    response = client.patch(
        f"{API}/events/{event.id}",
        json={"currency": "USD"},
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert response.json()["currency"] == "USD"

    db.refresh(order)
    assert order.status == OrderStatus.EXPIRED


def test_event_create_persists_event_type_and_registration_form(
    client, make_user, auth
):
    organiser = make_user(UserRole.ORGANISER)
    response = client.post(
        f"{API}/events",
        json=event_payload(
            short_description="A practical community workshop",
            event_type="workshops_training",
            subcategory="Digital skills",
            contact_name="Event Support",
            contact_email="support@example.com",
            contact_phone="+2348012345678",
            highlights=["Hands-on learning", "Networking"],
            instructions="Bring a valid ID.",
            registration_fields=[
                {
                    "id": "institution",
                    "label": "Institution",
                    "type": "short_text",
                    "required": True,
                    "options": [],
                }
            ],
        ),
        headers=auth(organiser),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["event_type"] == "workshops_training"
    assert body["short_description"] == "A practical community workshop"
    assert body["contact_email"] == "support@example.com"
    assert body["highlights"] == ["Hands-on learning", "Networking"]
    assert body["registration_fields"][0]["id"] == "institution"


def test_event_create_rejects_duplicate_registration_field_ids(
    client, make_user, auth
):
    organiser = make_user(UserRole.ORGANISER)
    response = client.post(
        f"{API}/events",
        json=event_payload(
            registration_fields=[
                {"id": "email_address", "label": "Email address", "type": "email", "required": True},
                {"id": "email_address", "label": "Alternate email", "type": "email", "required": False},
            ],
        ),
        headers=auth(organiser),
    )
    assert response.status_code == 422
