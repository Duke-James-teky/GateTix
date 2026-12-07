
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.email_verification import EmailVerification
from app.models.user import User
from app.services.email_verification_service import build_verification_token
from app.services.session_service import create_session


API = "/api/v1"


# Never send real emails during automated tests.
@pytest.fixture(autouse=True)
def mock_email_delivery(monkeypatch):
    monkeypatch.setattr(
        "app.services.email_verification_service.send_email",
        lambda *args, **kwargs: None,
    )


def register(client, email="ada@example.com", password="Password123", name="Ada Obi"):
    return client.post(
        f"{API}/auth/register",
        json={"name": name, "email": email, "password": password},
    )


def login(client, email="ada@example.com", password="Password123"):
    return client.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
    )


def mark_email_as_verified(db, email):
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None

    user.is_email_verified = True
    db.commit()
    db.refresh(user)

    return user


@pytest.fixture
def sent_emails(monkeypatch):
    """Capture verification emails instead of sending them."""
    emails = []

    def capture(recipient, subject, body, **branding):
        emails.append(
            {
                "recipient": recipient,
                "subject": subject,
                "body": body,
                **branding,
            }
        )

    monkeypatch.setattr(
        "app.services.email_verification_service.send_email",
        capture,
    )

    return emails


def verification_token(email):
    return re.search(r"token=([^\s&]+)", email["cta_url"]).group(1)


def verification_code(email):
    return re.search(r"code is (\d{6})", email["body"]).group(1)


def test_verification_email_carries_a_code_and_a_deep_link(client, sent_emails):
    assert register(client).status_code == 201

    assert len(sent_emails) == 1
    email = sent_emails[0]

    assert email["recipient"] == "ada@example.com"
    assert re.fullmatch(r"\d{6}", verification_code(email))
    assert "/verify-email?token=" in email["cta_url"]
    assert email["cta_label"] == "Verify my email"
    assert "10 minutes" in email["body"]


def test_verification_link_verifies_the_account(client, db, sent_emails):
    register(client)

    response = client.post(
        f"{API}/auth/verify-email",
        json={"token": verification_token(sent_emails[0])},
    )

    assert response.status_code == 200

    user = db.scalar(select(User).where(User.email == "ada@example.com"))
    assert user.is_email_verified is True


def test_verification_link_cannot_be_reused(client, sent_emails):
    register(client)
    token = verification_token(sent_emails[0])

    assert client.post(
        f"{API}/auth/verify-email", json={"token": token}
    ).status_code == 200

    assert client.post(
        f"{API}/auth/verify-email", json={"token": token}
    ).status_code == 409


def test_forged_verification_link_is_rejected(client, db):
    register(client)

    user = db.scalar(select(User).where(User.email == "ada@example.com"))
    forged = build_verification_token(
        user.id,
        "123456",
        datetime.now(timezone.utc) + timedelta(minutes=10),
    ).split(".")[0]

    response = client.post(
        f"{API}/auth/verify-email", json={"token": forged}
    )

    assert response.status_code == 400
    assert user.is_email_verified is False


def test_expired_verification_link_is_rejected(client, db):
    register(client)

    user = db.scalar(select(User).where(User.email == "ada@example.com"))
    expired = build_verification_token(
        user.id,
        "123456",
        datetime.now(timezone.utc) - timedelta(minutes=1),
    )

    response = client.post(
        f"{API}/auth/verify-email", json={"token": expired}
    )

    assert response.status_code == 400
    assert "expired" in response.json()["detail"].lower()


def test_wrong_code_is_a_clear_400_not_a_server_error(client):
    register(client)

    response = client.post(
        f"{API}/auth/verify-email",
        json={"email": "ada@example.com", "code": "000000"},
    )

    assert response.status_code == 400
    assert "not correct" in response.json()["detail"].lower()


def test_unknown_email_verification_is_a_clear_400(client):
    response = client.post(
        f"{API}/auth/verify-email",
        json={"email": "nobody@example.com", "code": "123456"},
    )

    assert response.status_code == 400


def test_resend_within_the_cooldown_returns_429(client):
    register(client)

    response = client.post(
        f"{API}/auth/resend-verification",
        json={"email": "ada@example.com"},
    )

    assert response.status_code == 429
    assert "new code in" in response.json()["detail"].lower()
    assert response.json()["retry_after"] > 0


def test_resend_after_the_cooldown_replaces_the_code(
    client, db, sent_emails, monkeypatch
):
    register(client)
    first_token = verification_token(sent_emails[0])

    # Move the previous send far enough back to clear the cooldown.
    record = db.query(EmailVerification).one()
    record.last_sent_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.commit()

    response = client.post(
        f"{API}/auth/resend-verification",
        json={"email": "ada@example.com"},
    )

    assert response.status_code == 200
    assert len(sent_emails) == 2

    # The old link must no longer work; the newest one must.
    assert client.post(
        f"{API}/auth/verify-email", json={"token": first_token}
    ).status_code == 400

    assert client.post(
        f"{API}/auth/verify-email",
        json={"token": verification_token(sent_emails[1])},
    ).status_code == 200


def test_unverified_login_mentions_the_resend_option(client):
    register(client)

    response = login(client)

    assert response.status_code == 403
    assert "verify your email" in response.json()["detail"].lower()


def test_resend_inside_the_cooldown_explains_the_wait(client, sent_emails):
    """A second request inside the cooldown is a clear, timed message."""
    register(client)

    response = client.post(
        f"{API}/auth/resend-verification",
        json={"email": "ada@example.com"},
    )

    assert response.status_code == 429

    body = response.json()
    assert "just sent you a verification email" in body["detail"]
    assert "new code in" in body["detail"]
    assert body["retry_after"] > 0
    assert response.headers["retry-after"] == str(body["retry_after"])

    # Nothing was queued: still exactly one email for this account.
    assert len(sent_emails) == 1


def test_a_new_code_can_be_requested_before_the_old_one_expires(
    client, db, sent_emails
):
    """No waiting for expiry: after the short cooldown a fresh code replaces it."""
    register(client)
    old_code = verification_code(sent_emails[0])
    old_token = verification_token(sent_emails[0])

    record = db.query(EmailVerification).one()
    record.last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=61)
    db.commit()

    response = client.post(
        f"{API}/auth/resend-verification",
        json={"email": "ada@example.com"},
    )

    assert response.status_code == 200
    assert len(sent_emails) == 2
    assert verification_code(sent_emails[1]) != old_code

    # Only one code exists, and it is the newest one.
    assert db.query(EmailVerification).count() == 1

    # The old code and its link are both dead immediately.
    assert client.post(
        f"{API}/auth/verify-email",
        json={"email": "ada@example.com", "code": old_code},
    ).status_code == 400

    replaced_link = client.post(
        f"{API}/auth/verify-email", json={"token": old_token}
    )
    assert replaced_link.status_code == 400
    assert "newer" in replaced_link.json()["detail"].lower()

    # The newest code still works.
    assert client.post(
        f"{API}/auth/verify-email",
        json={"email": "ada@example.com", "code": verification_code(sent_emails[1])},
    ).status_code == 200


def test_expired_code_can_be_replaced_without_registering_again(
    client, db, sent_emails
):
    register(client)
    old_code = verification_code(sent_emails[0])

    # Let the code expire without waiting ten real minutes.
    record = db.query(EmailVerification).one()
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    record.last_sent_at = datetime.now(timezone.utc) - timedelta(minutes=11)
    db.commit()

    expired = client.post(
        f"{API}/auth/verify-email",
        json={"email": "ada@example.com", "code": old_code},
    )

    assert expired.status_code == 400
    assert "expired" in expired.json()["detail"].lower()

    resent = client.post(
        f"{API}/auth/resend-verification",
        json={"email": "ada@example.com"},
    )

    assert resent.status_code == 200
    assert len(sent_emails) == 2

    assert client.post(
        f"{API}/auth/verify-email",
        json={"email": "ada@example.com", "code": verification_code(sent_emails[1])},
    ).status_code == 200


def test_register_creates_an_unverified_attendee(client, db):
    response = register(client)

    assert response.status_code == 201

    body = response.json()
    assert body["email"] == "ada@example.com"
    assert "message" in body
    assert "access_token" not in body
    assert "password" not in body
    assert "hashed_password" not in body

    user = db.scalar(select(User).where(User.email == "ada@example.com"))
    assert user is not None
    assert user.is_email_verified is False
    assert user.role.value == "attendee"


def test_register_rejects_a_duplicate_email_in_any_letter_case(client):
    assert register(client).status_code == 201

    response = register(client, email="ADA@Example.com")

    assert response.status_code == 409
    assert response.json() == {"detail": "Email already registered"}


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Ada Obi", "email": "ada@example.com", "password": "short1"},
        {"name": "Ada Obi", "email": "not-an-email", "password": "Password123"},
        {"name": "A", "email": "ada@example.com", "password": "Password123"},
    ],
)
def test_register_rejects_invalid_input(client, payload):
    response = client.post(f"{API}/auth/register", json=payload)

    assert response.status_code == 422


def test_unverified_user_cannot_log_in(client):
    register(client)

    response = login(client)

    assert response.status_code == 403


def test_login_returns_a_token_that_works(client, db):
    register(client)
    mark_email_as_verified(db, "ada@example.com")

    response = login(client)

    assert response.status_code == 200

    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]

    # The refresh token should be stored in an HttpOnly cookie,
    # not returned in the response body.
    assert "gatetix_refresh_token" in response.cookies
    assert "refresh_token" not in body

    me = client.get(
        f"{API}/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )

    assert me.status_code == 200
    assert me.json()["email"] == "ada@example.com"


def test_login_gives_the_same_error_for_a_wrong_password_and_an_unknown_email(client):
    register(client)

    wrong_password = login(client, password="WrongPassword1")
    unknown_email = login(client, email="nobody@example.com")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_protected_endpoint_rejects_missing_and_invalid_tokens(client):
    assert client.get(f"{API}/auth/me").status_code == 401

    bad = client.get(
        f"{API}/auth/me",
        headers={"Authorization": "Bearer garbage"},
    )

    assert bad.status_code == 401


def test_deactivated_account_cannot_log_in_or_use_an_old_token(
    client, db, make_user
):
    user = make_user(
        email="gone@example.com",
        password="Password123",
    )

    # Create a real database-backed session for the access token.
    access_token, _, _ = create_session(db, user.id)

    headers = {
        "Authorization": f"Bearer {access_token}",
    }

    user.is_active = False
    db.commit()

    assert login(client, email="gone@example.com").status_code == 403

    response = client.get(f"{API}/auth/me", headers=headers)
    assert response.status_code == 401



def test_registration_keeps_created_account_when_verification_email_fails(
    client, db, monkeypatch
):
    from app.models.user import User
    from app.services.email_service import EmailDeliveryError

    def reject_send(*args, **kwargs):
        raise EmailDeliveryError()

    monkeypatch.setattr(
        "app.services.email_verification_service.send_email",
        reject_send,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Mail Failure User",
            "email": "mail-failure@example.com",
            "password": "StrongPass123",
        },
    )

    assert response.status_code == 201
    assert response.json()["email_sent"] is False
    assert "could not send the verification email" in response.json()["message"]

    user = db.query(User).filter(
        User.email == "mail-failure@example.com"
    ).one()
    assert user.is_email_verified is False


def test_resend_verification_returns_service_unavailable_when_provider_rejects(
    client, make_user, monkeypatch
):
    from app.services.email_service import EmailDeliveryError

    user = make_user(
        email="resend-mail-failure@example.com",
        is_email_verified=False,
    )

    def reject_send(*args, **kwargs):
        raise EmailDeliveryError()

    monkeypatch.setattr(
        "app.services.email_verification_service.send_email",
        reject_send,
    )

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": user.email},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Email delivery is temporarily unavailable. Please try again later."
    )
