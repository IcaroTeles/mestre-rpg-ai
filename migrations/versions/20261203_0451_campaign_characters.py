"""create mechanical campaign character profiles

Revision ID: a93e7cb1d642
Revises: d2e8a61b4c90
Create Date: 2026-12-03 04:51:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a93e7cb1d642"
down_revision: Union[str, Sequence[str], None] = "d2e8a61b4c90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaign_characters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("player_user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("strength", sa.Integer(), nullable=False),
        sa.Column("dexterity", sa.Integer(), nullable=False),
        sa.Column("constitution", sa.Integer(), nullable=False),
        sa.Column("intelligence", sa.Integer(), nullable=False),
        sa.Column("wisdom", sa.Integer(), nullable=False),
        sa.Column("charisma", sa.Integer(), nullable=False),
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
        sa.CheckConstraint(
            "length(name) >= 1 AND length(name) <= 100",
            name="ck_campaign_characters_name_length",
        ),
        sa.CheckConstraint(
            "level >= 1 AND level <= 20",
            name="ck_campaign_characters_level_range",
        ),
        sa.CheckConstraint(
            "strength BETWEEN 1 AND 30 "
            "AND dexterity BETWEEN 1 AND 30 "
            "AND constitution BETWEEN 1 AND 30 "
            "AND intelligence BETWEEN 1 AND 30 "
            "AND wisdom BETWEEN 1 AND 30 "
            "AND charisma BETWEEN 1 AND 30",
            name="ck_campaign_characters_ability_scores_range",
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            ["campaigns.id"],
            name="fk_campaign_characters_campaign_id_campaigns",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["player_user_id"],
            ["users.id"],
            name="fk_campaign_characters_player_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "campaign_id",
            "player_user_id",
            name="uq_campaign_characters_campaign_player",
        ),
    )
    op.create_index(
        "ix_campaign_characters_campaign_id",
        "campaign_characters",
        ["campaign_id"],
    )
    op.create_index(
        "ix_campaign_characters_player_user_id",
        "campaign_characters",
        ["player_user_id"],
    )


def downgrade() -> None:
    has_characters = op.get_bind().execute(
        sa.text("SELECT 1 FROM campaign_characters LIMIT 1")
    ).first()
    if has_characters is not None:
        raise RuntimeError(
            "Cannot downgrade while campaign character profiles exist"
        )

    op.drop_index(
        "ix_campaign_characters_player_user_id",
        table_name="campaign_characters",
    )
    op.drop_index(
        "ix_campaign_characters_campaign_id",
        table_name="campaign_characters",
    )
    op.drop_table("campaign_characters")
