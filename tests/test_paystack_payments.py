"""Paystack TEST MODE: checkout creation, server verification and webhooks."""

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services import paystack_service

from app.models.enums import OrderStatus, UserRole
from app.models.order import Order
from app.models.payments import PaymentTransaction, RefundRequest
from app.models.ticket import Ticket

API = "/api/v1"


def reserve(client, headers, tier_id, quantity=1):
    return client.post(
        f"{API}/orders",
        json={"tier_id": tier_id, "quantity": quantity},
        headers=headers,
    )


def charge_data(reference, amount_minor, currency="NGN", status="success"):
    return {
        "id": 9001,
        "reference": reference,
        "status": status,
        "amount": amount_minor,
        "currency": currency,
        "channel": "card",
        "gateway_response": "Successful",
        "paid_at": "2026-12-02T10:00:00.000Z",
    }


def webhook_body(
    reference,
    amount_minor,
    currency="NGN",
    status="success",
    event="charge.success",
):
    return json.dumps(
        {
            "event": event,
            "data": charge_data(reference, amount_minor, currency, status),
        }
    ).encode()


def sign(body: bytes, secret: str = "whsec_unit") -> str:
    return hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()


def post_webhook(client, body: bytes, signature: str | None = None):
    return client.post(
        f"{API}/payments/webhook/paystack",
        content=body,
        headers={
            "content-type": "application/json",
            "x-paystack-signature": (
                sign(body) if signature is None else signature
            ),
        },
    )


@pytest.fixture
def sale(db, make_user, make_event, make_tier):
    organiser = make_user(role=UserRole.ORGANISER)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event, price_minor=500000, quantity=5)

    return buyer, event, tier


@pytest.fixture
def started(client, sale, auth, paystack_mode, fake_paystack):
    """A reserved order with a Paystack checkout already opened."""
    buyer, event, tier = sale
    order = reserve(client, auth(buyer), tier.id, 2).json()

    init = client.post(
        f"{API}/orders/{order['id']}/payment", headers=auth(buyer)
    )
    assert init.status_code == 200

    return buyer, order, init.json()


def test_starting_a_payment_returns_a_paystack_checkout(started):
    _, order, init = started

    assert init["order_id"] == order["id"]
    assert init["amount_minor"] == 1000000
    assert init["currency"] == "NGN"
    assert init["status"] == "pending"
    assert str(order["id"]) in init["reference"]
    assert init["authorization_url"].startswith("https://checkout.paystack.test/")


def test_no_tickets_are_issued_before_verification(client, db, started, auth):
    _, order, _ = started

    db.expire_all()

    assert db.get(Order, order["id"]).status == OrderStatus.PENDING
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0


def test_the_amount_comes_from_the_database(client, started, fake_paystack):
    _, order, init = started

    assert fake_paystack["initialize"][0]["amount_minor"] == 1000000


def test_starting_a_payment_twice_reuses_the_same_checkout(
    client, started, auth, fake_paystack
):
    buyer, order, init = started

    again = client.post(
        f"{API}/orders/{order['id']}/payment", headers=auth(buyer)
    )

    assert again.status_code == 200
    assert again.json()["reference"] == init["reference"]
    assert len(fake_paystack["initialize"]) == 1


def test_verification_issues_the_tickets_once(
    client, db, started, auth, fake_paystack
):
    buyer, order, init = started
    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"]
    )

    first = client.post(
        f"{API}/orders/{order['id']}/verify-payment",
        json={"reference": init["reference"]},
        headers=auth(buyer),
    )

    assert first.status_code == 200
    assert first.json()["status"] == "paid"
    assert len(first.json()["tickets"]) == 2

    second = client.post(
        f"{API}/orders/{order['id']}/verify-payment",
        json={"reference": init["reference"]},
        headers=auth(buyer),
    )

    assert second.status_code == 200
    db.expire_all()
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 2


def test_an_amount_mismatch_is_refused(client, db, started, auth, fake_paystack):
    buyer, order, init = started
    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"] - 1
    )

    response = client.post(
        f"{API}/orders/{order['id']}/verify-payment",
        json={"reference": init["reference"]},
        headers=auth(buyer),
    )

    assert response.status_code == 409
    assert "amount" in response.json()["detail"].lower()

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.PENDING
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0


def test_a_failed_transaction_never_issues_tickets(
    client, db, started, auth, fake_paystack
):
    buyer, order, init = started
    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"], status="failed"
    )

    response = client.post(
        f"{API}/orders/{order['id']}/verify-payment",
        json={"reference": init["reference"]},
        headers=auth(buyer),
    )

    assert response.status_code == 409

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.PENDING
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0


def test_a_valid_webhook_fulfils_the_order(client, db, started, fake_paystack):
    _, order, init = started
    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"]
    )

    response = post_webhook(
        client, webhook_body(init["reference"], init["amount_minor"])
    )

    assert response.status_code == 200
    assert response.json()["status"] == "processed"

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.PAID
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 2


def test_a_repeated_webhook_is_ignored(client, db, started, fake_paystack):
    _, order, init = started
    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"]
    )
    body = webhook_body(init["reference"], init["amount_minor"])

    assert post_webhook(client, body).status_code == 200
    repeated = post_webhook(client, body)

    assert repeated.status_code == 200
    assert repeated.json()["status"] == "duplicate"

    db.expire_all()
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 2


def test_an_invalid_signature_is_rejected(client, db, started, fake_paystack):
    _, order, init = started
    body = webhook_body(init["reference"], init["amount_minor"])

    response = post_webhook(client, body, signature="0" * 128)

    assert response.status_code == 401

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.PENDING
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0


def test_a_missing_webhook_secret_fails_closed(
    client, db, started, fake_paystack, paystack_mode, monkeypatch
):
    _, order, init = started
    monkeypatch.setattr(paystack_mode, "paystack_webhook_secret", None)
    body = webhook_body(init["reference"], init["amount_minor"])

    response = post_webhook(client, body)

    assert response.status_code == 503

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.PENDING
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0


def test_a_simulated_payment_is_refused_in_paystack_mode(
    client, db, started, auth
):
    buyer, order, _ = started

    response = client.post(
        f"{API}/orders/{order['id']}/pay", headers=auth(buyer)
    )

    assert response.status_code == 409

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.PENDING
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0


def test_a_charge_for_an_expired_order_is_refunded_not_ticketed(
    client, db, started, fake_paystack
):
    _, order, init = started
    stored = db.get(Order, order["id"])
    stored.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    fake_paystack["verify"][init["reference"]] = charge_data(
        init["reference"], init["amount_minor"]
    )
    response = post_webhook(
        client, webhook_body(init["reference"], init["amount_minor"])
    )

    assert response.status_code == 200

    db.expire_all()
    assert db.get(Order, order["id"]).status == OrderStatus.EXPIRED
    assert db.query(Ticket).filter_by(order_id=order["id"]).count() == 0

    refund = db.query(RefundRequest).filter_by(order_id=order["id"]).one()
    assert refund.status == "pending"
    assert refund.amount_minor == init["amount_minor"]


def test_an_unknown_reference_is_acknowledged_without_side_effects(
    client, db, paystack_mode
):
    body = webhook_body("GTX-unknown-reference", 1000)

    response = post_webhook(client, body)

    assert response.status_code == 200
    assert response.json()["status"] == "processed"
    assert db.query(Ticket).count() == 0


def test_the_payment_record_keeps_the_provider_reference(
    client, db, started, fake_paystack
):
    _, order, init = started

    payment = (
        db.query(PaymentTransaction).filter_by(order_id=order["id"]).one()
    )

    assert payment.provider == "paystack"
    assert payment.reference == init["reference"]
    assert payment.amount_minor == init["amount_minor"]
    assert payment.currency == "NGN"



@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("paystack_secret_key", "sk_live_never-allow-live"),
        ("paystack_public_key", "pk_live_never-allow-live"),
    ],
)
def test_live_paystack_credentials_are_rejected(field, value):
    values = {
        "database_url": "sqlite:///unused.db",
        "secret_key": "unit-test-secret",
        field: value,
    }
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


def test_paystack_headers_reject_live_secret_even_if_settings_are_mutated(monkeypatch):
    settings = paystack_service.get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_live_not-allowed")

    with pytest.raises(paystack_service.PaymentConfigurationError):
        paystack_service._headers()


def test_paystack_api_endpoint_must_be_the_official_https_host(monkeypatch):
    settings = paystack_service.get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_unit")
    monkeypatch.setattr(settings, "paystack_base_url", "http://example.com")

    with pytest.raises(paystack_service.PaymentConfigurationError):
        paystack_service._request("GET", "/transaction/verify/reference")
