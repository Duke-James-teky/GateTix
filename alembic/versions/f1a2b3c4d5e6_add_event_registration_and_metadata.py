"""Add richer event details, registration forms and ticket-tier descriptions.

Revision ID: f1a2b3c4d5e6
Revises: fe7ce79d0162
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "fe7ce79d0162"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMPTY_JSON = sa.text("'[]'::jsonb")


def upgrade() -> None:
    op.add_column("events", sa.Column("event_type", sa.String(length=40), server_default="other", nullable=False))
    op.add_column("events", sa.Column("subcategory", sa.String(length=80), nullable=True))
    op.add_column("events", sa.Column("short_description", sa.String(length=280), nullable=True))
    op.add_column("events", sa.Column("contact_name", sa.String(length=100), nullable=True))
    op.add_column("events", sa.Column("contact_email", sa.String(length=254), nullable=True))
    op.add_column("events", sa.Column("contact_phone", sa.String(length=40), nullable=True))
    op.add_column("events", sa.Column("highlights", postgresql.JSONB(astext_type=sa.Text()), server_default=EMPTY_JSON, nullable=False))
    op.add_column("events", sa.Column("instructions", sa.Text(), nullable=True))
    op.add_column("events", sa.Column("gallery_urls", postgresql.JSONB(astext_type=sa.Text()), server_default=EMPTY_JSON, nullable=False))
    op.add_column("events", sa.Column("gallery_public_ids", postgresql.JSONB(astext_type=sa.Text()), server_default=EMPTY_JSON, nullable=False))
    op.add_column("events", sa.Column("registration_fields", postgresql.JSONB(astext_type=sa.Text()), server_default=EMPTY_JSON, nullable=False))
    op.add_column("orders", sa.Column("registration_answers", postgresql.JSONB(astext_type=sa.Text()), server_default=EMPTY_JSON, nullable=False))
    op.add_column("ticket_tiers", sa.Column("description", sa.Text(), server_default="", nullable=False))
    op.add_column("ticket_tiers", sa.Column("benefits", postgresql.JSONB(astext_type=sa.Text()), server_default=EMPTY_JSON, nullable=False))


def downgrade() -> None:
    op.drop_column("ticket_tiers", "benefits")
    op.drop_column("ticket_tiers", "description")
    op.drop_column("orders", "registration_answers")
    op.drop_column("events", "registration_fields")
    op.drop_column("events", "gallery_public_ids")
    op.drop_column("events", "gallery_urls")
    op.drop_column("events", "instructions")
    op.drop_column("events", "highlights")
    op.drop_column("events", "contact_phone")
    op.drop_column("events", "contact_email")
    op.drop_column("events", "contact_name")
    op.drop_column("events", "short_description")
    op.drop_column("events", "subcategory")
    op.drop_column("events", "event_type")
