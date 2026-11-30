
import pytest
from sqlalchemy import select

from app.models.user import User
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
