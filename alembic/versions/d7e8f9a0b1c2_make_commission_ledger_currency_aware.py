
"""Make commission ledger currency-aware.

Revision ID: d7e8f9a0b1c2
Revises: b4ca1df20255
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7e8f9a0b1c2"
down_revision: Union[str, Sequence[str], None] = "b4ca1df20255"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Remove the old constraint before renaming its referenced column.
    op.drop_constraint(
        "ck_commission_amount_nonnegative",
        "commission_ledger",
        type_="check",
    )

    # Rename without converting values. Existing amounts remain unchanged.
    op.alter_column(
        "commission_ledger",
        "amount_kobo",
        new_column_name="amount_minor",
        existing_type=sa.BigInteger(),
        existing_nullable=False,
    )

    # Add currency as nullable temporarily so existing records can be
    # populated from their associated orders.
    op.add_column(
        "commission_ledger",
        sa.Column("currency", sa.String(length=3), nullable=True),
    )

    op.execute(
        """
        UPDATE commission_ledger
        SET currency = orders.currency
        FROM orders
        WHERE commission_ledger.order_id = orders.id
        """
    )

    # Make currency mandatory after the existing records are populated.
    op.alter_column(
        "commission_ledger",
        "currency",
        existing_type=sa.String(length=3),
        nullable=False,
        server_default="NGN",
    )

    op.create_check_constraint(
        "ck_commission_amount_nonnegative",
        "commission_ledger",
        "amount_minor >= 0",
    )

    op.create_check_constraint(
        "ck_commission_currency_length",
        "commission_ledger",
        "length(currency) = 3",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_commission_currency_length",
        "commission_ledger",
        type_="check",
    )

    op.drop_constraint(
        "ck_commission_amount_nonnegative",
        "commission_ledger",
        type_="check",
    )

    op.drop_column("commission_ledger", "currency")

    op.alter_column(
        "commission_ledger",
        "amount_minor",
        new_column_name="amount_kobo",
        existing_type=sa.BigInteger(),
        existing_nullable=False,
    )

    op.create_check_constraint(
        "ck_commission_amount_nonnegative",
        "commission_ledger",
        "amount_kobo >= 0",
    )
