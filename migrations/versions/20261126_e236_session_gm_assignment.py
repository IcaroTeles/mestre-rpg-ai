"""add optional human GM assignment to campaign sessions

Revision ID: e236ac904b7d
Revises: f48e2d903a6c
Create Date: 2026-11-26 16:44:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e236ac904b7d"
down_revision: Union[str, Sequence[str], None] = "f48e2d903a6c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("campaign_sessions") as batch_op:
        batch_op.add_column(sa.Column("gm_user_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_campaign_sessions_gm_user_id_users",
            "users",
            ["gm_user_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index(
            "ix_campaign_sessions_campaign_gm",
            ["campaign_id", "gm_user_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("campaign_sessions") as batch_op:
        batch_op.drop_index("ix_campaign_sessions_campaign_gm")
        batch_op.drop_constraint(
            "fk_campaign_sessions_gm_user_id_users",
            type_="foreignkey",
        )
        batch_op.drop_column("gm_user_id")
