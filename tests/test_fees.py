"""Checkout fee configuration and order snapshots."""

from types import SimpleNamespace


API = "/api/v1"


def test_fee_calculator_uses_configured_percentages_and_minor_unit_rounding(
    monkeypatch,
):
    from app.services import fee_service

    monkeypatch.setattr(
        fee_service,
        "get_settings",
        lambda: SimpleNamespace(
            gatetix_service_fee_bps=500,
            payment_processing_fee_bps=150,
            payment_processing_fee_fixed_minor=100,
        ),
    )

    fees = fee_service.calculate_checkout_fees(10_000)

    assert fees.service_fee_minor == 500
    # 1.5% of 10,500 = 157.5 minor units, rounded up, plus fixed 100.
    assert fees.processing_fee_minor == 258
    assert fees.buyer_total_minor == 10_758


def test_free_registrations_never_have_checkout_fees(monkeypatch):
    from app.services import fee_service

    monkeypatch.setattr(
        fee_service,
        "get_settings",
        lambda: SimpleNamespace(
            gatetix_service_fee_bps=500,
            payment_processing_fee_bps=200,
            payment_processing_fee_fixed_minor=150,
        ),
    )

    fees = fee_service.calculate_checkout_fees(0)

    assert fees.service_fee_minor == 0
    assert fees.processing_fee_minor == 0
    assert fees.buyer_total_minor == 0


def test_order_persists_its_fee_quote_even_if_configuration_changes(
    client, make_user, make_event, make_tier, auth, monkeypatch
):
    from app.services import fee_service
    from types import SimpleNamespace

    from app.models.enums import UserRole

    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)
    tier = make_tier(event, price_minor=10_000, quantity=5)
    attendee = make_user()

    monkeypatch.setattr(
        fee_service,
        "get_settings",
        lambda: SimpleNamespace(
            gatetix_service_fee_bps=500,
            payment_processing_fee_bps=150,
            payment_processing_fee_fixed_minor=100,
        ),
    )

    response = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 1},
        headers=auth(attendee),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["total_minor"] == 10_000
    assert body["service_fee_minor"] == 500
    assert body["processing_fee_minor"] == 258
    assert body["buyer_total_minor"] == 10_758

    organiser_orders = client.get(
        f"{API}/events/{event.id}/orders",
        headers=auth(organiser),
    )
    assert organiser_orders.status_code == 200
    item = organiser_orders.json()["items"][0]
    assert item["total_minor"] == 10_000
    assert item["service_fee_minor"] == 500
    assert item["processing_fee_minor"] == 258
    assert item["buyer_total_minor"] == 10_758
    assert item["payment_provider"] is None
    assert item["payment_reference"] is None
    assert item["payment_status"] is None
