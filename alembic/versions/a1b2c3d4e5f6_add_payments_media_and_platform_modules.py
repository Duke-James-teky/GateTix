"""Payment, media and platform-module tables.

Revision ID: a1b2c3d4e5f6
Revises: e3f4a5b6c7d8

This migration only adds things: it never drops or rewrites an existing table,
so the records already in the database stay exactly as they are.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---------------------------------------------------------------
    # Profile and poster media
    # ---------------------------------------------------------------
    op.add_column("users", sa.Column("avatar_url", sa.String(length=512), nullable=True))
    op.add_column(
        "users", sa.Column("avatar_public_id", sa.String(length=255), nullable=True)
    )

    op.add_column(
        "events", sa.Column("poster_url", sa.String(length=512), nullable=True)
    )
    op.add_column(
        "events", sa.Column("poster_public_id", sa.String(length=255), nullable=True)
    )

    # ---------------------------------------------------------------
    # Event visibility and recurring-event linkage
    # ---------------------------------------------------------------
    op.add_column(
        "events",
        sa.Column(
            "visibility",
            sa.String(length=20),
            server_default="public",
            nullable=False,
        ),
    )
    op.add_column("events", sa.Column("series_id", sa.Integer(), nullable=True))
    op.add_column(
        "events", sa.Column("occurrence_key", sa.String(length=80), nullable=True)
    )

    op.create_check_constraint(
        "ck_event_visibility",
        "events",
        "visibility IN ('public','unlisted')",
    )
    op.create_foreign_key(
        "fk_events_series_id",
        "events",
        "event_series",
        ["series_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_events_series_id", "events", ["series_id"], unique=False)
    op.create_index(
        "uq_events_occurrence_key",
        "events",
        ["occurrence_key"],
        unique=True,
    )

    # ---------------------------------------------------------------
    # Series (community) images and repeat schedule
    # ---------------------------------------------------------------
    op.add_column(
        "event_series",
        sa.Column("image_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "event_series",
        sa.Column("image_public_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "event_series",
        sa.Column(
            "timezone",
            sa.String(length=64),
            server_default="Africa/Lagos",
            nullable=False,
        ),
    )
    op.add_column(
        "event_series",
        sa.Column(
            "recurrence",
            sa.String(length=10),
            server_default="none",
            nullable=False,
        ),
    )
    op.add_column(
        "event_series",
        sa.Column(
            "recurrence_interval",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.add_column(
        "event_series",
        sa.Column("recurrence_until", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_check_constraint(
        "ck_event_series_recurrence",
        "event_series",
        "recurrence IN ('none','daily','weekly','monthly')",
    )
    op.create_check_constraint(
        "ck_event_series_interval",
        "event_series",
        "recurrence_interval >= 1",
    )

    # ---------------------------------------------------------------
    # Ticket tier activation, order payment time
    # ---------------------------------------------------------------
    op.add_column(
        "ticket_tiers",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )
    op.add_column(
        "orders", sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True)
    )

    # ---------------------------------------------------------------
    # Offline scans: resolved ticket and un-synced rows
    # ---------------------------------------------------------------
    op.add_column("offline_scans", sa.Column("ticket_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_offline_scans_ticket",
        "offline_scans",
        "tickets",
        ["ticket_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_offline_scans_ticket_id", "offline_scans", ["ticket_id"], unique=False
    )
    op.alter_column(
        "offline_scans",
        "synced_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=None,
        nullable=True,
    )

    # ---------------------------------------------------------------
    # Payments
    # ---------------------------------------------------------------
    op.create_table(
        "payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column(
            "provider", sa.String(length=20), server_default="paystack", nullable=False
        ),
        sa.Column("reference", sa.String(length=80), nullable=False),
        sa.Column("access_code", sa.String(length=80), nullable=True),
        sa.Column("authorization_url", sa.String(length=512), nullable=True),
        sa.Column(
            "status", sa.String(length=20), server_default="pending", nullable=False
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=True),
        sa.Column("gateway_response", sa.String(length=255), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_minor > 0", name="ck_payment_amount_positive"),
        sa.CheckConstraint("length(currency) = 3", name="ck_payment_currency_length"),
        sa.CheckConstraint(
            "status IN ('pending','successful','failed','abandoned')",
            name="ck_payment_status",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference", name="uq_payment_reference"),
    )
    op.create_index("ix_payments_order_id", "payments", ["order_id"], unique=False)
    op.create_index("ix_payments_status", "payments", ["status"], unique=False)
    op.create_index(
        "uq_payment_live_order",
        "payments",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending','successful')"),
    )

    # ---------------------------------------------------------------
    # Refund requests
    # ---------------------------------------------------------------
    op.create_table(
        "refund_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("payment_id", sa.Integer(), nullable=True),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default="pending", nullable=False
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("provider_reference", sa.String(length=80), nullable=True),
        sa.Column("provider_status", sa.String(length=40), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_minor >= 0", name="ck_refund_request_amount"),
        sa.CheckConstraint(
            "length(currency) = 3", name="ck_refund_request_currency_length"
        ),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','processing','successful','failed')",
            name="ck_refund_request_status",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_refund_requests_order_id", "refund_requests", ["order_id"], unique=False
    )
    op.create_index(
        "ix_refund_requests_status", "refund_requests", ["status"], unique=False
    )
    op.create_index(
        "ix_refund_requests_requested_by",
        "refund_requests",
        ["requested_by"],
        unique=False,
    )
    op.create_index(
        "uq_refund_request_open_order",
        "refund_requests",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending','approved','processing')"),
    )

    # ---------------------------------------------------------------
    # Payment webhook idempotency
    # ---------------------------------------------------------------
    op.create_table(
        "payment_webhook_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "provider", sa.String(length=20), server_default="paystack", nullable=False
        ),
        sa.Column("external_event_id", sa.String(length=120), nullable=False),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=True),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider", "external_event_id", name="uq_payment_webhook_event"
        ),
    )

    # ---------------------------------------------------------------
    # Community membership
    # ---------------------------------------------------------------
    op.create_table(
        "community_memberships",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("community_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "role", sa.String(length=20), server_default="member", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=20), server_default="active", nullable=False
        ),
        sa.Column("invited_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('admin','member')", name="ck_community_member_role"
        ),
        sa.CheckConstraint(
            "status IN ('active','invited','removed')",
            name="ck_community_member_status",
        ),
        sa.ForeignKeyConstraint(
            ["community_id"], ["event_series.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "user_id", name="uq_community_member"),
    )
    op.create_index(
        "ix_community_memberships_community_id",
        "community_memberships",
        ["community_id"],
        unique=False,
    )
    op.create_index(
        "ix_community_memberships_user_id",
        "community_memberships",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_community_memberships_status",
        "community_memberships",
        ["status"],
        unique=False,
    )

    # ---------------------------------------------------------------
    # Administrative audit trail
    # ---------------------------------------------------------------
    op.create_table(
        "admin_audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("target_type", sa.String(length=40), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("details", sa.Text(), server_default="{}", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_admin_audit_logs_actor_id", "admin_audit_logs", ["actor_id"], unique=False
    )
    op.create_index(
        "ix_admin_audit_logs_action", "admin_audit_logs", ["action"], unique=False
    )
    op.create_index(
        "ix_admin_audit_logs_created_at",
        "admin_audit_logs",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_admin_audit_logs_created_at", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_action", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_actor_id", table_name="admin_audit_logs")
    op.drop_table("admin_audit_logs")

    op.drop_index(
        "ix_community_memberships_status", table_name="community_memberships"
    )
    op.drop_index(
        "ix_community_memberships_user_id", table_name="community_memberships"
    )
    op.drop_index(
        "ix_community_memberships_community_id", table_name="community_memberships"
    )
    op.drop_table("community_memberships")

    op.drop_table("payment_webhook_events")

    op.drop_index("uq_refund_request_open_order", table_name="refund_requests")
    op.drop_index("ix_refund_requests_requested_by", table_name="refund_requests")
    op.drop_index("ix_refund_requests_status", table_name="refund_requests")
    op.drop_index("ix_refund_requests_order_id", table_name="refund_requests")
    op.drop_table("refund_requests")

    op.drop_index(
        "uq_payment_live_order",
        table_name="payments",
        postgresql_where=sa.text("status IN ('pending','successful')"),
    )
    op.drop_index("ix_payments_status", table_name="payments")
    op.drop_index("ix_payments_order_id", table_name="payments")
    op.drop_table("payments")

    op.drop_index("ix_offline_scans_ticket_id", table_name="offline_scans")
    op.drop_constraint("fk_offline_scans_ticket", "offline_scans", type_="foreignkey")
    op.alter_column(
        "offline_scans",
        "synced_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )
    op.drop_column("offline_scans", "ticket_id")

    op.drop_column("orders", "paid_at")
    op.drop_column("ticket_tiers", "is_active")

    op.drop_constraint("ck_event_series_interval", "event_series", type_="check")
    op.drop_constraint("ck_event_series_recurrence", "event_series", type_="check")
    op.drop_column("event_series", "recurrence_until")
    op.drop_column("event_series", "recurrence_interval")
    op.drop_column("event_series", "recurrence")
    op.drop_column("event_series", "timezone")
    op.drop_column("event_series", "image_public_id")
    op.drop_column("event_series", "image_url")

    op.drop_index("uq_events_occurrence_key", table_name="events")
    op.drop_index("ix_events_series_id", table_name="events")
    op.drop_constraint("fk_events_series_id", "events", type_="foreignkey")
    op.drop_constraint("ck_event_visibility", "events", type_="check")
    op.drop_column("events", "occurrence_key")
    op.drop_column("events", "series_id")
    op.drop_column("events", "visibility")
    op.drop_column("events", "poster_public_id")
    op.drop_column("events", "poster_url")

    op.drop_column("users", "avatar_public_id")
    op.drop_column("users", "avatar_url")
