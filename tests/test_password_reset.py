
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from app.core.security import verify_password
from app.models.password_reset import PasswordResetToken
from app.models.user_session import UserSession
from app.services.email_service import EmailDeliveryError
from app.services.session_service import create_session


@pytest.fixture
def captured_emails(monkeypatch):
    """Capture outgoing password reset emails without using real SMTP."""

    emails = []

    def fake_send_email(recipient, subject, body, **branding):
        emails.append(
            {
                "recipient": recipient,
                "subject": subject,
                "body": body,
                **branding,
            }
        )

    monkeypatch.setattr(
        "app.services.password_reset_service.send_email",
        fake_send_email,
    )

    return emails


def request_reset(client, email):
    return client.post(
        "/api/v1/auth/forgot-password",
        json={"email": email},
    )


def extract_reset_token(email_body):
    """Extract the token from the frontend URL fragment."""

    match = re.search(r"#token=([A-Za-z0-9_-]+)", email_body)

    assert match is not None, "Reset token was not found in the email."

    return match.group(1)


def test_forgot_password_sends_reset_email(
    client,
    db,
    make_user,
    captured_emails,
):
    user = make_user(email="reset@example.com")

    response = request_reset(client, user.email)

    assert response.status_code == 200
    assert "If an eligible account exists" in response.json()["message"]

    assert len(captured_emails) == 1

    email = captured_emails[0]

    assert email["recipient"] == user.email
    assert email["subject"] == "Reset your GateTix password"
    assert "GateTix Team" in email["body"]
    assert "30 minutes" in email["body"]

    token = extract_reset_token(email["body"])

    # Confirm that only the token hash is stored in the database.
    records = db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id
    ).all()

    assert len(records) == 1
    assert records[0].token_hash == hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()
    assert records[0].token_hash != token


def test_unknown_email_gets_generic_response(
    client,
    captured_emails,
):
    response = request_reset(
        client,
        "unknown@example.com",
    )

    assert response.status_code == 200
    assert response.json()["message"] == (
        "If an eligible account exists for that email address, "
        "password reset instructions will be sent."
    )

    assert captured_emails == []


def test_unverified_account_does_not_receive_reset_email(
    client,
    make_user,
    captured_emails,
):
    user = make_user(
        email="unverified@example.com",
        is_email_verified=False,
    )

    response = request_reset(client, user.email)

    assert response.status_code == 200
    assert captured_emails == []


def test_password_reset_changes_password_and_revokes_sessions(
    client,
    db,
    make_user,
    captured_emails,
):
    user = make_user(email="change-password@example.com")

    # Create an existing authenticated session.
    old_access_token, _, _ = create_session(db, user.id)

    old_session = db.query(UserSession).filter(
        UserSession.user_id == user.id
    ).one()

    # Request a reset email.
    request_response = request_reset(client, user.email)

    assert request_response.status_code == 200
    assert len(captured_emails) == 1

    token = extract_reset_token(captured_emails[0]["body"])

    # Submit the new password.
    reset_response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": token,
            "new_password": "BrandNew123",
        },
    )

    assert reset_response.status_code == 200
    assert reset_response.json()["message"] == (
        "Your password has been reset successfully. "
        "Please log in again with your new password."
    )

    db.refresh(user)
    db.refresh(old_session)

    # Confirm the password was changed.
    assert verify_password("BrandNew123", user.hashed_password)
    assert not verify_password("Password123", user.hashed_password)

    # Confirm the old session was revoked.
    assert old_session.revoked_at is not None

    # Confirm the old access token no longer works.
    old_session_response = client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {old_access_token}",
        },
    )

    assert old_session_response.status_code == 401

    # The old password must no longer work.
    old_login = client.post(
        "/api/v1/auth/login",
        json={
            "email": user.email,
            "password": "Password123",
        },
    )

    assert old_login.status_code == 401

    # The new password must work.
    new_login = client.post(
        "/api/v1/auth/login",
        json={
            "email": user.email,
            "password": "BrandNew123",
        },
    )

    assert new_login.status_code == 200


def test_reset_token_cannot_be_used_twice(
    client,
    make_user,
    captured_emails,
):
    user = make_user(email="single-use@example.com")

    request_reset(client, user.email)

    token = extract_reset_token(captured_emails[0]["body"])

    first_response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": token,
            "new_password": "FirstNew123",
        },
    )

    assert first_response.status_code == 200

    second_response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": token,
            "new_password": "SecondNew123",
        },
    )

    assert second_response.status_code == 400


def test_reset_sends_a_confirmation_email_to_the_sign_in_page(
    client,
    make_user,
    captured_emails,
):
    user = make_user(email="confirm-reset@example.com")

    request_reset(client, user.email)
    token = extract_reset_token(captured_emails[0]["body"])

    response = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "BrandNew123"},
    )

    assert response.status_code == 200
    assert response.json()["confirmation_email_sent"] is True

    confirmation = captured_emails[-1]
    assert confirmation["subject"] == "Your GateTix password was changed"
    assert confirmation["recipient"] == user.email
    assert confirmation["cta_url"].endswith("/login")
    assert "/login" in confirmation["body"]
    assert "BrandNew123" not in confirmation["body"]


def test_invalid_reset_token_is_rejected(client):
    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": secrets.token_urlsafe(48),
            "new_password": "NewPassword123",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Invalid or expired password reset link."
    )


def test_expired_reset_token_is_rejected(
    client,
    db,
    make_user,
):
    user = make_user(email="expired@example.com")

    raw_token = secrets.token_urlsafe(48)

    expired_record = PasswordResetToken(
        user_id=user.id,
        token_hash=hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest(),
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )

    db.add(expired_record)
    db.commit()

    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": raw_token,
            "new_password": "NewPassword123",
        },
    )

    assert response.status_code == 400


def test_invalid_new_password_is_rejected(client):
    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": "some-reset-token",
            "new_password": "passwordonly",
        },
    )

    assert response.status_code == 422


def test_password_reset_email_failure_keeps_generic_response(
    client,
    make_user,
    monkeypatch,
):
    user = make_user(email="delivery-failure@example.com")

    def failing_send_email(*args, **kwargs):
        raise EmailDeliveryError("SMTP unavailable")

    monkeypatch.setattr(
        "app.services.password_reset_service.send_email",
        failing_send_email,
    )

    response = request_reset(client, user.email)

    assert response.status_code == 200
    assert response.json()["message"] == (
        "If an eligible account exists for that email address, "
        "password reset instructions will be sent."
    )


def test_a_new_reset_link_does_not_invalidate_another_unexpired_link(
    client,
    db,
    make_user,
    captured_emails,
):
    """A second email request must not invalidate a still-live earlier link."""
    user = make_user(email="rotate-reset@example.com")

    assert request_reset(client, user.email).status_code == 200
    first_token = extract_reset_token(captured_emails[0]["body"])

    # Ask again straight away. Both links should remain valid until one succeeds.
    assert request_reset(client, user.email).status_code == 200
    second_token = extract_reset_token(captured_emails[1]["body"])

    assert second_token != first_token
    assert "30 minutes" in captured_emails[1]["body"]

    records = db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id
    ).all()

    assert len(records) == 2
    stored_hashes = {record.token_hash for record in records}
    assert hashlib.sha256(first_token.encode("utf-8")).hexdigest() in stored_hashes
    assert hashlib.sha256(second_token.encode("utf-8")).hexdigest() in stored_hashes

    # Either email can be used. Once one succeeds, the remaining links are revoked.
    first_response = client.post(
        "/api/v1/auth/reset-password",
        json={"token": first_token, "new_password": "FirstNew123"},
    )
    assert first_response.status_code == 200

    second_response = client.post(
        "/api/v1/auth/reset-password",
        json={"token": second_token, "new_password": "SecondNew123"},
    )
    assert second_response.status_code == 400

def test_an_expired_reset_link_can_be_replaced_without_registering_again(
    client,
    db,
    make_user,
    captured_emails,
):
    user = make_user(email="expired-replace@example.com")

    request_reset(client, user.email)
    expired_token = extract_reset_token(captured_emails[0]["body"])

    record = db.query(PasswordResetToken).one()
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    assert client.post(
        "/api/v1/auth/reset-password",
        json={"token": expired_token, "new_password": "ExpiredNew123"},
    ).status_code == 400

    assert request_reset(client, user.email).status_code == 200

    fresh_token = extract_reset_token(captured_emails[-1]["body"])

    assert client.post(
        "/api/v1/auth/reset-password",
        json={"token": fresh_token, "new_password": "FreshNew123"},
    ).status_code == 200



def test_password_reset_reports_when_confirmation_email_cannot_be_sent(
    client, make_user, monkeypatch
):
    from app.services.email_service import EmailDeliveryError

    user = make_user(email="confirmation-delivery-failure@example.com")
    captured = []

    def fail_only_confirmation(recipient, subject, body, **branding):
        if subject == "Your GateTix password was changed":
            raise EmailDeliveryError()
        captured.append({"recipient": recipient, "subject": subject, "body": body})

    monkeypatch.setattr(
        "app.services.password_reset_service.send_email",
        fail_only_confirmation,
    )

    request_response = request_reset(client, user.email)
    assert request_response.status_code == 200
    token = extract_reset_token(captured[0]["body"])

    reset_response = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "AnotherNew123"},
    )

    assert reset_response.status_code == 200
    assert reset_response.json()["confirmation_email_sent"] is False
    assert reset_response.json()["message"].startswith(
        "Your password has been reset successfully."
    )
