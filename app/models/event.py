
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.enums import EventStatus, enum_column_type

if TYPE_CHECKING:
    from app.models.ticket_tier import TicketTier
    from app.models.growth import EventSeries


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint(
            "ends_at > starts_at",
            name="ck_event_ends_after_starts",
        ),
        CheckConstraint(
            "length(currency) = 3",
            name="ck_event_currency_length",
        ),
        CheckConstraint(
            "visibility IN ('public','unlisted')",
            name="ck_event_visibility",
        ),
        # One occurrence key per recurring occurrence, so generating a
        # schedule twice can never create a duplicate event.
        Index(
            "uq_events_occurrence_key",
            "occurrence_key",
            unique=True,
        ),
        # Keep SQLAlchemy metadata aligned with the existing Alembic index.
        Index("ix_events_is_external", "is_external"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organiser_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    venue: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100), index=True)
    category: Mapped[str] = mapped_column(String(50), index=True)
    event_type: Mapped[str] = mapped_column(
        String(40), default="other", server_default="other", nullable=False
    )
    subcategory: Mapped[str | None] = mapped_column(String(80))
    short_description: Mapped[str | None] = mapped_column(String(280))
    contact_name: Mapped[str | None] = mapped_column(String(100))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    highlights: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    instructions: Mapped[str | None] = mapped_column(Text)
    gallery_urls: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    gallery_public_ids: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    registration_fields: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )

    # Original currency selected by the event organiser.
    # Ticket tiers will inherit this currency.
    currency: Mapped[str] = mapped_column(
        String(3),
        default="NGN",
        server_default="NGN",
        nullable=False,
    )

    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
    )
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    status: Mapped[EventStatus] = mapped_column(
        enum_column_type(EventStatus, "event_status"),
        default=EventStatus.DRAFT,
        server_default=EventStatus.DRAFT.value,
        index=True,
    )

    # Public events appear in the browse list. Unlisted events are only
    # reachable through a direct link.
    visibility: Mapped[str] = mapped_column(
        String(20), default="public", server_default="public"
    )

    # Media uploaded through Cloudinary.
    poster_url: Mapped[str | None] = mapped_column(String(512))
    poster_public_id: Mapped[str | None] = mapped_column(String(255))

    # State/format metadata and curated external listings. External listings
    # point at the organiser's own registration page and never issue GateTix
    # tickets.
    state: Mapped[str | None] = mapped_column(String(100))
    event_format: Mapped[str] = mapped_column(
        String(20), default="physical", server_default="physical", nullable=False
    )
    is_external: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    external_url: Mapped[str | None] = mapped_column(String(512))
    source_name: Mapped[str | None] = mapped_column(String(120))
    source_url: Mapped[str | None] = mapped_column(String(512))
    flyer_is_official: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    flyer_credit: Mapped[str | None] = mapped_column(String(255))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_status: Mapped[str] = mapped_column(
        String(30), default="verified", server_default="verified", nullable=False
    )
    # Curated listings often publish a price without GateTix ticket tiers, and
    # some publish a date before a start time. These notes keep the public page
    # honest without inventing a tier or a time.
    price_note: Mapped[str | None] = mapped_column(String(120))
    time_tbc: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )

    # Recurring-event linkage (GateTix Repeat).
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("event_series.id", ondelete="SET NULL"), index=True
    )
    occurrence_key: Mapped[str | None] = mapped_column(String(80))

    tiers: Mapped[list["TicketTier"]] = relationship(
        order_by="TicketTier.id"
    )
