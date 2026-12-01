"""create persistent campaign spectators

Revision ID: 2a71c8d3f0b4
Revises: e236ac904b7d
Create Date: 2026-11-26 17:16:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "2a71c8d3f0b4"
down_revision: Union[str, Sequence[str], None] = "e236ac904b7d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaign_spectators",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            ["campaigns.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "campaign_id",
            "user_id",
            name="uq_campaign_spectators_campaign_user",
        ),
    )
    op.create_index(
        "ix_campaign_spectators_campaign_active",
        "campaign_spectators",
        ["campaign_id", "is_active"],
    )
    op.create_index(
        "ix_campaign_spectators_user_id",
        "campaign_spectators",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_campaign_spectators_user_id",
        table_name="campaign_spectators",
    )
    op.drop_index(
        "ix_campaign_spectators_campaign_active",
        table_name="campaign_spectators",
    )
    op.drop_table("campaign_spectators")
