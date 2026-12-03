"""GateTix Repeat: recurring event series and their occurrences.

Occurrences are generated in the series' own time zone and stored in UTC, so a
weekly 19:00 event stays at 19:00 local time across a daylight-saving change.

Each occurrence carries a unique ``occurrence_key``, so generating the same
schedule twice can never create a duplicate event. Occurrences start as drafts:
the organiser decides which ones to publish.
"""

import calendar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.models.enums import EventStatus
from app.models.event import Event
from app.models.growth import EventSeries, SeriesEvent
from app.models.user import User
from app.schemas.series import SeriesCreate, SeriesUpdate
from app.services.audit_service import log_event_action
from app.services.event_service import EDITABLE_STATUSES


FREQUENCIES = {"none", "daily", "weekly", "monthly"}
GENERATION_LIMIT = 60
MAX_STEPS = 5000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo((name or "Africa/Lagos").strip())
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise BadRequestError(f"Unknown time zone: {name}") from None


def _add_months(moment: datetime, months: int) -> datetime:
    """Add whole months, keeping the day of month where it exists."""
    index = moment.month - 1 + months
    year = moment.year + index // 12
    month = index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])

    return moment.replace(year=year, month=month, day=day)


def _step(moment: datetime, recurrence: str, interval: int) -> datetime:
    if recurrence == "daily":
        return moment + timedelta(days=interval)

    if recurrence == "weekly":
        return moment + timedelta(weeks=interval)

    if recurrence == "monthly":
        return _add_months(moment, interval)

    raise BadRequestError("This series does not repeat")


def occurrence_key(series_id: int, starts_at: datetime) -> str:
    """Return the stable, unique key of one occurrence."""
    moment = _ensure_utc(starts_at) or starts_at

    return f"series:{series_id}:{moment.isoformat()}"[:80]


def _owned_series(db: Session, series_id: int, organiser: User) -> EventSeries:
    series = db.scalar(
        select(EventSeries)
        .where(EventSeries.id == series_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if series is None:
        raise NotFoundError("Series not found")

    if series.organiser_id != organiser.id:
        raise ForbiddenError("You can only manage your own series")

    return series


def create_series(
    db: Session,
    event: Event,
    organiser: User,
    data: SeriesCreate,
) -> EventSeries:
    """Create a recurring series with the event as its first occurrence."""
    if event.organiser_id != organiser.id:
        raise ForbiddenError("You can only repeat your own events")

    if event.status not in EDITABLE_STATUSES:
        raise ConflictError(f"A {event.status} event cannot be repeated")

    if event.series_id is not None:
        raise ConflictError("This event is already part of a series")

    zone = _zone(data.timezone)

    series = EventSeries(
        organiser_id=organiser.id,
        title=event.title,
        description=event.description,
        is_public=True,
        timezone=zone.key,
        recurrence=data.recurrence,
        recurrence_interval=data.interval,
        recurrence_until=_ensure_utc(data.until),
    )
    db.add(series)
    db.flush()

    event.series_id = series.id
    event.occurrence_key = occurrence_key(series.id, event.starts_at)

    db.add(SeriesEvent(series_id=series.id, event_id=event.id))
    db.flush()

    if series.recurrence != "none":
        _generate(
            db,
            series,
            template=event,
            first_start=event.starts_at,
            limit=GENERATION_LIMIT,
        )

    log_event_action(
        db,
        event_id=event.id,
        actor_id=organiser.id,
        action="series.created",
        details={
            "series_id": series.id,
            "recurrence": series.recurrence,
            "interval": series.recurrence_interval,
        },
    )

    db.commit()
    db.refresh(series)

    return series


def generate_occurrences(
    db: Session,
    series_id: int,
    organiser: User,
    limit: int = GENERATION_LIMIT,
) -> list[Event]:
    """Generate any missing future occurrences. Safe to run repeatedly."""
    series = _owned_series(db, series_id, organiser)

    if series.recurrence == "none":
        raise BadRequestError("This series does not repeat")

    created = _generate(db, series, limit=min(max(limit, 1), GENERATION_LIMIT))

    db.commit()

    return created


def _generate(
    db: Session,
    series: EventSeries,
    *,
    template: Event | None = None,
    first_start: datetime | None = None,
    limit: int = GENERATION_LIMIT,
) -> list[Event]:
    """Create missing occurrences after the last known one."""
    occurrences = db.scalars(
        select(Event)
        .where(Event.series_id == series.id)
        .order_by(Event.starts_at)
    ).all()

    if template is None:
        if not occurrences:
            raise ConflictError("This series has no events")

        template = occurrences[0]

    last_start = first_start or max(
        (occurrence.starts_at for occurrence in occurrences),
        default=template.starts_at,
    )
    last_start = _ensure_utc(last_start) or last_start

    duration = template.ends_at - template.starts_at
    zone = _zone(series.timezone)
    until = _ensure_utc(series.recurrence_until)
    now = _now()
    interval = max(1, series.recurrence_interval)

    existing_keys = set(
        db.scalars(
            select(Event.occurrence_key).where(
                Event.series_id == series.id,
                Event.occurrence_key.is_not(None),
            )
        ).all()
    )

    local = last_start.astimezone(zone)
    created: list[Event] = []
    steps = 0

    while len(created) < limit and steps < MAX_STEPS:
        steps += 1
        local = _step(local, series.recurrence, interval)
        candidate = local.astimezone(timezone.utc)

        if until is not None and candidate > until:
            break

        if candidate <= now:
            continue

        key = occurrence_key(series.id, candidate)

        if key in existing_keys:
            continue

        occurrence = Event(
            organiser_id=series.organiser_id,
            title=template.title,
            description=template.description,
            venue=template.venue,
            city=template.city,
            category=template.category,
            currency=template.currency,
            starts_at=candidate,
            ends_at=candidate + duration,
            status=EventStatus.DRAFT,
            visibility=template.visibility,
            series_id=series.id,
            occurrence_key=key,
        )

        db.add(occurrence)
        db.flush()

        db.add(SeriesEvent(series_id=series.id, event_id=occurrence.id))
        existing_keys.add(key)
        created.append(occurrence)

    return created


def get_series(db: Session, series_id: int, viewer: User | None) -> EventSeries:
    """Return a public series, or the owner's own series."""
    series = db.get(EventSeries, series_id)

    if series is None:
        raise NotFoundError("Series not found")

    if not series.is_public and (viewer is None or viewer.id != series.organiser_id):
        raise NotFoundError("Series not found")

    return series


def list_my_series(db: Session, organiser: User) -> list[EventSeries]:
    """List the organiser's own series, newest first."""
    return list(
        db.scalars(
            select(EventSeries)
            .where(EventSeries.organiser_id == organiser.id)
            .order_by(EventSeries.id.desc())
        ).all()
    )


def series_occurrences(db: Session, series: EventSeries) -> list[Event]:
    """Return every occurrence of a series, soonest first."""
    return list(
        db.scalars(
            select(Event)
            .where(Event.series_id == series.id)
            .order_by(Event.starts_at, Event.id)
        ).all()
    )


def update_series(
    db: Session,
    series_id: int,
    organiser: User,
    data: SeriesUpdate,
) -> EventSeries:
    """Update a series, optionally propagating changes to future occurrences."""
    series = _owned_series(db, series_id, organiser)

    updates = data.model_dump(
        exclude_unset=True,
        exclude={"propagate"},
    )
    updates = {
        field: value
        for field, value in updates.items()
        if value is not None
    }

    if not updates:
        raise BadRequestError("No changes provided")

    if "recurrence" in updates and updates["recurrence"] not in FREQUENCIES:
        raise BadRequestError("Unsupported recurrence")

    if "interval" in updates and updates["interval"] < 1:
        raise BadRequestError("The interval must be at least 1")

    if "timezone" in updates:
        updates["timezone"] = _zone(updates["timezone"]).key

    if "until" in updates:
        updates["recurrence_until"] = _ensure_utc(updates.pop("until"))

    for field, value in updates.items():
        setattr(series, field, value)

    if data.propagate:
        future = db.scalars(
            select(Event).where(
                Event.series_id == series.id,
                Event.starts_at > _now(),
                Event.status.in_([EventStatus.DRAFT, EventStatus.PUBLISHED]),
            )
        ).all()

        for occurrence in future:
            if "title" in updates:
                occurrence.title = series.title
            if "description" in updates:
                occurrence.description = series.description

    db.commit()
    db.refresh(series)

    return series


def cancel_future_occurrences(
    db: Session,
    series_id: int,
    organiser: User,
) -> int:
    """Cancel future draft occurrences, leaving published ones untouched."""
    series = _owned_series(db, series_id, organiser)

    occurrences = db.scalars(
        select(Event)
        .where(
            Event.series_id == series.id,
            Event.starts_at > _now(),
            Event.status == EventStatus.DRAFT,
        )
        .with_for_update()
    ).all()

    for occurrence in occurrences:
        occurrence.status = EventStatus.CANCELLED

        log_event_action(
            db,
            event_id=occurrence.id,
            actor_id=organiser.id,
            action="series.occurrence.cancelled",
            details={"series_id": series.id},
        )

    db.commit()

    return len(occurrences)
