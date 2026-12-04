import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

from app.models.enums import UserRole
from app.models.subscriptions import SubscriptionPayment, UserSubscription


API = "/api/v1"


def test_subscription_catalog_is_public_and_seed_is_idempotent(client, make_user, auth):
    admin = make_user(role=UserRole.ADMIN)
    headers = auth(admin)

    first = client.post(f"{API}/admin/subscriptions/seed-defaults", headers=headers)
    second = client.post(f"{API}/admin/subscriptions/seed-defaults", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert {plan["code"] for plan in first.json()} == {
        "attendee_free",
        "organiser_starter",
    }
    assert {plan["code"] for plan in second.json()} == {
        "attendee_free",
        "organiser_starter",
    }

    public = client.get(f"{API}/subscriptions/plans")
    assert public.status_code == 200
    assert {plan["code"] for plan in public.json()} == {
        "attendee_free",
        "organiser_starter",
    }


def test_subscription_overview_requires_login(client):
    response = client.get(f"{API}/subscriptions/me")
    assert response.status_code == 401


def test_subscription_overview_reports_disabled_ai_by_default(
    client, make_user, auth, monkeypatch
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ai_provider", "disabled")
    admin = make_user(role=UserRole.ADMIN)
    headers = auth(admin)
    assert client.post(
        f"{API}/admin/subscriptions/seed-defaults", headers=headers
    ).status_code == 200

    attendee = make_user(role=UserRole.ATTENDEE)
    response = client.get(
        f"{API}/subscriptions/me", headers=auth(attendee)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ai_available"] is False
    assert body["entitlements"]["attendee_plan_code"] == "attendee_free"
    assert body["entitlements"]["organiser_plan_code"] == "organiser_starter"


def test_attendee_can_start_and_cancel_a_simulated_paid_subscription(
    client, make_user, auth
):
    admin = make_user(role=UserRole.ADMIN)
    admin_headers = auth(admin)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=admin_headers,
        json={
            "code": "attendee_plus_test",
            "audience": "attendee",
            "name": "Plus Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "ai_credits_monthly": 25,
            "capabilities": ["ai"],
            "benefits": ["AI event discovery"],
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_plus_test", "billing_period": "monthly"},
    )

    assert started.status_code == 200
    body = started.json()
    assert body["activated"] is True
    assert body["subscription"]["status"] == "active"
    assert body["payment"]["status"] == "successful"

    credits = client.get(f"{API}/subscriptions/credits/attendee", headers=headers)
    assert credits.status_code == 200
    assert credits.json()["allowance"] == 25
    assert credits.json()["remaining"] == 25

    cancelled = client.post(
        f'{API}/subscriptions/{body["subscription"]["id"]}/cancel',
        headers=headers,
        json={"immediate": False},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["cancel_at_period_end"] is True


def test_non_admin_cannot_manage_subscription_plans(client, make_user, auth):
    attendee = make_user(role=UserRole.ATTENDEE)
    response = client.post(
        f"{API}/admin/subscriptions/seed-defaults",
        headers=auth(attendee),
    )
    assert response.status_code == 403

def test_ai_concierge_deducts_one_credit_only_after_success(
    client, make_user, auth, monkeypatch
):
    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_ai_test",
            "audience": "attendee",
            "name": "AI Test",
            "price_minor": 100000,
            "annual_price_minor": 1000000,
            "currency": "NGN",
            "ai_credits_monthly": 8,
            "capabilities": ["ai"],
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_ai_test", "billing_period": "monthly"},
    )
    assert started.status_code == 200

    monkeypatch.setattr(
        "app.services.ai_service.generate_text",
        lambda **kwargs: {
            "text": "I can help you discover events on GateTix.",
            "provider": "unit-test",
            "model": "test-model",
            "prompt_tokens": 12,
            "completion_tokens": 9,
        },
    )

    response = client.post(
        f"{API}/subscriptions/ai/concierge",
        headers=headers,
        json={"message": "How do I find events?"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reply"].startswith("I can help")
    assert body["credits"]["remaining"] == 7
    assert body["credits"]["used"] == 1



def test_cancelling_pending_checkout_abandons_payment_and_late_success_never_activates(
    client, make_user, auth, monkeypatch
):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr("app.services.paystack_service.is_configured", lambda: True)
    monkeypatch.setattr(
        "app.services.paystack_service.initialize_transaction",
        lambda **kwargs: {
            "authorization_url": "https://checkout.paystack.com/test-reference",
            "access_code": "test-access-code",
        },
    )

    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_late_payment_test",
            "audience": "attendee",
            "name": "Late Payment Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_late_payment_test", "billing_period": "monthly"},
    )
    assert started.status_code == 200
    started_body = started.json()
    assert started_body["activated"] is False
    assert started_body["payment"]["status"] == "pending"

    subscription_id = started_body["subscription"]["id"]
    reference = started_body["reference"]

    cancelled = client.post(
        f"{API}/subscriptions/{subscription_id}/cancel",
        headers=headers,
        json={"immediate": False},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    payment_rows = client.get(f"{API}/subscriptions/payments", headers=headers)
    assert payment_rows.status_code == 200
    assert payment_rows.json()[0]["status"] == "abandoned"

    monkeypatch.setattr(
        "app.services.paystack_service.verify_transaction",
        lambda _reference: {
            "status": "success",
            "reference": reference,
            "amount": 150000,
            "currency": "NGN",
            "gateway_response": "Approved",
            "channel": "card",
        },
    )
    verified = client.post(
        f"{API}/subscriptions/verify",
        headers=headers,
        json={"reference": reference},
    )
    assert verified.status_code == 409
    assert "after cancellation" in verified.json()["detail"].lower()

    overview = client.get(f"{API}/subscriptions/me", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["attendee"] is None
    assert any(
        item["status"] == "cancelled"
        for item in overview.json()["history"]
    )

    payment_rows = client.get(f"{API}/subscriptions/payments", headers=headers)
    assert payment_rows.json()[0]["status"] == "successful"


def test_paystack_pending_verification_does_not_mark_payment_failed(
    client, make_user, auth, monkeypatch
):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr("app.services.paystack_service.is_configured", lambda: True)
    monkeypatch.setattr(
        "app.services.paystack_service.initialize_transaction",
        lambda **kwargs: {
            "authorization_url": "https://checkout.paystack.com/pending-reference",
            "access_code": "pending-access-code",
        },
    )

    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_pending_payment_test",
            "audience": "attendee",
            "name": "Pending Payment Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_pending_payment_test", "billing_period": "monthly"},
    )
    assert started.status_code == 200
    reference = started.json()["reference"]

    monkeypatch.setattr(
        "app.services.paystack_service.verify_transaction",
        lambda _reference: {
            "status": "pending",
            "reference": reference,
            "amount": 150000,
            "currency": "NGN",
        },
    )
    verified = client.post(
        f"{API}/subscriptions/verify",
        headers=headers,
        json={"reference": reference},
    )
    assert verified.status_code == 409

    payment_rows = client.get(f"{API}/subscriptions/payments", headers=headers)
    assert payment_rows.status_code == 200
    assert payment_rows.json()[0]["status"] == "pending"



def test_immediately_cancelled_subscription_cannot_be_renewed(
    client, make_user, auth
):
    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_cancel_renew_test",
            "audience": "attendee",
            "name": "Cancel Renewal Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_cancel_renew_test", "billing_period": "monthly"},
    )
    assert started.status_code == 200
    subscription_id = started.json()["subscription"]["id"]

    cancelled = client.post(
        f"{API}/subscriptions/{subscription_id}/cancel",
        headers=headers,
        json={"immediate": True},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_at_period_end"] is False

    renewed = client.post(
        f"{API}/subscriptions/{subscription_id}/renew",
        headers=headers,
    )
    assert renewed.status_code == 409
    assert "start a new subscription" in renewed.json()["detail"].lower()



def test_paystack_webhook_activates_subscription_without_browser_callback(
    client, make_user, auth, paystack_mode, fake_paystack
):
    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_webhook_test",
            "audience": "attendee",
            "name": "Webhook Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_webhook_test", "billing_period": "monthly"},
    )
    assert started.status_code == 200
    assert started.json()["activated"] is False
    reference = started.json()["reference"]

    fake_paystack["verify"][reference] = {
        "id": 9002,
        "reference": reference,
        "status": "success",
        "amount": 150000,
        "currency": "NGN",
        "channel": "card",
        "gateway_response": "Successful",
    }
    body = json.dumps(
        {
            "event": "charge.success",
            "data": {
                "id": 9002,
                "reference": reference,
                "status": "success",
                "amount": 150000,
                "currency": "NGN",
            },
        }
    ).encode()
    signature = hmac.new(
        b"whsec_unit", body, hashlib.sha512
    ).hexdigest()

    webhook = client.post(
        f"{API}/payments/webhook/paystack",
        content=body,
        headers={
            "content-type": "application/json",
            "x-paystack-signature": signature,
        },
    )
    assert webhook.status_code == 200
    assert webhook.json() == {
        "status": "processed",
        "result": "subscription_activated",
    }

    repeated = client.post(
        f"{API}/payments/webhook/paystack",
        content=body,
        headers={
            "content-type": "application/json",
            "x-paystack-signature": signature,
        },
    )
    assert repeated.status_code == 200
    assert repeated.json()["status"] == "duplicate"

    overview = client.get(f"{API}/subscriptions/me", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["attendee"]["status"] == "active"
    assert overview.json()["attendee"]["plan_code"] == "attendee_webhook_test"

    payments = client.get(f"{API}/subscriptions/payments", headers=headers)
    assert payments.status_code == 200
    assert payments.json()[0]["status"] == "successful"



def test_verified_amount_mismatch_is_recorded_but_never_activates_plan(
    client, make_user, auth, monkeypatch
):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr("app.services.paystack_service.is_configured", lambda: True)
    monkeypatch.setattr(
        "app.services.paystack_service.initialize_transaction",
        lambda **kwargs: {
            "authorization_url": "https://checkout.paystack.com/mismatch-reference",
            "access_code": "mismatch-access-code",
        },
    )

    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_mismatch_test",
            "audience": "attendee",
            "name": "Mismatch Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={"plan_code": "attendee_mismatch_test", "billing_period": "monthly"},
    )
    assert started.status_code == 200
    reference = started.json()["reference"]

    monkeypatch.setattr(
        "app.services.paystack_service.verify_transaction",
        lambda _reference: {
            "status": "success",
            "reference": reference,
            "amount": 149999,
            "currency": "NGN",
            "gateway_response": "Approved",
            "channel": "card",
        },
    )
    verified = client.post(
        f"{API}/subscriptions/verify",
        headers=headers,
        json={"reference": reference},
    )
    assert verified.status_code == 409
    assert "payment was received" in verified.json()["detail"].lower()

    payments = client.get(f"{API}/subscriptions/payments", headers=headers)
    assert payments.status_code == 200
    assert payments.json()[0]["status"] == "successful"
    assert "mismatch" in payments.json()[0]["gateway_response"].lower()

    overview = client.get(f"{API}/subscriptions/me", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["attendee"] is None



def test_builtin_free_plan_cannot_be_made_paid_or_deactivated(
    client, make_user, auth
):
    admin = make_user(role=UserRole.ADMIN)
    headers = auth(admin)
    seeded = client.post(
        f"{API}/admin/subscriptions/seed-defaults", headers=headers
    )
    assert seeded.status_code == 200
    free_plan = next(
        plan for plan in seeded.json() if plan["code"] == "attendee_free"
    )

    paid = client.patch(
        f"{API}/admin/subscriptions/plans/{free_plan['id']}",
        headers=headers,
        json={"price_minor": 500000},
    )
    assert paid.status_code == 409

    inactive = client.patch(
        f"{API}/admin/subscriptions/plans/{free_plan['id']}",
        headers=headers,
        json={"is_active": False},
    )
    assert inactive.status_code == 409

    reserved = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=headers,
        json={
            "code": "organiser_starter",
            "audience": "organiser",
            "name": "Fake Starter",
            "price_minor": 100000,
        },
    )
    assert reserved.status_code == 409



def test_pending_renewal_can_complete_after_old_period_expires(
    client, db, make_user, auth, monkeypatch
):
    from app.core.config import get_settings

    admin = make_user(role=UserRole.ADMIN)
    plan_response = client.post(
        f"{API}/admin/subscriptions/plans",
        headers=auth(admin),
        json={
            "code": "attendee_scheduled_renewal_test",
            "audience": "attendee",
            "name": "Scheduled Renewal Test",
            "price_minor": 150000,
            "annual_price_minor": 1500000,
            "currency": "NGN",
            "rank": 1,
        },
    )
    assert plan_response.status_code == 201

    attendee = make_user(role=UserRole.ATTENDEE)
    headers = auth(attendee)
    started = client.post(
        f"{API}/subscriptions/start",
        headers=headers,
        json={
            "plan_code": "attendee_scheduled_renewal_test",
            "billing_period": "monthly",
        },
    )
    assert started.status_code == 200
    subscription_id = started.json()["subscription"]["id"]

    cancelled = client.post(
        f"{API}/subscriptions/{subscription_id}/cancel",
        headers=headers,
        json={"immediate": False},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["cancel_at_period_end"] is True

    settings = get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr("app.services.paystack_service.is_configured", lambda: True)
    monkeypatch.setattr(
        "app.services.paystack_service.initialize_transaction",
        lambda **kwargs: {
            "authorization_url": "https://checkout.paystack.com/renewal-test",
            "access_code": "renewal-test-access",
        },
    )

    renewal = client.post(
        f"{API}/subscriptions/{subscription_id}/renew",
        headers=headers,
    )
    assert renewal.status_code == 200
    reference = renewal.json()["reference"]

    subscription = db.get(UserSubscription, subscription_id)
    payment = (
        db.query(SubscriptionPayment)
        .filter_by(reference=reference)
        .one()
    )
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    subscription.current_period_end = expired_at
    payment.period_start = expired_at
    payment.period_end = expired_at + timedelta(days=30)
    db.commit()

    overview = client.get(f"{API}/subscriptions/me", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["attendee"] is None
    assert any(
        item["status"] == "expired"
        for item in overview.json()["history"]
    )

    monkeypatch.setattr(
        "app.services.paystack_service.verify_transaction",
        lambda _reference: {
            "status": "success",
            "reference": reference,
            "amount": 150000,
            "currency": "NGN",
            "gateway_response": "Approved",
            "channel": "card",
        },
    )
    verified = client.post(
        f"{API}/subscriptions/verify",
        headers=headers,
        json={"reference": reference},
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "active"
