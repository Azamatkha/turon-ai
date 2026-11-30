"""Tarjimon rejimi (/translate) olib tashlandi: chat_sessions.translate_lang

Revision ID: a9c4e7d1b623
Revises: f7b2d9e4a581
Create Date: 2026-11-30 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "a9c4e7d1b623"
down_revision: Union[str, None] = "f7b2d9e4a581"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("chat_sessions", "translate_lang")


def downgrade() -> None:
    op.add_column(
        "chat_sessions",
        sa.Column("translate_lang", sa.String(length=10), nullable=True),
    )
