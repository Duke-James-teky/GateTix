"""Add curated listing, format and verification metadata to events.

Revision ID: b7c1d2e3f4a5
Revises: a1b2c3d4e5f6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c1d2e3f4a5"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("events", sa.Column("state", sa.String(length=100), nullable=True))
    op.add_column(
        "events",
        sa.Column(
            "event_format",
            sa.String(length=20),
            server_default="physical",
            nullable=False,
        ),
    )
    op.add_column(
        "events",
        sa.Column(
            "is_external",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "events",
        sa.Column("external_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column("source_name", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column("source_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column(
            "flyer_is_official",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "events",
        sa.Column("flyer_credit", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column(
            "verification_status",
            sa.String(length=30),
            server_default="verified",
            nullable=False,
        ),
    )
    op.create_index("ix_events_is_external", "events", ["is_external"])


def downgrade() -> None:
    op.drop_index("ix_events_is_external", table_name="events")
    op.drop_column("events", "verification_status")
    op.drop_column("events", "last_verified_at")
    op.drop_column("events", "flyer_credit")
    op.drop_column("events", "flyer_is_official")
    op.drop_column("events", "source_url")
    op.drop_column("events", "source_name")
    op.drop_column("events", "external_url")
    op.drop_column("events", "is_external")
    op.drop_column("events", "event_format")
    op.drop_column("events", "state")
