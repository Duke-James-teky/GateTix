"""Add external listing price and time notes.

Revision ID: c8d2e3f4a5b6
Revises: b7c1d2e3f4a5
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "c8d2e3f4a5b6"
down_revision = "b7c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("price_note", sa.String(length=120), nullable=True))
    op.add_column(
        "events",
        sa.Column(
            "time_tbc",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("events", "time_tbc")
    op.drop_column("events", "price_note")
