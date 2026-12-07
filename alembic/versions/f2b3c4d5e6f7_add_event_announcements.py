"""Create event announcement history.

Revision ID: f2b3c4d5e6f7
Revises: f1a2b3c4d5e6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2b3c4d5e6f7"
down_revision: Union[str, Sequence[str], None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "event_announcements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "event_id",
            sa.Integer(),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organiser_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("recipient_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_event_announcements_event_id",
        "event_announcements",
        ["event_id"],
    )
    op.create_index(
        "ix_event_announcements_organiser_id",
        "event_announcements",
        ["organiser_id"],
    )
    op.create_index(
        "ix_event_announcements_created_at",
        "event_announcements",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_event_announcements_created_at", table_name="event_announcements")
    op.drop_index("ix_event_announcements_organiser_id", table_name="event_announcements")
    op.drop_index("ix_event_announcements_event_id", table_name="event_announcements")
    op.drop_table("event_announcements")
