"""Telegram yordam boti (aihelp) ma'lumotlari.

Bot shu backend ichida alohida konteynerda ishlaydi va shu jadvallarga
to'g'ridan-to'g'ri yozadi; admin panel shularni o'qiydi. Sayt userlariga
bog'lanmaydi. Eski noutbuk botidan kelgan yozuvlar ham shu yerda.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Sequence,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import Base
from src.core.database.mixins import TimestampMixin, UUIDIDMixin

# Murojaat raqami ("Murojaat #123"). Eski botdagi ID lardan keyin davom etadi —
# shuning uchun eski kartalardagi tugmalar ham to'g'ri xabarni topadi.
MESSAGE_NUMBER_SEQ = Sequence("telegram_bot_messages_number_seq")


class TelegramBotUser(Base, UUIDIDMixin, TimestampMixin):
    """Botdan foydalangan Telegram user."""

    __tablename__ = "telegram_bot_users"

    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    username: Mapped[str] = mapped_column(String(64), default="", server_default="")
    full_name: Mapped[str] = mapped_column(String(256), default="", server_default="")
    # uz | ru | en (ro'yxatdan o'tmagan bo'lsa bo'sh)
    language: Mapped[str] = mapped_column(String(8), default="", server_default="")
    phone: Mapped[str] = mapped_column(String(32), default="", server_default="")
    # lang | phone | done
    reg_step: Mapped[str] = mapped_column(String(8), default="", server_default="")
    is_banned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    # Botga birinchi kirgan vaqti
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None, index=True
    )


class TelegramBotMessage(Base, UUIDIDMixin, TimestampMixin):
    """Userning murojaati yoki adminning javobi."""

    __tablename__ = "telegram_bot_messages"

    # Murojaat raqami: kartada "#N" va tugmalardagi callback shu raqam bilan
    bot_message_id: Mapped[int] = mapped_column(
        BigInteger,
        MESSAGE_NUMBER_SEQ,
        unique=True,
        server_default=MESSAGE_NUMBER_SEQ.next_value(),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("telegram_bot_users.id", ondelete="CASCADE"),
        index=True,
    )
    # in — userdan, out — admin javobi
    direction: Mapped[str] = mapped_column(String(8))
    # new | answered | closed | sent | failed
    status: Mapped[str] = mapped_column(String(16))
    # text, photo, video, voice, document, album ...
    content_type: Mapped[str] = mapped_column(String(32), default="text")
    items: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Userning chatidagi xabar ID — javob aynan shu xabarga reply bo'lib boradi
    user_msg_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, default=None
    )
    admin_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )


class TelegramBotAdminCard(Base, UUIDIDMixin, TimestampMixin):
    """Adminga yuborilgan Telegram xabari. Admin unga Reply qilsa, qaysi
    murojaatga javob ekanini shu jadvaldan topamiz."""

    __tablename__ = "telegram_bot_admin_cards"
    __table_args__ = (UniqueConstraint("admin_chat_id", "card_msg_id"),)

    message_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("telegram_bot_messages.id", ondelete="CASCADE"),
        index=True,
    )
    admin_chat_id: Mapped[int] = mapped_column(BigInteger)
    card_msg_id: Mapped[int] = mapped_column(BigInteger)
    # False — bu karta emas, user yuborgan media nusxasi (tahrirlanmaydi)
    is_card: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class TelegramBotAdminState(Base, UUIDIDMixin, TimestampMixin):
    """Admin '✍️ Javob yozish' ni bosgandan keyin kimga yozayotgani."""

    __tablename__ = "telegram_bot_admin_states"

    admin_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    reply_to_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("telegram_bot_messages.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )


class TelegramBotSetting(Base, TimestampMixin):
    """Botning kichik sozlamalari (kalit → JSON matn). Masalan "apk" —
    admin tashlagan ilovaning Telegram file_id si."""

    __tablename__ = "telegram_bot_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="", server_default="")
