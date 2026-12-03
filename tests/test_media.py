"""Cloudinary media: validation, ownership and safe failure."""

import pytest

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.models.enums import UserRole
from app.services import media_service

API = "/api/v1"

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 256


@pytest.fixture
def cloudinary(monkeypatch):
    """Replace the Cloudinary SDK with an in-memory recorder."""
    stored: dict = {"uploads": [], "deleted": []}

    monkeypatch.setattr(media_service, "is_configured", lambda: True)

    def upload_image(*args, **kwargs):
        stored["uploads"].append(kwargs)
        return {
            "public_id": "gatetix/events/poster-1",
            "url": "https://res.cloudinary.com/demo/poster-1.png",
        }

    monkeypatch.setattr(media_service, "upload_image", upload_image)
    monkeypatch.setattr(
        media_service,
        "delete_image",
        lambda public_id: stored["deleted"].append(public_id),
    )

    return stored


def test_validate_image_accepts_a_png():
    assert media_service.validate_image(PNG, "image/png")


def test_validate_image_rejects_other_files():
    with pytest.raises(AppError):
        media_service.validate_image(b"just some text", "text/plain")


def test_validate_image_rejects_a_file_that_is_not_really_an_image():
    with pytest.raises(AppError):
        media_service.validate_image(b"not really a png", "image/png")


def test_validate_image_rejects_oversized_files():
    oversized = PNG + b"0" * get_settings().media_max_upload_bytes

    with pytest.raises(AppError):
        media_service.validate_image(oversized, "image/png")


def test_an_organiser_uploads_an_event_poster(
    client, db, auth, make_user, make_event, cloudinary
):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.put(
        f"{API}/events/{event.id}/poster",
        files={"file": ("poster.png", PNG, "image/png")},
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert response.json()["poster_url"].startswith("https://res.cloudinary.com/")
    assert cloudinary["uploads"]


def test_only_the_owning_organiser_can_replace_a_poster(
    client, auth, make_user, make_event, cloudinary
):
    owner = make_user(role=UserRole.ORGANISER)
    event = make_event(owner)

    assert (
        client.put(
            f"{API}/events/{event.id}/poster",
            files={"file": ("poster.png", PNG, "image/png")},
            headers=auth(make_user(role=UserRole.ORGANISER)),
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{API}/events/{event.id}/poster",
            files={"file": ("poster.png", PNG, "image/png")},
            headers=auth(make_user()),
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{API}/events/{event.id}/poster",
            files={"file": ("poster.png", PNG, "image/png")},
        ).status_code
        == 401
    )


def test_a_non_image_upload_is_refused(
    client, auth, make_user, make_event, monkeypatch
):
    monkeypatch.setattr(media_service, "is_configured", lambda: True)
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.put(
        f"{API}/events/{event.id}/poster",
        files={"file": ("notes.txt", b"plain text", "text/plain")},
        headers=auth(organiser),
    )

    assert response.status_code == 400


def test_uploads_fail_cleanly_when_cloudinary_is_not_configured(
    client, auth, make_user, make_event, monkeypatch
):
    monkeypatch.setattr(media_service, "is_configured", lambda: False)
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.put(
        f"{API}/events/{event.id}/poster",
        files={"file": ("poster.png", PNG, "image/png")},
        headers=auth(organiser),
    )

    assert response.status_code == 503


def test_removing_a_poster_deletes_the_stored_image(
    client, auth, make_user, make_event, cloudinary
):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)
    client.put(
        f"{API}/events/{event.id}/poster",
        files={"file": ("poster.png", PNG, "image/png")},
        headers=auth(organiser),
    ).json()

    response = client.delete(
        f"{API}/events/{event.id}/poster", headers=auth(organiser)
    )

    assert response.status_code == 200
    assert response.json()["poster_url"] is None
    assert cloudinary["deleted"] == ["gatetix/events/poster-1"]


def test_an_avatar_is_uploaded_for_the_signed_in_user(
    client, auth, make_user, cloudinary
):
    user = make_user()

    response = client.put(
        f"{API}/users/me/avatar",
        files={"file": ("me.png", PNG, "image/png")},
        headers=auth(user),
    )

    assert response.status_code == 200
    assert response.json()["avatar_url"].startswith("https://res.cloudinary.com/")
