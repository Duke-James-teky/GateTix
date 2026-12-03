"""Deliver transactional emails only after the database transaction commits.

Services add the database rows that matter (notifications, orders, tickets) and
queue the matching email here. The queue is attached to the SQLAlchemy
``Session`` and flushed by the ``after_commit`` event, so a failed email can
never roll back or corrupt a successful database write, and a rolled-back
transaction never sends an email at all.
"""

import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.services import email_service


logger = logging.getLogger(__name__)

PENDING_KEY = "gatetix_pending_emails"


def queue_email(
    session: Session,
    *,
    recipient: str,
    subject: str,
    body: str,
) -> None:
    """Queue an email for the commit that this session is about to make."""
    if not recipient:
        return

    session.info.setdefault(PENDING_KEY, []).append((recipient, subject, body))


def pending_emails(session: Session) -> list[tuple[str, str, str]]:
    """Return the emails still waiting for this session's commit."""
    return list(session.info.get(PENDING_KEY, ()))


def discard_pending_emails(session: Session) -> None:
    """Throw away queued emails, for example after a rollback."""
    session.info.pop(PENDING_KEY, None)


def deliver_pending_emails(session: Session) -> int:
    """Send queued emails now and return how many were attempted."""
    queued = session.info.pop(PENDING_KEY, [])
    delivered = 0

    for recipient, subject, body in queued:
        delivered += 1
        try:
            email_service.send_email(
                recipient=recipient,
                subject=subject,
                body=body,
            )
        except Exception:
            # An email failure must never undo a committed business change.
            logger.exception(
                "Email delivery failed for a committed transaction (%s)",
                subject,
            )

    return delivered


@event.listens_for(Session, "after_commit")
def _send_after_commit(session: Session) -> None:
    deliver_pending_emails(session)


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    discard_pending_emails(session)


@event.listens_for(Session, "after_soft_rollback")
def _drop_after_soft_rollback(session: Session, previous_transaction) -> None:
    discard_pending_emails(session)
