
"""add user email verification

Revision ID: 0b1f283df0fd
Revises: a2f18d8a5c10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0b1f283df0fd"
down_revision: Union[str, Sequence[str], None] = "a2f18d8a5c10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add email verification status to users."""
    op.add_column(
        "users",
        sa.Column(
            "is_email_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    """Remove email verification status from users."""
    op.drop_column("users", "is_email_verified")
