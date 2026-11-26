"""persist the ADM authorization flag

Revision ID: a4c921f07b31
Revises: 7c2d1f6a930b
Create Date: 2026-11-22 02:35:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a4c921f07b31"
down_revision: Union[str, Sequence[str], None] = "7c2d1f6a930b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_admin",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "is_admin")
