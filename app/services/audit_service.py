
import json

from sqlalchemy.orm import Session

from app.models.growth import AdminAuditLog, EventAuditLog


def record_admin_action(
    db: Session,
    *,
    actor_id: int,
    action: str,
    target_type: str,
    target_id: int | None = None,
    details: dict | None = None,
) -> AdminAuditLog:
    """Record an important administrator action for later review."""

    audit_log = AdminAuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=json.dumps(details or {}),
    )

    db.add(audit_log)
    db.flush()

    return audit_log


def log_event_action(
    db: Session,
    *,
    event_id: int,
    actor_id: int,
    action: str,
    details: dict | None = None,
) -> EventAuditLog:
    """Record an important action performed on an event."""

    audit_log = EventAuditLog(
        event_id=event_id,
        actor_id=actor_id,
        action=action,
        details=json.dumps(details or {}),
    )

    db.add(audit_log)
    db.flush()

    return audit_log
