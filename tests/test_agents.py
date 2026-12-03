"""GateTix Agents: promoter standing, referrals and commission reporting."""

import pytest

from app.models.enums import UserRole
from app.models.growth import CommissionLedger
from app.models.order import Order
from app.services.promoter_service import record_commission_for_verified_payment

API = "/api/v1"


def approve(client, auth, admin, application_id):
    response = client.patch(
        f"{API}/promoters/applications/{application_id}",
        json={"status": "approved"},
        headers=auth(admin),
    )
    assert response.status_code == 200

    return response.json()


def apply(client, auth, user):
    response = client.post(f"{API}/promoters/applications", headers=auth(user))
    assert response.status_code in (200, 201)

    return response.json()["id"]


@pytest.fixture
def agents(db, make_user, make_event, make_tier):
    organiser = make_user(role=UserRole.ORGANISER)
    promoter = make_user()
    buyer = make_user()
    admin = make_user(role=UserRole.ADMIN)
    event = make_event(organiser)
    tier = make_tier(event, price_minor=100000, quantity=10)

    return organiser, promoter, buyer, admin, event, tier


def make_link(client, auth, organiser, event, promoter, bps=500):
    response = client.post(
        f"{API}/promoters/events/{event.id}/links",
        json={"promoter_id": promoter.id, "commission_bps": bps},
        headers=auth(organiser),
    )
    assert response.status_code == 201

    return response.json()


def test_a_new_account_is_not_a_promoter(client, auth, agents):
    _, promoter, _, _, _, _ = agents

    response = client.get(f"{API}/promoters/me", headers=auth(promoter))

    assert response.status_code == 200
    body = response.json()
    assert body["is_approved"] is False
    assert body["status"] is None
    assert body["active_links"] == 0


def test_applying_then_being_approved_changes_my_status(
    client, auth, agents
):
    _, promoter, _, admin, _, _ = agents
    application_id = apply(client, auth, promoter)

    pending = client.get(f"{API}/promoters/me", headers=auth(promoter)).json()
    assert pending["status"] == "pending"
    assert pending["is_approved"] is False

    approve(client, auth, admin, application_id)

    approved = client.get(f"{API}/promoters/me", headers=auth(promoter)).json()
    assert approved["is_approved"] is True
    assert approved["status"] == "approved"


def test_a_second_application_is_refused(client, auth, agents):
    _, promoter, _, _, _, _ = agents
    apply(client, auth, promoter)

    response = client.post(f"{API}/promoters/applications", headers=auth(promoter))

    assert response.status_code == 409


def test_attributed_orders_are_listed_for_the_promoter(
    client, db, auth, agents
):
    organiser, promoter, buyer, admin, event, tier = agents
    approve(client, auth, admin, apply(client, auth, promoter))
    link = make_link(client, auth, organiser, event, promoter)

    reserved = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 2, "referral_code": link["code"]},
        headers=auth(buyer),
    )
    assert reserved.status_code == 201

    body = client.get(
        f"{API}/promoters/me/attributed-orders", headers=auth(promoter)
    ).json()

    assert body["total"] == 1
    row = body["items"][0]
    assert row["order_id"] == reserved.json()["id"]
    assert row["event_id"] == event.id
    assert row["referral_code"] == link["code"]
    assert row["quantity"] == 2
    assert row["currency"] == "NGN"
    assert row["order_status"] == "pending"
    assert row["commission_status"] is None


def test_another_promoter_does_not_see_my_orders(client, auth, agents, make_user):
    organiser, promoter, buyer, admin, event, tier = agents
    approve(client, auth, admin, apply(client, auth, promoter))
    other = make_user()
    approve(client, auth, admin, apply(client, auth, other))
    link = make_link(client, auth, organiser, event, promoter)

    client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 1, "referral_code": link["code"]},
        headers=auth(buyer),
    )

    body = client.get(
        f"{API}/promoters/me/attributed-orders", headers=auth(other)
    )

    assert body.status_code == 200
    assert body.json()["total"] == 0


def test_unapproved_users_cannot_list_attributed_orders(client, auth, agents):
    _, _, buyer, _, _, _ = agents

    response = client.get(
        f"{API}/promoters/me/attributed-orders", headers=auth(buyer)
    )

    assert response.status_code == 403


def test_event_performance_reports_referrals_and_commission(
    client, db, auth, agents
):
    organiser, promoter, buyer, admin, event, tier = agents
    approve(client, auth, admin, apply(client, auth, promoter))
    link = make_link(client, auth, organiser, event, promoter, bps=1000)

    order_id = client.post(
        f"{API}/orders",
        json={"tier_id": tier.id, "quantity": 2, "referral_code": link["code"]},
        headers=auth(buyer),
    ).json()["id"]
    assert client.post(f"{API}/orders/{order_id}/pay", headers=auth(buyer)).status_code == 200

    before = client.get(
        f"{API}/promoters/events/{event.id}/performance",
        headers=auth(organiser),
    ).json()

    assert before["event_id"] == event.id
    assert before["currency"] == "NGN"
    assert before["total_attributed_orders"] == 1
    assert before["total_paid_orders"] == 1
    assert before["total_revenue_minor"] == 200000
    # A simulated payment never earns a commission.
    assert before["total_commission_minor"] == 0

    db.expire_all()
    order = db.get(Order, order_id)
    ledger = record_commission_for_verified_payment(db, order)
    db.commit()
    assert ledger is not None

    after = client.get(
        f"{API}/promoters/events/{event.id}/performance",
        headers=auth(organiser),
    ).json()

    assert after["total_commission_minor"] == 200000 * 1000 // 10000
    assert after["links"][0]["promoter_id"] == promoter.id
    assert after["links"][0]["code"] == link["code"]
    assert after["links"][0]["commission_bps"] == 1000

    refunded = client.post(f"{API}/orders/{order_id}/refund", headers=auth(buyer))
    assert refunded.status_code == 200

    after_refund = client.get(
        f"{API}/promoters/events/{event.id}/performance",
        headers=auth(organiser),
    ).json()

    assert after_refund["total_revenue_minor"] == 0
    assert after_refund["total_commission_minor"] == 0
    assert after_refund["total_reversed_commission_minor"] == 20000


def test_another_organiser_cannot_read_performance(client, auth, agents, make_user):
    _, _, _, _, event, _ = agents
    other = make_user(role=UserRole.ORGANISER)

    response = client.get(
        f"{API}/promoters/events/{event.id}/performance", headers=auth(other)
    )

    assert response.status_code == 403


def test_a_link_can_be_deactivated_and_reactivated(
    client, auth, agents
):
    organiser, promoter, _, admin, event, _ = agents
    approve(client, auth, admin, apply(client, auth, promoter))
    link = make_link(client, auth, organiser, event, promoter)

    off = client.patch(
        f"{API}/promoters/links/{link['id']}/deactivate", headers=auth(organiser)
    )
    assert off.status_code == 200
    assert off.json()["is_active"] is False

    assert (
        client.patch(
            f"{API}/promoters/links/{link['id']}/deactivate",
            headers=auth(organiser),
        ).status_code
        == 409
    )

    on = client.patch(
        f"{API}/promoters/links/{link['id']}/activate", headers=auth(organiser)
    )
    assert on.status_code == 200
    assert on.json()["is_active"] is True

    assert (
        client.patch(
            f"{API}/promoters/links/{link['id']}/activate",
            headers=auth(organiser),
        ).status_code
        == 409
    )


def test_links_show_up_on_my_agents_status(client, auth, agents):
    organiser, promoter, _, admin, event, _ = agents
    approve(client, auth, admin, apply(client, auth, promoter))
    make_link(client, auth, organiser, event, promoter)

    body = client.get(f"{API}/promoters/me", headers=auth(promoter)).json()

    assert body["active_links"] == 1
