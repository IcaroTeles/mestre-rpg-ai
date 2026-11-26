"""add lifecycle state to campaign sessions

Revision ID: f48e2d903a6c
Revises: cc26e10a71bd
Create Date: 2026-11-26 16:36:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f48e2d903a6c"
down_revision: Union[str, Sequence[str], None] = "cc26e10a71bd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("campaign_sessions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "status",
                sa.String(length=9),
                server_default="SCHEDULED",
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_campaign_sessions_status",
            "status IN ('SCHEDULED', 'ACTIVE', 'PAUSED', 'COMPLETED', 'CANCELLED')",
        )


def downgrade() -> None:
    with op.batch_alter_table("campaign_sessions") as batch_op:
        batch_op.drop_constraint(
            "ck_campaign_sessions_status",
            type_="check",
        )
        batch_op.drop_column("cancelled_at")
        batch_op.drop_column("completed_at")
        batch_op.drop_column("paused_at")
        batch_op.drop_column("started_at")
        batch_op.drop_column("status")
