
"""Growth, event operations, community and offline check-in domain models."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.enums import ApplicationStatus, enum_column_type
from app.database.base import Base


class EventTeamMember(Base):
    __tablename__ = "event_team_members"
    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_event_team_member"),
        CheckConstraint(
            "role IN ('manager','checkin','finance','marketing','support')",
            name="ck_event_team_role",
        ),
        CheckConstraint(
            "status IN ('pending','accepted','rejected')",
            name="ck_event_team_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(
        String(20), default="checkin", server_default="checkin"
    )
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    invited_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PromoterProfile(Base):
    __tablename__ = "promoter_profiles"
    __table_args__ = (
        Index(
            "one_pending_promoter_application_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[ApplicationStatus] = mapped_column(
        enum_column_type(ApplicationStatus, "promoter_application_status"),
        default=ApplicationStatus.PENDING,
        server_default=ApplicationStatus.PENDING.value,
        index=True,
    )
    reviewed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PromoterLink(Base):
    __tablename__ = "promoter_links"
    __table_args__ = (
        UniqueConstraint("event_id", "code", name="uq_promoter_event_code"),
        CheckConstraint(
            "commission_bps >= 0 AND commission_bps <= 10000",
            name="ck_promoter_commission_bps",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    promoter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(40))
    commission_bps: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PromoterAttribution(Base):
    __tablename__ = "promoter_attributions"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_promoter_attribution_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    promoter_link_id: Mapped[int] = mapped_column(
        ForeignKey("promoter_links.id"), index=True
    )
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    attributed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CommissionLedger(Base):
    __tablename__ = "commission_ledger"
    __table_args__ = (
        CheckConstraint(
            "amount_minor >= 0",
            name="ck_commission_amount_nonnegative",
        ),
        CheckConstraint(
            "length(currency) = 3",
            name="ck_commission_currency_length",
        ),
        CheckConstraint(
            "commission_bps >= 0 AND commission_bps <= 10000",
            name="ck_commission_ledger_bps",
        ),
        CheckConstraint(
            "status IN ('pending','approved','paid','reversed')",
            name="ck_commission_status",
        ),
        UniqueConstraint("order_id", name="uq_commission_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    promoter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        index=True,
    )

    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"),
        index=True,
    )

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE")
    )

    amount_minor: Mapped[int] = mapped_column(BigInteger)

    currency: Mapped[str] = mapped_column(
        String(3),
        default="NGN",
        server_default="NGN",
        nullable=False,
    )

    # Snapshot of the rate used when the sale was confirmed.
    commission_bps: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        index=True,
    )

    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

class WaitlistEntry(Base):
    __tablename__ = "waitlist_entries"
    __table_args__ = (
        UniqueConstraint(
            "event_id", "tier_id", "user_id", name="uq_waitlist_user_tier"
        ),
        CheckConstraint(
            "status IN ('waiting','offered','claimed','expired','cancelled')",
            name="ck_waitlist_status",
        ),
        Index(
            "ix_waitlist_queue",
            "event_id",
            "tier_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    tier_id: Mapped[int] = mapped_column(
        ForeignKey("ticket_tiers.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[str] = mapped_column(
        String(20), default="waiting", server_default="waiting"
    )
    offered_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EventSeries(Base):
    __tablename__ = "event_series"

    id: Mapped[int] = mapped_column(primary_key=True)
    organiser_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(180))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_public: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )

    # Optional banner shown on the community or series page.
    image_url: Mapped[str | None] = mapped_column(String(512))
    image_public_id: Mapped[str | None] = mapped_column(String(255))

    # Recurrence schedule. Occurrence times are stored in UTC but generated
    # in this time zone, so a local evening event stays in the evening.
    timezone: Mapped[str] = mapped_column(
        String(64), default="Africa/Lagos", server_default="Africa/Lagos"
    )
    recurrence: Mapped[str] = mapped_column(
        String(10), default="none", server_default="none"
    )
    recurrence_interval: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1"
    )
    recurrence_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SeriesEvent(Base):
    __tablename__ = "series_events"
    __table_args__ = (
        UniqueConstraint("series_id", "event_id", name="uq_series_event"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    series_id: Mapped[int] = mapped_column(
        ForeignKey("event_series.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )


class OrganiserFollow(Base):
    __tablename__ = "organiser_follows"
    __table_args__ = (
        UniqueConstraint(
            "follower_id", "organiser_id", name="uq_organiser_follow"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    follower_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    organiser_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CommunityAnnouncement(Base):
    __tablename__ = "community_announcements"

    id: Mapped[int] = mapped_column(primary_key=True)
    organiser_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("event_series.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(180))
    body: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EventInvitation(Base):
    __tablename__ = "event_invitations"
    __table_args__ = (
        UniqueConstraint("event_id", "invitee_id", name="uq_event_invitee"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    inviter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    invitee_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EventAuditLog(Base):
    __tablename__ = "event_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    details: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CheckinDevice(Base):
    __tablename__ = "checkin_devices"
    __table_args__ = (
        UniqueConstraint(
            "event_id", "device_key_hash", name="uq_event_device_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    device_key_hash: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(
        String(100), default="Check-in device", server_default="Check-in device"
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OfflineScan(Base):
    __tablename__ = "offline_scans"
    __table_args__ = (
        UniqueConstraint(
            "device_id", "client_scan_id", name="uq_device_client_scan"
        ),
        CheckConstraint(
            "result IN ('accepted','duplicate','invalid','conflict')",
            name="ck_offline_scan_result",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(
        ForeignKey("checkin_devices.id", ondelete="CASCADE"), index=True
    )
    # Set once the scan has been matched with a ticket on the server.
    ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL"), index=True
    )
    ticket_code_hash: Mapped[str] = mapped_column(String(128), index=True)
    client_scan_id: Mapped[str] = mapped_column(String(80))
    result: Mapped[str] = mapped_column(
        String(20), default="accepted", server_default="accepted"
    )
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Null until the device's scans have been uploaded and resolved.
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommunityMembership(Base):
    """A user's active or invited membership of a community."""

    __tablename__ = "community_memberships"
    __table_args__ = (
        UniqueConstraint(
            "community_id", "user_id", name="uq_community_member"
        ),
        CheckConstraint(
            "role IN ('admin','member')", name="ck_community_member_role"
        ),
        CheckConstraint(
            "status IN ('active','invited','removed')",
            name="ck_community_member_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    community_id: Mapped[int] = mapped_column(
        ForeignKey("event_series.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(
        String(20), default="member", server_default="member"
    )
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active", index=True
    )
    invited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AdminAuditLog(Base):
    """An important action taken by an administrator, kept for review."""

    __tablename__ = "admin_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class UserNotification(Base):
    __tablename__ = "user_notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    notification_type: Mapped[str] = mapped_column(String(50), index=True)
    title: Mapped[str] = mapped_column(String(180))
    body: Mapped[str] = mapped_column(Text)
    resource_type: Mapped[str | None] = mapped_column(String(40))
    resource_id: Mapped[int | None] = mapped_column(Integer)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )



class EventAnnouncement(Base):
    """An organiser-authored update sent to an event's confirmed registrants."""

    __tablename__ = "event_announcements"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    organiser_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text)
    recipient_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    email_recipient_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
