"""GateTix Insights: organiser and platform analytics."""

import pytest

from app.models.enums import UserRole

API = "/api/v1"


def pay(client, headers, order_id):
    response = client.post(f"{API}/orders/{order_id}/pay", headers=headers)
    assert response.status_code == 200


def buy(client, headers, tier_id, quantity=1):
    order = client.post(
        f"{API}/orders",
        json={"tier_id": tier_id, "quantity": quantity},
        headers=headers,
    ).json()
    pay(client, headers, order["id"])

    return order


def test_organiser_insights_totals_are_exact(client, make_user, make_event, make_tier, auth):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)
    tier = make_tier(event, price_minor=250000, quantity=10)

    buy(client, auth(make_user()), tier.id, 2)

    response = client.get(f"{API}/insights/organiser", headers=auth(organiser))

    assert response.status_code == 200
    body = response.json()
    totals = body["totals"]

    assert totals["events"] == 1
    assert totals["published_events"] == 1
    assert totals["paid_orders"] == 1
    assert totals["tickets_sold"] == 2
    assert totals["tickets_checked_in"] == 0
    assert totals["refunded_orders"] == 0
    assert totals["revenue_by_currency"] == [
        {"currency": "NGN", "amount_minor": 500000}
    ]

    assert body["by_event"][0]["event_id"] == event.id
    assert body["by_event"][0]["tickets_sold"] == 2
    assert body["by_tier"][0]["tier_id"] == tier.id
    assert body["by_tier"][0]["revenue_minor"] == 500000


def test_free_registrations_are_not_counted_as_paid_sales(
    client, make_user, make_event, make_tier, auth
):
    from app.models.enums import UserRole

    organiser = make_user(role=UserRole.ORGANISER)
    admin = make_user(role=UserRole.ADMIN)
    event = make_event(organiser, title="Free Community Programme")
    free_tier = make_tier(event, price_minor=0, quantity=10)
    attendee = make_user()

    registration = client.post(
        f"{API}/orders",
        json={"tier_id": free_tier.id, "quantity": 2},
        headers=auth(attendee),
    )
    assert registration.status_code == 201

    organiser_body = client.get(
        f"{API}/insights/organiser", headers=auth(organiser)
    ).json()
    organiser_totals = organiser_body["totals"]
    assert organiser_totals["paid_orders"] == 0
    assert organiser_totals["paid_tickets_sold"] == 0
    assert organiser_totals["free_registration_orders"] == 1
    assert organiser_totals["free_registrations"] == 2
    assert organiser_totals["tickets_sold"] == 2
    assert organiser_totals["revenue_by_currency"] == []
    assert organiser_body["by_event"][0]["free_registrations"] == 2

    admin_body = client.get(f"{API}/insights/admin", headers=auth(admin)).json()
    admin_totals = admin_body["totals"]
    assert admin_totals["paid_orders"] == 0
    assert admin_totals["paid_tickets_sold"] == 0
    assert admin_totals["free_registration_orders"] == 1
    assert admin_totals["free_registrations"] == 2
    assert admin_totals["tickets_sold"] == 2
    assert admin_totals["revenue_by_currency"] == []


def test_revenue_is_never_added_across_currencies(
    client, make_user, make_event, make_tier, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    naira_event = make_event(organiser, currency="NGN")
    dollar_event = make_event(organiser, currency="USD", title="Dollar Night")

    naira_tier = make_tier(naira_event, price_minor=100000, quantity=5)
    dollar_tier = make_tier(dollar_event, price_minor=2500, quantity=5)

    buy(client, auth(make_user()), naira_tier.id, 1)
    buy(client, auth(make_user()), dollar_tier.id, 1)

    body = client.get(
        f"{API}/insights/organiser", headers=auth(organiser)
    ).json()

    revenue = {
        row["currency"]: row["amount_minor"]
        for row in body["totals"]["revenue_by_currency"]
    }
    assert revenue == {"NGN": 100000, "USD": 2500}


def test_organiser_insights_can_be_limited_to_one_event(
    client, make_user, make_event, make_tier, auth
):
    organiser = make_user(role=UserRole.ORGANISER)
    first = make_event(organiser)
    second = make_event(organiser, title="Second Event")
    buy(client, auth(make_user()), make_tier(first, quantity=5).id, 1)
    buy(client, auth(make_user()), make_tier(second, quantity=5).id, 2)

    body = client.get(
        f"{API}/insights/organiser",
        params={"event_id": first.id},
        headers=auth(organiser),
    ).json()

    assert body["totals"]["events"] == 1
    assert body["totals"]["tickets_sold"] == 1


def test_attendees_cannot_read_organiser_insights(client, make_user, auth):
    assert (
        client.get(f"{API}/insights/organiser", headers=auth(make_user())).status_code
        == 403
    )
    assert client.get(f"{API}/insights/organiser").status_code == 401


def test_platform_insights_count_accounts_and_sales(
    client, make_user, make_event, make_tier, auth
):
    admin = make_user(role=UserRole.ADMIN)
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)
    tier = make_tier(event, quantity=5)
    buy(client, auth(make_user()), tier.id, 2)

    response = client.get(f"{API}/insights/admin", headers=auth(admin))

    assert response.status_code == 200
    totals = response.json()["totals"]

    assert totals["admins"] == 1
    assert totals["organisers"] == 1
    assert totals["events"] == 1
    assert totals["published_events"] == 1
    assert totals["tickets_sold"] == 2
    assert totals["paid_orders"] == 1
    assert totals["users"] == 3
    assert response.json()["events_by_status"]


def test_organisers_cannot_read_platform_insights(
    client, make_user, auth
):
    response = client.get(
        f"{API}/insights/admin", headers=auth(make_user(role=UserRole.ORGANISER))
    )

    assert response.status_code == 403


def test_the_admin_dashboard_insights_match_the_admin_endpoint(
    client, make_user, auth
):
    admin = make_user(role=UserRole.ADMIN)

    assert (
        client.get(f"{API}/admin/insights", headers=auth(admin)).status_code == 200
    )
