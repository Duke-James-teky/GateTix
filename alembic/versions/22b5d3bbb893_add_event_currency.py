
"""add event currency

Revision ID: 22b5d3bbb893
Revises: 488e2b2a1b83
Create Date: 2026-11-30 13:11:53.496109

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "22b5d3bbb893"
down_revision: Union[str, Sequence[str], None] = "488e2b2a1b83"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add currency to events."""

    op.add_column(
        "events",
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default="NGN",
            nullable=False,
        ),
    )

    op.create_check_constraint(
        "ck_event_currency_length",
        "events",
        "length(currency) = 3",
    )


def downgrade() -> None:
    """Remove event currency."""

    op.drop_constraint(
        "ck_event_currency_length",
        "events",
        type_="check",
    )

    op.drop_column("events", "currency")
