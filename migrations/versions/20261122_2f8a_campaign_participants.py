"""add campaign participants and bind campaign invitations

Revision ID: 7c2d1f6a930b
Revises: 5f3a9d8c1b42
Create Date: 2026-11-22 02:10:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "7c2d1f6a930b"
down_revision: Union[str, Sequence[str], None] = "5f3a9d8c1b42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaign_participants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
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
            name="uq_campaign_participants_campaign_user",
        ),
    )
    op.create_index(
        "ix_campaign_participants_campaign_active",
        "campaign_participants",
        ["campaign_id", "is_active"],
    )
    op.create_index(
        "ix_campaign_participants_user_id",
        "campaign_participants",
        ["user_id"],
    )
    with op.batch_alter_table("user_invites") as batch_op:
        batch_op.create_foreign_key(
            "fk_user_invites_campaign_id_campaigns",
            "campaigns",
            ["campaign_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index(
            "ix_user_invites_campaign_id",
            ["campaign_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("user_invites") as batch_op:
        batch_op.drop_index("ix_user_invites_campaign_id")
        batch_op.drop_constraint(
            "fk_user_invites_campaign_id_campaigns",
            type_="foreignkey",
        )
    op.drop_index(
        "ix_campaign_participants_user_id",
        table_name="campaign_participants",
    )
    op.drop_index(
        "ix_campaign_participants_campaign_active",
        table_name="campaign_participants",
    )
    op.drop_table("campaign_participants")
