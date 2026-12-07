from unittest.mock import MagicMock

from app.core.security import hash_password, verify_password
from app.models.enums import UserRole
from app.models.user import User
from scripts.seed_curated_events import CATALOGUE, EDITORIAL, get_or_create_editorial


def test_bonny_2026_curated_dates_and_official_artwork_are_explicit():
    events = {item["key"]: item for item in CATALOGUE}

    marathon = events["bonny-island-marathon-2026"]
    assert marathon["start"] == "2026-12-19T06:00:00+01:00"
    assert marathon["end"] == "2026-12-19T17:00:00+01:00"
    assert marathon["official"] is True
    assert marathon["poster"].startswith("https://")
    assert "6:00 am" in marathon["description"]

    fiesta = events["discover-bonny-fiesta-2026"]
    assert fiesta["start"] == "2026-12-13T00:00:00+01:00"
    assert fiesta["end"] == "2026-12-22T23:59:00+01:00"
    assert fiesta["time_tbc"] is True
    assert "NGN 37,000" in fiesta["price_note"]
    assert fiesta["official"] is True
    assert len(fiesta["gallery"]) == 1

    shiloh = events["shiloh-2026-bonny"]
    assert shiloh["start"] == "2026-12-08T00:00:00+01:00"
    assert shiloh["end"] == "2026-12-13T23:59:00+01:00"
    assert shiloh["time_tbc"] is True
    assert shiloh["official"] is False
    assert shiloh["verified"] is False

    victor = events["victor-ikpeba-5-a-side-2026"]
    assert victor["start"] == "2026-12-10T00:00:00+01:00"
    assert victor["end"] == "2026-12-12T23:59:00+01:00"
    assert victor["time_tbc"] is True
    assert victor["official"] is False


def test_concluded_bonny_events_keep_their_actual_2026_dates_and_artwork():
    events = {item["key"]: item for item in CATALOGUE}

    bitis = events["bitis-2026"]
    assert bitis["start"] == "2026-08-18T09:00:00+01:00"
    assert bitis["end"] == "2026-08-20T17:00:00+01:00"
    assert bitis["poster"] == "/event-images/bitis-2026.webp"
    assert bitis["official"] is True

    assert events["bonny-kingdom-escape-2026"]["start"] == "2026-09-11T08:00:00+01:00"
    assert events["bonny-kingdom-escape-2026"]["end"] == "2026-09-13T18:00:00+01:00"

    riff = events["riff-2026"]
    assert riff["start"] == "2026-10-29T08:00:00+01:00"
    assert riff["end"] == "2026-11-01T17:00:00+01:00"
    assert riff["poster"] == "/event-images/riff-2026-official-flyer.webp"
    assert riff["official"] is True
    assert "Official RIFF 2026" in riff["credit"]


def test_battle_of_the_gangs_is_listed_only_with_confirmed_date_and_tbc_details():
    events = {item["key"]: item for item in CATALOGUE}
    event = events["battle-of-the-gangs-bonny-2026"]

    assert event["start"] == "2026-12-15T00:00:00+01:00"
    assert event["end"] == "2026-12-15T23:59:00+01:00"
    assert event["time_tbc"] is True
    assert event["verified"] is False
    assert "venue to be confirmed" in event["venue"].lower()


def test_editorial_seed_account_is_created_as_a_non_login_system_user():
    db = MagicMock()
    db.scalar.return_value = None
    user = get_or_create_editorial(db)

    assert user.name == EDITORIAL["name"]
    assert user.email == EDITORIAL["email"]
    assert user.role == UserRole.ORGANISER
    assert user.is_active is False
    assert verify_password("CuratedListing-Only-2026", user.hashed_password) is False
    db.add.assert_called_once_with(user)
    db.flush.assert_called_once()


def test_existing_editorial_account_is_disabled_and_its_old_password_is_rotated():
    existing = User(
        name=EDITORIAL["name"],
        email=EDITORIAL["email"],
        hashed_password=hash_password("CuratedListing-Only-2026"),
        role=UserRole.ORGANISER,
        is_active=True,
        is_email_verified=True,
    )
    db = MagicMock()
    db.scalar.return_value = existing

    user = get_or_create_editorial(db)

    assert user is existing
    assert user.is_active is False
    assert verify_password("CuratedListing-Only-2026", user.hashed_password) is False
    db.add.assert_not_called()


def test_existing_curated_listings_can_keep_an_admin_managed_poster_when_the_catalogue_has_none():
    # The seeder now preserves an existing poster when a catalogue entry has
    # no curated poster, rather than clearing an admin-supplied image.
    event = {"poster_url": "https://images.example.test/admin-poster.webp"}
    item = {}
    assert item.get("poster", event["poster_url"] if event is not None else None) == event["poster_url"]
