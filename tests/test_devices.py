"""Check-in devices, offline scan sync, conflicts and revocation."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import get_settings
from app.models.enums import EventStatus, OrderStatus, TicketStatus, UserRole
from app.models.growth import EventTeamMember, OfflineScan
from app.models.payments import RefundRequest
from app.models.order import Order
from app.models.ticket import Ticket
from app.utils.ticket_codes import generate_ticket_code

API = "/api/v1"


def make_paid_order(db, event, tier, attendee, quantity=1):
    order = Order(
        attendee_id=attendee.id,
        tier_id=tier.id,
        event_id=event.id,
        quantity=quantity,
        total_minor=tier.price_minor * quantity,
        buyer_total_minor=tier.price_minor * quantity,
        currency=event.currency,
        status=OrderStatus.PAID,
    )
    db.add(order)
    db.flush()

    tickets = [
        Ticket(order_id=order.id, code=generate_ticket_code())
        for _ in range(quantity)
    ]
    db.add_all(tickets)
    tier.sold += quantity
    db.commit()

    return order, tickets


@pytest.fixture
def gate(db, make_user, make_event, make_tier):
    organiser = make_user(UserRole.ORGANISER)
    now = datetime.now(timezone.utc)
    event = make_event(
        organiser,
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=2),
    )
    tier = make_tier(event)

    return organiser, event, tier


def register(client, headers, event_id, label="Gate 1"):
    return client.post(
        f"{API}/events/{event_id}/check-in/devices",
        json={"label": label},
        headers=headers,
    )


def scan(client, headers, event_id, device_key, scans):
    return client.post(
        f"{API}/events/{event_id}/check-in/sync",
        json={"device_key": device_key, "scans": scans},
        headers=headers,
    )


def item(scan_id, code):
    return {
        "client_scan_id": scan_id,
        "code": code,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
    }


def test_a_device_is_registered_with_a_one_time_key(
    client, auth, gate
):
    organiser, event, _ = gate

    response = register(client, auth(organiser), event.id)

    assert response.status_code == 201
    body = response.json()
    assert body["device_key"].startswith("gtx_dev_")
    assert body["is_active"] is True
    assert body["event_id"] == event.id


def test_only_event_managers_can_register_devices(
    client, auth, make_user, gate
):
    _, event, _ = gate

    assert register(client, auth(make_user()), event.id).status_code == 403
    assert register(client, {}, event.id).status_code == 401


def test_offline_scans_are_applied_exactly_once(
    client, db, auth, make_user, gate
):
    organiser, event, tier = gate
    _, tickets = make_paid_order(db, event, tier, make_user())
    device = register(client, auth(organiser), event.id).json()

    first = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-0001", tickets[0].code)],
    )

    assert first.status_code == 200
    assert first.json()["accepted"] == 1

    repeated = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-0001", tickets[0].code)],
    )

    assert repeated.json()["already_synced"] == 1

    db.expire_all()
    assert db.get(Ticket, tickets[0].id).status == TicketStatus.USED


@pytest.mark.parametrize("event_status", [EventStatus.SUSPENDED, EventStatus.CANCELLED])
def test_offline_sync_is_blocked_for_suspended_or_cancelled_events(
    client, db, auth, make_user, gate, event_status
):
    organiser, event, tier = gate
    _, tickets = make_paid_order(db, event, tier, make_user())
    device = register(client, auth(organiser), event.id).json()
    event.status = event_status
    db.commit()

    response = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-blocked", tickets[0].code)],
    )

    assert response.status_code == 409
    db.refresh(tickets[0])
    assert tickets[0].status == TicketStatus.VALID


def test_offline_sync_rejects_scans_outside_the_event_checkin_window(
    client, db, auth, make_user, gate
):
    organiser, event, tier = gate
    _, tickets = make_paid_order(db, event, tier, make_user())
    device = register(client, auth(organiser), event.id).json()
    old_scan = {
        "client_scan_id": "scan-too-old",
        "code": tickets[0].code,
        "scanned_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
    }

    response = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [old_scan],
    )

    assert response.status_code == 200
    assert response.json()["invalid"] == 1
    db.refresh(tickets[0])
    assert tickets[0].status == TicketStatus.VALID


def test_offline_sync_rejects_oversized_batches_instead_of_truncating(
    client, db, auth, make_user, gate, monkeypatch
):
    organiser, event, tier = gate
    _, tickets = make_paid_order(db, event, tier, make_user(), quantity=2)
    device = register(client, auth(organiser), event.id).json()
    monkeypatch.setattr(get_settings(), "offline_scan_batch_limit", 1)

    response = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-limit-1", tickets[0].code), item("scan-limit-2", tickets[1].code)],
    )

    assert response.status_code == 400
    db.refresh(tickets[0])
    db.refresh(tickets[1])
    assert tickets[0].status == TicketStatus.VALID
    assert tickets[1].status == TicketStatus.VALID
    assert db.query(OfflineScan).count() == 0


def test_offline_sync_blocks_tickets_with_an_open_refund(
    client, db, auth, make_user, gate
):
    organiser, event, tier = gate
    buyer = make_user()
    order, tickets = make_paid_order(db, event, tier, buyer)
    db.add(
        RefundRequest(
            order_id=order.id,
            requested_by=buyer.id,
            reason="Refund awaiting provider confirmation",
            status="processing",
            amount_minor=order.buyer_total_minor,
            currency=order.currency,
        )
    )
    db.commit()
    device = register(client, auth(organiser), event.id).json()

    response = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-open-refund", tickets[0].code)],
    )

    assert response.status_code == 200
    assert response.json()["conflict"] == 1
    db.refresh(tickets[0])
    assert tickets[0].status == TicketStatus.VALID


def test_a_ticket_checked_in_elsewhere_becomes_a_conflict(
    client, db, auth, make_user, gate
):
    organiser, event, tier = gate
    _, tickets = make_paid_order(db, event, tier, make_user())
    device = register(client, auth(organiser), event.id).json()

    assert (
        scan(
            client,
            auth(organiser),
            event.id,
            device["device_key"],
            [item("scan-0001", tickets[0].code)],
        ).json()["accepted"]
        == 1
    )

    conflict = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [
            item("scan-0002", tickets[0].code),
            item("scan-0003", "z" * 22),
        ],
    ).json()

    assert conflict["conflict"] == 1
    assert conflict["invalid"] == 1

    db.expire_all()
    ticket = db.get(Ticket, tickets[0].id)
    assert ticket.status == TicketStatus.USED


def test_a_revoked_device_is_refused(client, db, auth, gate):
    organiser, event, _ = gate
    device = register(client, auth(organiser), event.id).json()

    assert (
        client.delete(
            f"{API}/events/{event.id}/check-in/devices/{device['id']}",
            headers=auth(organiser),
        ).status_code
        == 204
    )

    response = scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-0001", "z" * 22)],
    )

    assert response.status_code == 401


def test_a_device_key_cannot_be_used_by_another_user(
    client, db, auth, make_user, gate
):
    organiser, event, _ = gate
    device = register(client, auth(organiser), event.id).json()

    staff = make_user()
    db.add(
        EventTeamMember(
            event_id=event.id,
            user_id=staff.id,
            role="checkin",
            status="accepted",
            invited_by=organiser.id,
            accepted_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    response = scan(
        client, auth(staff), event.id, device["device_key"], [item("scan-0001", "z" * 22)]
    )

    assert response.status_code == 403


def test_uploaded_scans_are_listed_for_the_event(
    client, db, auth, make_user, gate
):
    organiser, event, tier = gate
    _, tickets = make_paid_order(db, event, tier, make_user())
    device = register(client, auth(organiser), event.id).json()
    scan(
        client,
        auth(organiser),
        event.id,
        device["device_key"],
        [item("scan-0001", tickets[0].code)],
    )

    response = client.get(
        f"{API}/events/{event.id}/check-in/scans", headers=auth(organiser)
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert db.query(OfflineScan).count() == 1


def test_unknown_device_keys_are_refused(client, auth, gate):
    organiser, event, _ = gate

    response = scan(
        client, auth(organiser), event.id, "gtx_dev_" + "x" * 40, [item("scan-0001", "z" * 22)]
    )

    assert response.status_code == 401
