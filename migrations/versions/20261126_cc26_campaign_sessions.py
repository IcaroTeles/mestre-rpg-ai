"""create persistent campaign sessions

Revision ID: cc26e10a71bd
Revises: a4c921f07b31
Create Date: 2026-11-26 16:29:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "cc26e10a71bd"
down_revision: Union[str, Sequence[str], None] = "a4c921f07b31"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaign_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            ["campaigns.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_campaign_sessions_campaign_id",
        "campaign_sessions",
        ["campaign_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_campaign_sessions_campaign_id",
        table_name="campaign_sessions",
    )
    op.drop_table("campaign_sessions")
