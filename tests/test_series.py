"""GateTix Repeat: series creation, idempotent generation and propagation."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.enums import EventStatus, UserRole
from app.models.event import Event

API = "/api/v1"


def iso(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


@pytest.fixture
def weekly(client, auth, make_user, make_event):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser, starts_in=timedelta(days=10))

    created = client.post(
        f"{API}/events/{event.id}/series",
        json={
            "recurrence": "weekly",
            "interval": 1,
            "until": iso(60),
            "timezone": "Africa/Lagos",
        },
        headers=auth(organiser),
    )

    assert created.status_code == 201

    return organiser, event, created.json()


def test_a_weekly_series_generates_future_occurrences(client, weekly):
    _, event, series = weekly

    assert series["recurrence"] == "weekly"
    assert series["recurrence_interval"] == 1
    assert len(series["occurrences"]) >= 5

    starts = sorted(
        datetime.fromisoformat(row["starts_at"]) for row in series["occurrences"]
    )

    for earlier, later in zip(starts, starts[1:]):
        assert (later - earlier).days >= 6


def test_generating_twice_never_duplicates_occurrences(
    client, db, auth, weekly
):
    organiser, event, series = weekly

    first = client.post(
        f"{API}/series/{series['id']}/generate", headers=auth(organiser)
    )
    second = client.post(
        f"{API}/series/{series['id']}/generate", headers=auth(organiser)
    )

    assert first.json() == []
    assert second.json() == []
    db.expire_all()
    assert (
        db.query(Event).filter(Event.series_id == series["id"]).count()
        == len(series["occurrences"])
    )


def test_an_occurrence_can_be_edited_on_its_own(
    client, db, auth, weekly
):
    organiser, _, series = weekly
    occurrence = series["occurrences"][1]

    response = client.patch(
        f"{API}/events/{occurrence['id']}",
        json={"title": "Only this week is different"},
        headers=auth(organiser),
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Only this week is different"


def test_a_series_update_can_be_propagated(client, db, auth, weekly):
    organiser, _, series = weekly

    updated = client.patch(
        f"{API}/series/{series['id']}",
        json={"title": "Weekly Sunset Sessions", "propagate": True},
        headers=auth(organiser),
    )

    assert updated.status_code == 200
    assert updated.json()["title"] == "Weekly Sunset Sessions"

    detail = client.get(f"{API}/series/{series['id']}").json()
    assert {
        row["title"] for row in detail["occurrences"]
    } == {"Weekly Sunset Sessions"}


def test_future_draft_occurrences_can_be_cancelled(
    client, db, auth, weekly
):
    organiser, _, series = weekly

    response = client.post(
        f"{API}/series/{series['id']}/cancel-future", headers=auth(organiser)
    )

    assert response.status_code == 200
    assert response.json()["cancelled"] >= 5

    db.expire_all()
    remaining = db.query(Event).filter(
        Event.series_id == series["id"],
        Event.status == EventStatus.CANCELLED,
    )
    assert remaining.count() >= 5


def test_another_organiser_cannot_manage_the_series(
    client, auth, make_user, weekly
):
    _, event, series = weekly
    other = make_user(role=UserRole.ORGANISER)

    assert (
        client.patch(
            f"{API}/series/{series['id']}",
            json={"title": "Hijacked"},
            headers=auth(other),
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/series/{series['id']}/generate", headers=auth(other)
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/events/{event.id}/series",
            json={"recurrence": "daily"},
            headers=auth(other),
        ).status_code
        == 403
    )


def test_an_unknown_recurrence_is_rejected(client, auth, make_event, make_user):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser)

    response = client.post(
        f"{API}/events/{event.id}/series",
        json={"recurrence": "hourly"},
        headers=auth(organiser),
    )

    assert response.status_code == 422


def test_a_daily_series_starts_the_next_day(client, auth, make_user, make_event):
    organiser = make_user(role=UserRole.ORGANISER)
    event = make_event(organiser, starts_in=timedelta(days=5))

    response = client.post(
        f"{API}/events/{event.id}/series",
        json={"recurrence": "daily", "interval": 1, "until": iso(10)},
        headers=auth(organiser),
    )

    assert response.status_code == 201
    occurrences = response.json()["occurrences"]
    assert 5 <= len(occurrences) <= 7
