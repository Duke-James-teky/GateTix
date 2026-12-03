
"""refactor currency minor units

Revision ID: b4ca1df20255
Revises: 22b5d3bbb893
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b4ca1df20255"
down_revision: Union[str, Sequence[str], None] = "22b5d3bbb893"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Rename existing monetary columns without changing stored values.
    # Existing values are NGN kobo, which remain valid NGN minor units.
    op.alter_column(
        "ticket_tiers",
        "price_kobo",
        new_column_name="price_minor",
        existing_type=sa.BigInteger(),
        existing_nullable=False,
    )

    op.alter_column(
        "orders",
        "total_kobo",
        new_column_name="total_minor",
        existing_type=sa.BigInteger(),
        existing_nullable=False,
    )

    # Existing orders retain NGN as their currency.
    op.add_column(
        "orders",
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default="NGN",
            nullable=False,
        ),
    )

    # Recreate monetary constraints using the renamed columns.
    op.drop_constraint(
        "ck_tier_price_not_negative",
        "ticket_tiers",
        type_="check",
    )
    op.create_check_constraint(
        "ck_tier_price_not_negative",
        "ticket_tiers",
        "price_minor >= 0",
    )

    op.drop_constraint(
        "ck_order_total_not_negative",
        "orders",
        type_="check",
    )
    op.create_check_constraint(
        "ck_order_total_not_negative",
        "orders",
        "total_minor >= 0",
    )

    op.create_check_constraint(
        "ck_order_currency_length",
        "orders",
        "length(currency) = 3",
    )


def downgrade() -> None:
    # Remove constraints that reference the new column names.
    op.drop_constraint(
        "ck_order_currency_length",
        "orders",
        type_="check",
    )
    op.drop_constraint(
        "ck_order_total_not_negative",
        "orders",
        type_="check",
    )

    # Restore the original order column name before recreating its constraint.
    op.alter_column(
        "orders",
        "total_minor",
        new_column_name="total_kobo",
        existing_type=sa.BigInteger(),
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_order_total_not_negative",
        "orders",
        "total_kobo >= 0",
    )

    op.drop_column("orders", "currency")

    # Restore the original ticket-tier column name before recreating its constraint.
    op.drop_constraint(
        "ck_tier_price_not_negative",
        "ticket_tiers",
        type_="check",
    )
    op.alter_column(
        "ticket_tiers",
        "price_minor",
        new_column_name="price_kobo",
        existing_type=sa.BigInteger(),
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_tier_price_not_negative",
        "ticket_tiers",
        "price_kobo >= 0",
    )
