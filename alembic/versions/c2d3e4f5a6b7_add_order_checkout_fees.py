"""Add immutable checkout fee snapshots to orders.

Revision ID: c2d3e4f5a6b7
Revises: c1d2e3f4a5b6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "c1d2e3f4a5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("service_fee_minor", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column(
        "orders",
        sa.Column("processing_fee_minor", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column(
        "orders",
        sa.Column("buyer_total_minor", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.execute("UPDATE orders SET buyer_total_minor = total_minor")
    op.create_check_constraint(
        "ck_order_fees_not_negative",
        "orders",
        "service_fee_minor >= 0 AND processing_fee_minor >= 0",
    )
    op.create_check_constraint(
        "ck_order_buyer_total_covers_subtotal",
        "orders",
        "buyer_total_minor >= total_minor",
    )


def downgrade() -> None:
    op.drop_constraint("ck_order_buyer_total_covers_subtotal", "orders", type_="check")
    op.drop_constraint("ck_order_fees_not_negative", "orders", type_="check")
    op.drop_column("orders", "buyer_total_minor")
    op.drop_column("orders", "processing_fee_minor")
    op.drop_column("orders", "service_fee_minor")
