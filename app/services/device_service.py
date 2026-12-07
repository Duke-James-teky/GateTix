"""Check-in devices and offline scan synchronisation.

A device is registered by an organiser (or an event manager). The raw device
key is returned exactly once; only its SHA-256 hash is stored, so a leaked
database row cannot be used to check tickets in.

Offline scans are uploaded in batches. Each scan is matched with a ticket and
applied with a conditional update, so an upload can never overwrite a
check-in that already happened at the gate. A repeated scan is recorded as a
conflict instead.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.models.enums import EventStatus, TicketStatus
from app.models.event import Event
from app.models.growth import CheckinDevice, OfflineScan
from app.models.order import Order
from app.models.payments import RefundRequest
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.device import DeviceCreate, OfflineSyncRequest
from app.services.checkin_service import _checkin_window
from app.utils.pagination import PageParams, paginate


logger = logging.getLogger(__name__)

DEVICE_KEY_PREFIX = "gtx_dev_"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_device_key(device_key: str) -> str:
    """Hash a device key before storing or looking it up."""
    return hashlib.sha256(device_key.encode("utf-8")).hexdigest()


def hash_ticket_code(code: str) -> str:
    """Hash a scanned ticket code for the offline scan log."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def register_device(
    db: Session,
    event: Event,
    actor: User,
    data: DeviceCreate,
) -> tuple[CheckinDevice, str]:
    """Register a check-in device and return the raw key exactly once."""
    device_key = DEVICE_KEY_PREFIX + secrets.token_urlsafe(32)

    device = CheckinDevice(
        event_id=event.id,
        user_id=actor.id,
        device_key_hash=hash_device_key(device_key),
        label=data.label,
    )
    db.add(device)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This check-in device is already registered") from None

    db.refresh(device)

    return device, device_key


def list_devices(db: Session, event: Event) -> list[CheckinDevice]:
    """List the check-in devices of an event, newest first."""
    return list(
        db.scalars(
            select(CheckinDevice)
            .where(CheckinDevice.event_id == event.id)
            .order_by(CheckinDevice.id.desc())
        ).all()
    )


def revoke_device(db: Session, event: Event, device_id: int) -> CheckinDevice:
    """Revoke a device so its key stops working immediately."""
    device = db.scalar(
        select(CheckinDevice)
        .where(
            CheckinDevice.id == device_id,
            CheckinDevice.event_id == event.id,
        )
        .with_for_update()
    )

    if device is None:
        raise NotFoundError("Check-in device not found")

    if not device.is_active:
        raise ConflictError("This check-in device has already been revoked")

    device.is_active = False
    db.commit()
    db.refresh(device)

    return device


def authorized_device(
    db: Session,
    event_id: int,
    device_key: str,
) -> CheckinDevice:
    """Return the active device behind a key, or refuse the request."""
    if not device_key:
        raise UnauthorizedError("A check-in device key is required")

    device = db.scalar(
        select(CheckinDevice).where(
            CheckinDevice.event_id == event_id,
            CheckinDevice.device_key_hash == hash_device_key(device_key),
            CheckinDevice.is_active.is_(True),
        )
    )

    if device is None:
        raise UnauthorizedError("This check-in device is not authorised")

    return device


def sync_offline_scans(
    db: Session,
    event: Event,
    actor: User,
    data: OfflineSyncRequest,
) -> dict:
    """Apply a batch of offline scans, never overriding a confirmed check-in."""
    device = authorized_device(db, event.id, data.device_key)

    if device.user_id != actor.id:
        raise ForbiddenError("This check-in device belongs to another user")

    # Match online check-in: unpublishing hides the event from new buyers but
    # does not invalidate existing passes. Suspended/cancelled events are blocked.
    if event.status not in (EventStatus.PUBLISHED, EventStatus.DRAFT):
        raise ConflictError(
            "Offline check-in is unavailable for suspended or cancelled events"
        )

    limit = max(1, get_settings().offline_scan_batch_limit)
    if len(data.scans) > limit:
        raise BadRequestError(
            f"This device can sync at most {limit} scans per batch"
        )

    scans = data.scans
    now = _now()
    opens_at, closes_at = _checkin_window(event)

    summary = {
        "total": len(scans),
        "accepted": 0,
        "duplicate": 0,
        "invalid": 0,
        "conflict": 0,
        "already_synced": 0,
    }

    for item in scans:
        code_hash = hash_ticket_code(item.code)

        scan_id = db.scalar(
            pg_insert(OfflineScan)
            .values(
                device_id=device.id,
                ticket_code_hash=code_hash,
                client_scan_id=item.client_scan_id,
                result="invalid",
                scanned_at=item.scanned_at,
            )
            .on_conflict_do_nothing(
                index_elements=["device_id", "client_scan_id"]
            )
            .returning(OfflineScan.id)
        )

        if scan_id is None:
            # This scan was already uploaded in an earlier batch.
            summary["already_synced"] += 1
            continue

        # Lock the order row shared with the refund service. This prevents
        # an offline scan from racing a refund request between eligibility
        # checks and the atomic ticket update.
        ticket = db.scalar(
            select(Ticket)
            .join(Order, Ticket.order_id == Order.id)
            .where(
                Ticket.code == item.code,
                Order.event_id == event.id,
            )
            .with_for_update(of=Order)
        )

        result = "invalid"
        ticket_id = None

        # The device timestamp must be inside the event check-in window and
        # cannot be materially ahead of server time. Offline sync necessarily
        # trusts the registered device's clock within this bounded window.
        scanned_at = item.scanned_at.astimezone(timezone.utc)
        timestamp_is_valid = (
            opens_at <= scanned_at <= closes_at
            and scanned_at <= now + timedelta(minutes=5)
        )

        if ticket is not None and timestamp_is_valid:
            ticket_id = ticket.id
            refund_pending = db.scalar(
                select(RefundRequest.id)
                .where(
                    RefundRequest.order_id == ticket.order_id,
                    RefundRequest.status.in_(("pending", "approved", "processing")),
                )
                .limit(1)
            )

            if refund_pending is not None:
                result = "conflict"
            else:
                claimed = db.scalar(
                    update(Ticket)
                    .where(
                        Ticket.id == ticket.id,
                        Ticket.status == TicketStatus.VALID,
                    )
                    .values(
                        status=TicketStatus.USED,
                        checked_in_at=item.scanned_at,
                    )
                    .returning(Ticket.id)
                    .execution_options(synchronize_session=False)
                )

                result = "accepted" if claimed is not None else "conflict"

        db.execute(
            update(OfflineScan)
            .where(OfflineScan.id == scan_id)
            .values(result=result, ticket_id=ticket_id, synced_at=now)
        )

        summary[result] += 1

    device.last_synced_at = now
    db.commit()

    if summary["conflict"] or summary["duplicate"]:
        logger.info(
            "Offline sync for event %s: %s conflict(s), %s duplicate(s)",
            event.id,
            summary["conflict"],
            summary["duplicate"],
        )

    return summary


def list_offline_scans(
    db: Session,
    event: Event,
    params: PageParams,
) -> dict:
    """List the scans uploaded for an event's devices, newest first."""
    query = (
        select(OfflineScan)
        .join(CheckinDevice, OfflineScan.device_id == CheckinDevice.id)
        .where(CheckinDevice.event_id == event.id)
        .order_by(OfflineScan.id.desc())
    )

    return paginate(db, query, params)
