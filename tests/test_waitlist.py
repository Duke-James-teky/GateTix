"""Waitlist: joining, queue position, offers and claiming."""

import pytest

from app.models.enums import UserRole
from app.models.growth import WaitlistEntry
from app.services import waitlist_service

API = "/api/v1"


@pytest.fixture
def sold_out(db, make_user, make_event, make_tier):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)
    tier = make_tier(event, price_minor=100000, quantity=1)
    tier.sold = 1
    db.commit()

    return organiser, event, tier


def join(client, headers, event_id, tier_id, quantity=1):
    return client.post(
        f"{API}/events/{event_id}/waitlist",
        json={"tier_id": tier_id, "quantity": quantity},
        headers=headers,
    )


def test_joining_a_sold_out_tier_puts_you_first_in_line(
    client, sold_out, make_user, auth
):
    _, event, tier = sold_out

    response = join(client, auth(make_user()), event.id, tier.id)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "waiting"
    assert body["position"] == 1


def test_queues_are_first_come_first_served(client, sold_out, make_user, auth):
    _, event, tier = sold_out
    first, second = make_user(), make_user()

    assert join(client, auth(first), event.id, tier.id).json()["position"] == 1
    assert join(client, auth(second), event.id, tier.id).json()["position"] == 2


def test_duplicate_entries_are_refused(client, sold_out, make_user, auth):
    _, event, tier = sold_out
    buyer = make_user()

    assert join(client, auth(buyer), event.id, tier.id).status_code == 201
    assert join(client, auth(buyer), event.id, tier.id).status_code == 409


def test_tickets_on_sale_do_not_need_a_waitlist(
    client, db, make_event, make_tier, make_user, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)
    tier = make_tier(event, quantity=5)

    response = join(client, auth(make_user()), event.id, tier.id)

    assert response.status_code == 400


def test_leaving_the_waitlist_removes_your_place(
    client, sold_out, make_user, auth
):
    _, event, tier = sold_out
    buyer = make_user()
    entry_id = join(client, auth(buyer), event.id, tier.id).json()["id"]

    assert (
        client.delete(
            f"{API}/waitlist/{entry_id}", headers=auth(buyer)
        ).status_code
        == 204
    )
    assert client.get(f"{API}/waitlist/me", headers=auth(buyer)).json() == []

    assert join(client, auth(buyer), event.id, tier.id).status_code == 201


def test_a_released_ticket_is_offered_to_the_next_in_line(
    client, db, sold_out, make_user, auth
):
    _, event, tier = sold_out
    buyer = make_user()
    entry_id = join(client, auth(buyer), event.id, tier.id).json()["id"]

    tier.sold = 0
    db.commit()

    waitlist_service.promote_waiters(db, tier.id)

    entries = client.get(f"{API}/waitlist/me", headers=auth(buyer)).json()
    assert entries[0]["status"] == "offered"
    assert entries[0]["offered_until"] is not None

    claim = client.post(
        f"{API}/waitlist/{entry_id}/claim", headers=auth(buyer)
    )

    assert claim.status_code == 201
    assert claim.json()["status"] == "pending"

    db.expire_all()
    entry = db.get(WaitlistEntry, entry_id)
    assert entry.status == "claimed"


def test_claiming_without_an_offer_is_refused(
    client, sold_out, make_user, auth
):
    _, event, tier = sold_out
    buyer = make_user()
    entry_id = join(client, auth(buyer), event.id, tier.id).json()["id"]

    response = client.post(
        f"{API}/waitlist/{entry_id}/claim", headers=auth(buyer)
    )

    assert response.status_code == 409


def test_an_expired_offer_cannot_be_claimed(
    client, db, sold_out, make_user, auth
):
    from datetime import datetime, timedelta, timezone

    _, event, tier = sold_out
    buyer = make_user()
    entry_id = join(client, auth(buyer), event.id, tier.id).json()["id"]

    tier.sold = 0
    db.commit()
    waitlist_service.promote_waiters(db, tier.id)

    entry = db.get(WaitlistEntry, entry_id)
    entry.offered_until = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    waitlist_service.expire_offers(db)

    response = client.post(
        f"{API}/waitlist/{entry_id}/claim", headers=auth(buyer)
    )

    assert response.status_code == 409

    db.expire_all()
    assert db.get(WaitlistEntry, entry_id).status == "expired"


def test_the_organiser_sees_the_queue(client, sold_out, make_user, auth):
    organiser, event, tier = sold_out
    join(client, auth(make_user()), event.id, tier.id)
    join(client, auth(make_user()), event.id, tier.id)

    response = client.get(
        f"{API}/events/{event.id}/waitlist", headers=auth(organiser)
    )

    assert response.status_code == 200
    assert response.json()["total"] == 2


def test_another_organiser_cannot_read_the_queue(
    client, sold_out, make_user, auth
):
    _, event, _ = sold_out
    other = make_user(role=UserRole.ORGANISER)

    response = client.get(
        f"{API}/events/{event.id}/waitlist", headers=auth(other)
    )

    assert response.status_code == 403
