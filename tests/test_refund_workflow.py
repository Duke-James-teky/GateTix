"""Refund eligibility, administrator review and provider refunds."""

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.models.enums import OrderStatus, TicketStatus, UserRole
from app.models.order import Order
from app.models.payments import RefundRequest
from app.models.ticket import Ticket

API = "/api/v1"


def charge_data(reference, amount_minor, currency="NGN", status="success"):
    return {
        "id": 9100,
        "reference": reference,
        "status": status,
        "amount": amount_minor,
        "currency": currency,
    }


def reserve(client, headers, tier_id, quantity=1):
    return client.post(
        f"{API}/orders",
        json={"tier_id": tier_id, "quantity": quantity},
        headers=headers,
    )


def pay_simulated(client, headers, order_id):
    response = client.post(f"{API}/orders/{order_id}/pay", headers=headers)
    assert response.status_code == 200

    return response


def pay_with_paystack(client, headers, order_id, fake_paystack):
    init = client.post(
        f"{API}/orders/{order_id}/payment", headers=headers
    ).json()
    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"]
    )
    verified = client.post(
        f"{API}/orders/{order_id}/verify-payment",
        json={"reference": init["reference"]},
        headers=headers,
    )
    assert verified.status_code == 200

    return init


@pytest.fixture
def sale(db, make_user, make_event, make_tier):
    organiser = make_user(role=UserRole.ORGANISER)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event, price_minor=100000, quantity=5)

    return organiser, buyer, event, tier


def test_a_provider_refund_is_sent_to_paystack_and_recorded(
    client,
    db,
    sale,
    auth,
    paystack_mode,
    fake_paystack,
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 2).json()["id"]
    pay_with_paystack(client, auth(buyer), order_id, fake_paystack)

    response = client.post(
        f"{API}/orders/{order_id}/refund", headers=auth(buyer)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "refunded"

    assert fake_paystack["refund"][0]["currency"] == "NGN"
    assert fake_paystack["refund"][0]["amount_minor"] == 200000

    db.expire_all()
    refund = db.query(RefundRequest).filter_by(order_id=order_id).one()
    assert refund.status == "successful"
    assert refund.provider_status == "processed"
    assert refund.provider_reference is not None

    tickets = db.query(Ticket).filter_by(order_id=order_id).all()
    assert {ticket.status for ticket in tickets} == {TicketStatus.REFUNDED}


def test_a_failed_provider_refund_never_marks_the_order_refunded(
    client, db, sale, auth, paystack_mode, fake_paystack, monkeypatch
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    pay_with_paystack(client, auth(buyer), order_id, fake_paystack)

    monkeypatch.setattr(
        "app.services.paystack_service.refund_transaction",
        lambda *args, **kwargs: {"id": "rf-failed", "status": "failed"},
    )

    response = client.post(
        f"{API}/orders/{order_id}/refund", headers=auth(buyer)
    )

    assert response.status_code in (409, 502)

    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.PAID
    refund = db.query(RefundRequest).filter_by(order_id=order_id).one()
    assert refund.status != "successful"


def test_a_refund_request_is_reviewed_by_an_administrator(
    client, db, sale, auth, make_user
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 2).json()["id"]
    pay_simulated(client, auth(buyer), order_id)

    created = client.post(
        f"{API}/refunds",
        json={"order_id": order_id, "reason": "I cannot attend any more"},
        headers=auth(buyer),
    )

    assert created.status_code == 201
    refund_id = created.json()["id"]
    assert created.json()["status"] == "pending"

    refused = client.patch(
        f"{API}/refunds/{refund_id}",
        json={"status": "approved"},
        headers=auth(buyer),
    )
    assert refused.status_code == 403

    admin = make_user(role=UserRole.ADMIN)
    approved = client.patch(
        f"{API}/refunds/{refund_id}",
        json={"status": "approved"},
        headers=auth(admin),
    )

    assert approved.status_code == 200
    assert approved.json()["status"] == "successful"

    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.REFUNDED


def test_a_rejected_request_leaves_the_order_paid(
    client, db, sale, auth, make_user
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    pay_simulated(client, auth(buyer), order_id)

    refund_id = client.post(
        f"{API}/refunds",
        json={"order_id": order_id, "reason": "Changed my mind"},
        headers=auth(buyer),
    ).json()["id"]

    admin = make_user(role=UserRole.ADMIN)
    rejected = client.patch(
        f"{API}/refunds/{refund_id}",
        json={"status": "rejected"},
        headers=auth(admin),
    )

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.PAID


def test_a_second_open_request_for_the_same_order_is_refused(
    client, sale, auth
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    pay_simulated(client, auth(buyer), order_id)

    payload = {"order_id": order_id, "reason": "Please refund this order"}

    assert client.post(f"{API}/refunds", json=payload, headers=auth(buyer)).status_code == 201
    assert client.post(f"{API}/refunds", json=payload, headers=auth(buyer)).status_code == 409


def test_used_tickets_cannot_be_refunded(client, db, sale, auth):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    pay_simulated(client, auth(buyer), order_id)

    ticket = db.query(Ticket).filter_by(order_id=order_id).one()
    ticket.status = TicketStatus.USED
    ticket.checked_in_at = datetime.now(timezone.utc)
    db.commit()

    response = client.post(
        f"{API}/orders/{order_id}/refund", headers=auth(buyer)
    )

    assert response.status_code == 409
    assert "used" in response.json()["detail"].lower()


def test_unpaid_orders_cannot_be_refunded(client, db, sale, auth):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]

    response = client.post(
        f"{API}/orders/{order_id}/refund", headers=auth(buyer)
    )

    assert response.status_code == 409


def _refund_webhook(client, reference, refund_id, status):
    body = json.dumps(
        {
            "event": "refund.processed" if status == "processed" else "refund.failed",
            "data": {
                "id": refund_id,
                "transaction_reference": reference,
                "status": status,
            },
        }
    ).encode()
    signature = hmac.new(b"whsec_unit", body, hashlib.sha512).hexdigest()
    return client.post(
        f"{API}/payments/webhook/paystack",
        content=body,
        headers={
            "content-type": "application/json",
            "x-paystack-signature": signature,
        },
    )


def test_processing_provider_refund_keeps_ticket_and_inventory_until_success(
    client, db, sale, auth, paystack_mode, fake_paystack, monkeypatch
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    init = pay_with_paystack(client, auth(buyer), order_id, fake_paystack)
    monkeypatch.setattr(
        "app.services.paystack_service.refund_transaction",
        lambda *args, **kwargs: {"id": "rf-processing", "status": "processing"},
    )

    response = client.post(
        f"{API}/orders/{order_id}/refund", headers=auth(buyer)
    )

    assert response.status_code == 200
    assert response.json()["status"] == "paid"
    db.expire_all()
    order = db.get(Order, order_id)
    refund_row = db.query(RefundRequest).filter_by(order_id=order_id).one()
    ticket = db.query(Ticket).filter_by(order_id=order_id).one()
    db.refresh(tier)
    assert order.status == OrderStatus.PAID
    assert refund_row.status == "processing"
    assert ticket.status == TicketStatus.VALID
    assert tier.sold == 1

    completed = _refund_webhook(
        client, init["reference"], "rf-processing", "processed"
    )
    assert completed.status_code == 200
    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.REFUNDED
    assert db.query(Ticket).filter_by(order_id=order_id).one().status == TicketStatus.REFUNDED
    db.refresh(tier)
    assert tier.sold == 0


def test_failed_webhook_after_processing_preserves_paid_order_and_ticket(
    client, db, sale, auth, paystack_mode, fake_paystack, monkeypatch
):
    _, buyer, _, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    init = pay_with_paystack(client, auth(buyer), order_id, fake_paystack)
    monkeypatch.setattr(
        "app.services.paystack_service.refund_transaction",
        lambda *args, **kwargs: {"id": "rf-later-failed", "status": "processing"},
    )

    response = client.post(
        f"{API}/orders/{order_id}/refund", headers=auth(buyer)
    )
    assert response.status_code == 200

    failed = _refund_webhook(
        client, init["reference"], "rf-later-failed", "failed"
    )
    assert failed.status_code == 200

    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.PAID
    assert db.query(Ticket).filter_by(order_id=order_id).one().status == TicketStatus.VALID
    refund_row = db.query(RefundRequest).filter_by(order_id=order_id).one()
    assert refund_row.status == "failed"
    db.refresh(tier)
    assert tier.sold == 1


def test_open_refund_blocks_checkin_until_provider_confirmation(
    client, db, sale, auth, make_user
):
    organiser, buyer, event, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    pay_simulated(client, auth(buyer), order_id)
    requested = client.post(
        f"{API}/refunds",
        json={"order_id": order_id, "reason": "I can no longer attend"},
        headers=auth(buyer),
    )
    assert requested.status_code == 201

    # Simulate the event date arriving while the refund is still awaiting review.
    now = datetime.now(timezone.utc)
    event.starts_at = now - timedelta(hours=1)
    event.ends_at = now + timedelta(hours=2)
    db.commit()
    ticket = db.query(Ticket).filter_by(order_id=order_id).one()

    response = client.post(
        f"{API}/events/{event.id}/check-in",
        json={"code": ticket.code},
        headers=auth(organiser),
    )

    assert response.status_code == 409
    assert "refund in progress" in response.json()["detail"].lower()
    db.refresh(ticket)
    assert ticket.status == TicketStatus.VALID


def test_event_cancellation_waits_for_a_processing_provider_refund(
    client, db, sale, auth, paystack_mode, fake_paystack, monkeypatch
):
    organiser, buyer, event, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    init = pay_with_paystack(client, auth(buyer), order_id, fake_paystack)
    monkeypatch.setattr(
        "app.services.paystack_service.refund_transaction",
        lambda *args, **kwargs: {"id": "rf-event-processing", "status": "processing"},
    )

    cancelled = client.post(
        f"{API}/events/{event.id}/cancel", headers=auth(organiser)
    )

    assert cancelled.status_code == 200
    db.expire_all()
    order = db.get(Order, order_id)
    refund_row = db.query(RefundRequest).filter_by(order_id=order_id).one()
    ticket = db.query(Ticket).filter_by(order_id=order_id).one()
    db.refresh(tier)
    assert order.status == OrderStatus.PAID
    assert refund_row.status == "processing"
    assert ticket.status == TicketStatus.VALID
    assert tier.sold == 1

    completed = _refund_webhook(
        client, init["reference"], "rf-event-processing", "processed"
    )
    assert completed.status_code == 200
    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.REFUNDED
    assert db.query(Ticket).filter_by(order_id=order_id).one().status == TicketStatus.REFUNDED
    db.refresh(tier)
    assert tier.sold == 0


def test_failed_provider_refund_during_event_cancellation_does_not_fake_a_refund(
    client, db, sale, auth, paystack_mode, fake_paystack, monkeypatch
):
    organiser, buyer, event, tier = sale
    order_id = reserve(client, auth(buyer), tier.id, 1).json()["id"]
    pay_with_paystack(client, auth(buyer), order_id, fake_paystack)
    monkeypatch.setattr(
        "app.services.paystack_service.refund_transaction",
        lambda *args, **kwargs: {"id": "rf-event-failed", "status": "failed"},
    )

    cancelled = client.post(
        f"{API}/events/{event.id}/cancel", headers=auth(organiser)
    )

    assert cancelled.status_code == 200
    db.expire_all()
    assert db.get(Order, order_id).status == OrderStatus.PAID
    assert db.query(Ticket).filter_by(order_id=order_id).one().status == TicketStatus.VALID
    refund_row = db.query(RefundRequest).filter_by(order_id=order_id).one()
    assert refund_row.status == "failed"
    assert refund_row.provider_status == "failed"
    db.refresh(tier)
    assert tier.sold == 1
