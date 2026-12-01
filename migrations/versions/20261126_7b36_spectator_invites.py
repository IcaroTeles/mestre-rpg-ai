"""support campaign spectator invitations

Revision ID: 7b36a4e19c20
Revises: 2a71c8d3f0b4
Create Date: 2026-11-26 17:18:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "7b36a4e19c20"
down_revision: Union[str, Sequence[str], None] = "2a71c8d3f0b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("user_invites") as batch_op:
        batch_op.drop_constraint(
            "ck_user_invites_player_purpose",
            type_="check",
        )
        batch_op.add_column(sa.Column("recipient_user_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_user_invites_recipient_user_id_users",
            "users",
            ["recipient_user_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_user_invites_purpose",
            "(purpose = 'player' AND recipient_user_id IS NULL) OR "
            "(purpose = 'spectator' AND campaign_id IS NOT NULL "
            "AND recipient_user_id IS NOT NULL)",
        )
        batch_op.create_index(
            "ix_user_invites_campaign_recipient",
            ["campaign_id", "recipient_user_id", "purpose"],
        )


def downgrade() -> None:
    connection = op.get_bind()
    has_spectator_invites = connection.execute(
        sa.text(
            "SELECT 1 FROM user_invites "
            "WHERE purpose = 'spectator' LIMIT 1"
        )
    ).first()
    if has_spectator_invites is not None:
        raise RuntimeError(
            "Cannot downgrade while spectator invitations exist"
        )

    has_spectator_links = connection.execute(
        sa.text("SELECT 1 FROM campaign_spectators LIMIT 1")
    ).first()
    if has_spectator_links is not None:
        raise RuntimeError(
            "Cannot downgrade while spectator links exist"
        )

    with op.batch_alter_table("user_invites") as batch_op:
        batch_op.drop_index("ix_user_invites_campaign_recipient")
        batch_op.drop_constraint(
            "ck_user_invites_purpose",
            type_="check",
        )
        batch_op.drop_constraint(
            "fk_user_invites_recipient_user_id_users",
            type_="foreignkey",
        )
        batch_op.drop_column("recipient_user_id")
        batch_op.create_check_constraint(
            "ck_user_invites_player_purpose",
            "purpose = 'player'",
        )
