from datetime import timedelta

from app.models.enums import ApplicationStatus, UserRole
from app.models.growth import CommissionLedger, PromoterProfile
from app.models.order import Order
from app.services.promoter_service import record_commission_for_verified_payment


API = "/api/v1"


def approved_promoter(db, make_user):
    promoter = make_user(role=UserRole.ATTENDEE)
    db.add(
        PromoterProfile(
            user_id=promoter.id,
            status=ApplicationStatus.APPROVED,
        )
    )
    db.commit()
    return promoter


def test_organiser_can_create_and_list_promoter_link(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter = approved_promoter(db, make_user)
    event = make_event(organiser)

    created = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={
            "promoter_id": promoter.id,
            "commission_bps": 750,
            "code": "summer2026",
        },
    )
    assert created.status_code == 201
    assert created.json()["code"] == "SUMMER2026"
    assert created.json()["commission_bps"] == 750
    assert created.json()["is_active"] is True

    listed = client.get(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_only_approved_promoters_can_receive_links(
    client, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    event = make_event(organiser)

    response = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={"promoter_id": attendee.id, "commission_bps": 500},
    )
    assert response.status_code == 409


def test_non_owner_cannot_manage_event_promoter_links(
    client, make_user, make_event, auth, db
):
    owner = make_user(role=UserRole.ORGANISER)
    other = make_user(role=UserRole.ORGANISER)
    promoter = approved_promoter(db, make_user)
    event = make_event(owner)

    response = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(other),
        json={"promoter_id": promoter.id, "commission_bps": 500},
    )
    assert response.status_code == 403


def test_promoter_can_list_own_links_and_organiser_can_deactivate(
    client, db, make_user, make_event, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter = approved_promoter(db, make_user)
    event = make_event(organiser)
    created = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={"promoter_id": promoter.id, "commission_bps": 500},
    ).json()

    own_links = client.get(
        f"{API}/promoters/me/links",
        headers=auth(promoter),
    )
    assert own_links.status_code == 200
    assert own_links.json()[0]["id"] == created["id"]

    deactivated = client.patch(
        f"{API}/promoters/links/{created['id']}/deactivate",
        headers=auth(organiser),
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False


def test_referral_code_is_saved_as_order_attribution(
    client, db, make_user, make_event, make_tier, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter = approved_promoter(db, make_user)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event)

    link = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={"promoter_id": promoter.id, "commission_bps": 500},
    ).json()

    response = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={"tier_id": tier.id, "quantity": 1, "referral_code": link["code"]},
    )
    assert response.status_code == 201

    from app.models.growth import PromoterAttribution
    attribution = db.query(PromoterAttribution).filter_by(
        order_id=response.json()["id"]
    ).one()
    assert attribution.promoter_link_id == link["id"]


def test_simulated_payment_does_not_create_commission_but_verified_hook_can(
    client, db, make_user, make_event, make_tier, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter = approved_promoter(db, make_user)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event)

    link = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={"promoter_id": promoter.id, "commission_bps": 1000},
    ).json()

    reserved = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={"tier_id": tier.id, "quantity": 2, "referral_code": link["code"]},
    )
    assert reserved.status_code == 201
    order_id = reserved.json()["id"]

    paid = client.post(
        f"{API}/orders/{order_id}/pay",
        headers=auth(buyer),
    )
    assert paid.status_code == 200
    assert db.query(CommissionLedger).filter_by(order_id=order_id).count() == 0

    order = db.get(Order, order_id)
    ledger = record_commission_for_verified_payment(db, order)
    db.commit()

    assert ledger is not None
    assert ledger.commission_bps == 1000
    assert ledger.currency == order.currency
    assert ledger.amount_minor == order.total_minor // 10


def test_self_referral_is_rejected(
    client, db, make_user, make_event, make_tier, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter_buyer = approved_promoter(db, make_user)
    event = make_event(organiser)
    tier = make_tier(event)

    link = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={"promoter_id": promoter_buyer.id, "commission_bps": 500},
    ).json()

    response = client.post(
        f"{API}/orders",
        headers=auth(promoter_buyer),
        json={"tier_id": tier.id, "quantity": 1, "referral_code": link["code"]},
    )
    assert response.status_code == 400


def test_refund_reverses_existing_promoter_commission(
    client, db, make_user, make_event, make_tier, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter = approved_promoter(db, make_user)
    buyer = make_user()
    event = make_event(organiser)
    tier = make_tier(event)

    link = client.post(
        f"{API}/promoters/events/{event.id}/links",
        headers=auth(organiser),
        json={"promoter_id": promoter.id, "commission_bps": 500},
    ).json()
    reserved = client.post(
        f"{API}/orders",
        headers=auth(buyer),
        json={"tier_id": tier.id, "quantity": 1, "referral_code": link["code"]},
    )
    order_id = reserved.json()["id"]
    assert client.post(
        f"{API}/orders/{order_id}/pay", headers=auth(buyer)
    ).status_code == 200

    order = db.get(Order, order_id)
    ledger = record_commission_for_verified_payment(db, order)
    db.commit()
    assert ledger is not None

    refunded = client.post(
        f"{API}/orders/{order_id}/refund",
        headers=auth(buyer),
    )
    assert refunded.status_code == 200
    db.refresh(ledger)
    assert ledger.status == "reversed"



def test_only_organisers_can_list_approved_promoters(
    client, db, make_user, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    attendee = make_user()
    promoter = approved_promoter(db, make_user)

    response = client.get(
        f"{API}/promoters/approved",
        headers=auth(organiser),
    )
    assert response.status_code == 200
    assert any(
        item["user_id"] == promoter.id and item["name"] == promoter.name
        for item in response.json()
    )

    denied = client.get(
        f"{API}/promoters/approved",
        headers=auth(attendee),
    )
    assert denied.status_code == 403
