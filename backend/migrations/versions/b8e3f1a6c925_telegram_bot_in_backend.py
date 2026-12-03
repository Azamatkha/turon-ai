"""telegram bot backend ichida: murojaat raqami sequence, kartalar, holat, sozlamalar

Revision ID: b8e3f1a6c925
Revises: e5b1c7d3a842
Create Date: 2026-12-03 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b8e3f1a6c925"
down_revision: Union[str, None] = "e5b1c7d3a842"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SEQ = "telegram_bot_messages_number_seq"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    ]


def upgrade() -> None:
    # Murojaat raqami: eski botdan kelgan eng katta ID dan keyin davom etadi
    op.execute(f"CREATE SEQUENCE {SEQ} OWNED BY telegram_bot_messages.bot_message_id")
    op.execute(
        f"SELECT setval('{SEQ}', COALESCE((SELECT MAX(bot_message_id) "
        "FROM telegram_bot_messages), 0) + 1, false)"
    )
    op.alter_column(
        "telegram_bot_messages",
        "bot_message_id",
        server_default=sa.text(f"nextval('{SEQ}')"),
    )
    # Javob userning aynan shu xabariga reply bo'lib borishi uchun
    op.add_column(
        "telegram_bot_messages",
        sa.Column("user_msg_id", sa.BigInteger(), nullable=True),
    )

    # Adminlarga ketgan kartalar (Reply qilinsa — qaysi murojaatga javob)
    op.create_table(
        "telegram_bot_admin_cards",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "telegram_bot_messages.id",
                ondelete="CASCADE",
                name="fk_telegram_bot_admin_cards_message_id_telegram_bot_messages",
            ),
            nullable=False,
        ),
        sa.Column("admin_chat_id", sa.BigInteger(), nullable=False),
        sa.Column("card_msg_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "is_card", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        *_timestamps(),
        sa.UniqueConstraint(
            "admin_chat_id",
            "card_msg_id",
            name="uq_telegram_bot_admin_cards_admin_chat_id",
        ),
    )
    op.create_index(
        "ix_telegram_bot_admin_cards_message_id",
        "telegram_bot_admin_cards",
        ["message_id"],
    )

    # Admin "Javob yozish" ni bosgandan keyin kimga yozayotgani
    op.create_table(
        "telegram_bot_admin_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "reply_to_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "telegram_bot_messages.id",
                ondelete="SET NULL",
                name="fk_telegram_bot_admin_states_reply_to_id_telegram_bot_messages",
            ),
            nullable=True,
        ),
        *_timestamps(),
        sa.UniqueConstraint("admin_id", name="uq_telegram_bot_admin_states_admin_id"),
    )

    # Kichik sozlamalar (masalan "apk" — ilovaning Telegram file_id si)
    op.create_table(
        "telegram_bot_settings",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
        *_timestamps(),
    )


def downgrade() -> None:
    op.drop_table("telegram_bot_settings")
    op.drop_table("telegram_bot_admin_states")
    op.drop_index(
        "ix_telegram_bot_admin_cards_message_id",
        table_name="telegram_bot_admin_cards",
    )
    op.drop_table("telegram_bot_admin_cards")
    op.drop_column("telegram_bot_messages", "user_msg_id")
    op.alter_column("telegram_bot_messages", "bot_message_id", server_default=None)
    op.execute(f"DROP SEQUENCE {SEQ}")
