"""create narrative messages for campaign sessions

Revision ID: c9d4e6f1028a
Revises: 7b36a4e19c20
Create Date: 2026-12-02 21:01:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c9d4e6f1028a"
down_revision: Union[str, Sequence[str], None] = "7b36a4e19c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaign_session_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.String(length=9), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_campaign_session_messages_role",
        ),
        sa.CheckConstraint(
            "(role = 'user' AND author_user_id IS NOT NULL) OR "
            "(role = 'assistant' AND author_user_id IS NULL)",
            name="ck_campaign_session_messages_author",
        ),
        sa.CheckConstraint(
            "length(trim(content)) > 0",
            name="ck_campaign_session_messages_content_nonempty",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["campaign_sessions.id"],
            name="fk_campaign_session_messages_session_id_campaign_sessions",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            name="fk_campaign_session_messages_author_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_campaign_session_messages_session_created_id",
        "campaign_session_messages",
        ["session_id", "created_at", "id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    has_messages = connection.execute(
        sa.text("SELECT 1 FROM campaign_session_messages LIMIT 1")
    ).first()
    if has_messages is not None:
        raise RuntimeError(
            "Cannot downgrade while campaign session messages exist"
        )

    op.drop_index(
        "ix_campaign_session_messages_session_created_id",
        table_name="campaign_session_messages",
    )
    op.drop_table("campaign_session_messages")
