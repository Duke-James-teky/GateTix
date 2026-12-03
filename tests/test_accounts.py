"""The caller's own account: profile, password and deactivation."""

from app.models.user import User

API = "/api/v1"


def test_a_user_can_change_their_name(client, db, auth, make_user):
    user = make_user()

    response = client.patch(
        f"{API}/users/me", json={"name": "Ada Obi"}, headers=auth(user)
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Ada Obi"

    db.expire_all()
    assert db.get(User, user.id).name == "Ada Obi"


def test_changing_the_password_needs_the_current_one(
    client, auth, make_user
):
    user = make_user()

    response = client.patch(
        f"{API}/users/me",
        json={"current_password": "WrongPassword1", "new_password": "NewSecret123"},
        headers=auth(user),
    )

    assert response.status_code == 400


def test_changing_the_password_signs_every_device_out(
    client, auth, make_user
):
    user = make_user()
    headers = auth(user)

    changed = client.patch(
        f"{API}/users/me",
        json={"current_password": "Password123", "new_password": "NewSecret123"},
        headers=headers,
    )

    assert changed.status_code == 200
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401


def test_a_password_without_a_number_is_refused(client, auth, make_user):
    user = make_user()

    response = client.patch(
        f"{API}/users/me",
        json={"current_password": "Password123", "new_password": "onlyletters"},
        headers=auth(user),
    )

    assert response.status_code == 422


def test_an_unknown_field_is_ignored(client, auth, make_user):
    user = make_user()

    response = client.patch(
        f"{API}/users/me",
        json={"name": "Ada Obi", "role": "admin"},
        headers=auth(user),
    )

    assert response.status_code == 200
    assert response.json()["role"] == user.role.value


def test_deactivating_an_account_requires_the_password(
    client, db, auth, make_user
):
    user = make_user()
    headers = auth(user)

    assert (
        client.request(
            "DELETE",
            f"{API}/users/me",
            json={"password": "WrongPassword1"},
            headers=headers,
        ).status_code
        == 401
    )

    removed = client.request(
        "DELETE",
        f"{API}/users/me",
        json={"password": "Password123"},
        headers=headers,
    )

    assert removed.status_code == 204
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401

    db.expire_all()
    assert db.get(User, user.id).is_active is False
