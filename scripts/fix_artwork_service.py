"""One-off repair of app/services/admin_service.py.

The artwork work left two problems behind:
  * a second ``moderate_event`` definition that actually stripped artwork,
  * missing imports (datetime, AppError, EventArtworkUpdate).

This rewrites only that region and leaves every other line untouched.
"""

from pathlib import Path

PATH = Path("app/services/admin_service.py")

text = PATH.read_text(encoding="utf-8")

if "\r\r\n" in text:
    newline = "\r\r\n"
elif "\r\n" in text:
    newline = "\r\n"
else:
    newline = "\n"

text = text.replace("\r\r\n", "\n").replace("\r\n", "\n")

# --- imports -------------------------------------------------------------
# The file uses one blank line between every source line, so each replacement
# keeps that spacing to avoid rewriting untouched lines.

exceptions_old = (
    "from app.core.exceptions import ConflictError, ForbiddenError, "
    "NotFoundError"
)
exceptions_new = (
    "from app.core.exceptions import (\n"
    "    AppError,\n"
    "    ConflictError,\n"
    "    ForbiddenError,\n"
    "    NotFoundError,\n"
    ")"
)
assert exceptions_old in text, "exceptions import not found"
text = text.replace(exceptions_old, exceptions_new, 1)

schemas_old = (
    "from app.schemas.admin import AdminUserUpdate, EventModeration, "
    "PlatformStats"
)
schemas_new = (
    "from app.schemas.admin import (\n"
    "    AdminUserUpdate,\n"
    "    EventArtworkUpdate,\n"
    "    EventModeration,\n"
    "    PlatformStats,\n"
    ")"
)
assert schemas_old in text, "schemas import not found"
text = text.replace(schemas_old, schemas_new, 1)

assert "from datetime import" not in text
sqlalchemy_line = "from sqlalchemy import func, or_, select"
assert sqlalchemy_line in text
text = text.replace(
    sqlalchemy_line,
    "from datetime import datetime, timezone\n\n" + sqlalchemy_line,
    1,
)

# --- artwork functions ---------------------------------------------------
start = text.index("def set_event_artwork(")
# The second ``def moderate_event(`` is the real one; the first is a copy of the
# artwork removal that would shadow it.
end = text.index("def moderate_event(", text.index("def moderate_event(") + 1)

artwork = '''def set_event_artwork(
    db: Session,
    event_id: int,
    data: bytes | None,
    content_type: str | None,
    update: EventArtworkUpdate,
    admin: User,
) -> Event:
    """Admin artwork upload, replacement, credit and verification.

    An administrator may upload artwork for any event, replace an existing
    artwork, attach or change its credit, mark it as official and record an
    art-verification decision. Fields absent from ``update`` are left alone, so
    the event's title, venue, dates, prices, registration links and any
    existing verification metadata are never rewritten by this endpoint.
    """
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    changed: dict[str, object] = {}

    poster_url = (update.poster_url or "").strip()

    if poster_url:
        event.poster_url = poster_url
        event.poster_public_id = None
        changed["poster_url"] = poster_url

    if update.poster_credit is not None:
        credit = update.poster_credit.strip()
        event.flyer_credit = credit or None
        changed["poster_credit"] = credit or None

    if update.flyer_is_official is not None:
        event.flyer_is_official = update.flyer_is_official
        changed["flyer_is_official"] = update.flyer_is_official

    if update.verification_status is not None:
        event.verification_status = update.verification_status
        event.last_verified_at = datetime.now(timezone.utc)
        changed["verification_status"] = update.verification_status

    if data is not None:
        stored = media_service.upload_image(
            data,
            content_type=content_type,
            kind="events",
            public_id=f"admin-event-{event_id}",
        )
        previous = event.poster_public_id
        event.poster_url = stored["url"][:512]
        event.poster_public_id = stored["public_id"][:255]
        changed["uploaded_artwork"] = True

        if previous and previous != event.poster_public_id:
            try:
                media_service.delete_image(previous)
            except AppError:
                pass

    record_admin_action(
        db,
        actor_id=admin.id,
        action="event.artwork.edited",
        target_type="event",
        target_id=event.id,
        details=changed,
    )

    db.commit()
    db.refresh(event)

    return event


def remove_event_artwork(
    db: Session,
    event_id: int,
    admin: User,
) -> Event:
    """Remove an event's artwork from the database and from storage.

    Only the artwork reference is cleared; the credit, official flag and
    verification state stay as they were so no verification label is lost.
    """
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update()
    )

    if event is None:
        raise NotFoundError("Event not found")

    if not event.poster_public_id and not event.poster_url:
        raise NotFoundError("This event has no artwork")

    previous = event.poster_public_id
    event.poster_url = None
    event.poster_public_id = None

    if previous:
        try:
            media_service.delete_image(previous)
        except AppError:
            pass

    record_admin_action(
        db,
        actor_id=admin.id,
        action="event.artwork.removed",
        target_type="event",
        target_id=event.id,
        details={},
    )

    db.commit()
    db.refresh(event)

    return event


'''

text = text[:start] + artwork + text[end:]

PATH.write_text(text.replace("\n", newline), encoding="utf-8")
print("admin_service.py repaired")
