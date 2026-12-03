"""reject ASCII-whitespace-only campaign session messages

Revision ID: d2e8a61b4c90
Revises: c9d4e6f1028a
Create Date: 2026-12-02 21:15:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d2e8a61b4c90"
down_revision: Union[str, Sequence[str], None] = "c9d4e6f1028a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_CONTENT_CONSTRAINT = "ck_campaign_session_messages_content_nonempty"
_ORIGINAL_CONTENT_CHECK = "length(trim(content)) > 0"


def _non_whitespace_content_check(column_name: str) -> str:
    expression = column_name
    for character in (" ", "\t", "\n", "\r", "\f", "\v"):
        expression = f"replace({expression}, '{character}', '')"
    return f"length({expression}) > 0"


def upgrade() -> None:
    content_check = _non_whitespace_content_check("content")
    invalid_message = op.get_bind().execute(
        sa.text(
            "SELECT id FROM campaign_session_messages "
            f"WHERE NOT ({content_check}) LIMIT 1"
        )
    ).first()
    if invalid_message is not None:
        raise RuntimeError(
            "Cannot tighten campaign session message content constraint "
            "while whitespace-only messages exist"
        )

    with op.batch_alter_table("campaign_session_messages") as batch_op:
        batch_op.drop_constraint(_CONTENT_CONSTRAINT, type_="check")
        batch_op.create_check_constraint(_CONTENT_CONSTRAINT, content_check)


def downgrade() -> None:
    with op.batch_alter_table("campaign_session_messages") as batch_op:
        batch_op.drop_constraint(_CONTENT_CONSTRAINT, type_="check")
        batch_op.create_check_constraint(
            _CONTENT_CONSTRAINT,
            _ORIGINAL_CONTENT_CHECK,
        )
