"""Snapshot commission basis points on each ledger entry.

Revision ID: e3f4a5b6c7d8
Revises: d7e8f9a0b1c2
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e3f4a5b6c7d8"
down_revision: Union[str, Sequence[str], None] = "d7e8f9a0b1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "commission_ledger",
        sa.Column(
            "commission_bps",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_check_constraint(
        "ck_commission_ledger_bps",
        "commission_ledger",
        "commission_bps >= 0 AND commission_bps <= 10000",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_commission_ledger_bps",
        "commission_ledger",
        type_="check",
    )
    op.drop_column("commission_ledger", "commission_bps")
