"""Botning bazaga murojaatlari. Har amal — o'z qisqa tranzaksiyasi.

Handlerlar faqat shu sinf orqali bazaga tegadi (testlarda soxtasi qo'yiladi).
"""

from dataclasses import dataclass
import json
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.utils.datetime_utils import get_utc_now
from src.telegram_bot.models import (
    MESSAGE_NUMBER_SEQ,
    TelegramBotAdminCard,
    TelegramBotAdminState,
    TelegramBotMessage,
    TelegramBotSetting,
    TelegramBotUser,
)

IN, OUT = "in", "out"
NEW, ANSWERED, CLOSED, SENT, FAILED = "new", "answered", "closed", "sent", "failed"
STEP_LANG, STEP_PHONE, STEP_DONE = "lang", "phone", "done"
APK_KEY = "apk"


@dataclass
class Card:
    """Admin chatidagi Telegram xabari (karta yoki media nusxasi)."""

    admin_chat_id: int
    card_msg_id: int
    is_card: bool = True


class BotStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    # ---- Userlar ----
    async def upsert_user(
        self, telegram_id: int, username: str, full_name: str
    ) -> TelegramBotUser:
        """Ism/username ni yangilaydi; yangi bo'lsa — til tanlash bosqichida yaratadi."""
        now = get_utc_now()
        stmt = insert(TelegramBotUser).values(
            id=uuid4(),
            telegram_id=telegram_id,
            username=username,
            full_name=full_name,
            reg_step=STEP_LANG,
            first_seen_at=now,
            created_at=now,
            updated_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[TelegramBotUser.telegram_id],
            set_={"username": username, "full_name": full_name, "updated_at": now},
        ).returning(TelegramBotUser)
        async with self._sessions() as session:
            user = (await session.execute(stmt)).scalar_one()
            await session.commit()
            return user

    async def update_user(self, user_id: UUID, **fields: Any) -> None:
        async with self._sessions() as session:
            await session.execute(
                update(TelegramBotUser)
                .where(TelegramBotUser.id == user_id)
                .values(**fields, updated_at=get_utc_now())
            )
            await session.commit()

    # ---- Murojaatlar ----
    async def has_pending(self, user_id: UUID) -> bool:
        async with self._sessions() as session:
            query = select(
                select(TelegramBotMessage.id)
                .where(
                    TelegramBotMessage.user_id == user_id,
                    TelegramBotMessage.direction == IN,
                    TelegramBotMessage.status == NEW,
                )
                .exists()
            )
            return bool(await session.scalar(query))

    async def create_message(self, user_id: UUID, **fields: Any) -> TelegramBotMessage:
        """Xabarni yozadi. IN bo'lsa — userning oxirgi murojaat vaqti ham yangilanadi."""
        now = get_utc_now()
        async with self._sessions() as session:
            number = await session.scalar(select(MESSAGE_NUMBER_SEQ.next_value()))
            msg = TelegramBotMessage(
                user_id=user_id, bot_message_id=number, sent_at=now, **fields
            )
            session.add(msg)
            if fields.get("direction") == IN:
                await session.execute(
                    update(TelegramBotUser)
                    .where(TelegramBotUser.id == user_id)
                    .values(last_message_at=now)
                )
            await session.commit()
            return msg

    async def get_message(
        self, number: int
    ) -> tuple[TelegramBotMessage, TelegramBotUser] | None:
        """Kartadagi raqam (#N) bo'yicha murojaat va uning useri."""
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(TelegramBotMessage, TelegramBotUser)
                    .join(
                        TelegramBotUser,
                        TelegramBotUser.id == TelegramBotMessage.user_id,
                    )
                    .where(TelegramBotMessage.bot_message_id == number)
                )
            ).first()
            return (row[0], row[1]) if row else None

    async def pending(
        self, limit: int = 20
    ) -> tuple[list[tuple[TelegramBotMessage, TelegramBotUser]], int]:
        where = (TelegramBotMessage.direction == IN, TelegramBotMessage.status == NEW)
        async with self._sessions() as session:
            total = int(
                await session.scalar(
                    select(func.count()).select_from(TelegramBotMessage).where(*where)
                )
                or 0
            )
            rows = (
                await session.execute(
                    select(TelegramBotMessage, TelegramBotUser)
                    .join(
                        TelegramBotUser,
                        TelegramBotUser.id == TelegramBotMessage.user_id,
                    )
                    .where(*where)
                    .order_by(TelegramBotMessage.sent_at)
                    .limit(limit)
                )
            ).all()
            return [(r[0], r[1]) for r in rows], total

    async def answer_pending(
        self, user_id: UUID, admin_name: str
    ) -> list[TelegramBotMessage]:
        """Userning javob kutayotgan BARCHA murojaatlarini "javob berildi" qiladi."""
        now = get_utc_now()
        async with self._sessions() as session:
            result = await session.execute(
                update(TelegramBotMessage)
                .where(
                    TelegramBotMessage.user_id == user_id,
                    TelegramBotMessage.direction == IN,
                    TelegramBotMessage.status == NEW,
                )
                .values(
                    status=ANSWERED,
                    answered_at=now,
                    admin_name=admin_name,
                    updated_at=now,
                )
                .returning(TelegramBotMessage)
            )
            rows = list(result.scalars().all())
            await session.commit()
            return rows

    async def close_message(
        self, message_id: UUID, admin_name: str
    ) -> TelegramBotMessage | None:
        """Faqat hali ochiq bo'lsa yopadi; yopilgan bo'lsa None."""
        now = get_utc_now()
        async with self._sessions() as session:
            result = await session.execute(
                update(TelegramBotMessage)
                .where(
                    TelegramBotMessage.id == message_id,
                    TelegramBotMessage.status == NEW,
                )
                .values(
                    status=CLOSED,
                    answered_at=now,
                    admin_name=admin_name,
                    updated_at=now,
                )
                .returning(TelegramBotMessage)
            )
            msg = result.scalar_one_or_none()
            await session.commit()
            return msg

    # ---- Kartalar ----
    async def add_cards(self, message_id: UUID, cards: list[Card]) -> None:
        if not cards:
            return
        now = get_utc_now()
        rows = [
            {
                "id": uuid4(),
                "message_id": message_id,
                "admin_chat_id": c.admin_chat_id,
                "card_msg_id": c.card_msg_id,
                "is_card": c.is_card,
                "created_at": now,
                "updated_at": now,
            }
            for c in cards
        ]
        async with self._sessions() as session:
            await session.execute(
                insert(TelegramBotAdminCard).values(rows).on_conflict_do_nothing()
            )
            await session.commit()

    async def cards_of(self, message_ids: list[UUID]) -> list[TelegramBotAdminCard]:
        """Tahrirlanadigan kartalar (media nusxalari emas)."""
        if not message_ids:
            return []
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramBotAdminCard).where(
                    TelegramBotAdminCard.message_id.in_(message_ids),
                    TelegramBotAdminCard.is_card.is_(True),
                )
            )
            return list(result.scalars().all())

    async def find_by_card(
        self, admin_chat_id: int, card_msg_id: int
    ) -> tuple[TelegramBotMessage, TelegramBotUser] | None:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(TelegramBotMessage, TelegramBotUser)
                    .join(
                        TelegramBotAdminCard,
                        TelegramBotAdminCard.message_id == TelegramBotMessage.id,
                    )
                    .join(
                        TelegramBotUser,
                        TelegramBotUser.id == TelegramBotMessage.user_id,
                    )
                    .where(
                        TelegramBotAdminCard.admin_chat_id == admin_chat_id,
                        TelegramBotAdminCard.card_msg_id == card_msg_id,
                    )
                )
            ).first()
            return (row[0], row[1]) if row else None

    # ---- Admin holati ("Javob yozish" bosilgan) ----
    async def set_reply_target(self, admin_id: int, message_id: UUID | None) -> None:
        now = get_utc_now()
        stmt = insert(TelegramBotAdminState).values(
            id=uuid4(),
            admin_id=admin_id,
            reply_to_id=message_id,
            created_at=now,
            updated_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[TelegramBotAdminState.admin_id],
            set_={"reply_to_id": message_id, "updated_at": now},
        )
        async with self._sessions() as session:
            await session.execute(stmt)
            await session.commit()

    async def reply_target(
        self, admin_id: int
    ) -> tuple[TelegramBotMessage, TelegramBotUser] | None:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(TelegramBotMessage, TelegramBotUser)
                    .join(
                        TelegramBotAdminState,
                        TelegramBotAdminState.reply_to_id == TelegramBotMessage.id,
                    )
                    .join(
                        TelegramBotUser,
                        TelegramBotUser.id == TelegramBotMessage.user_id,
                    )
                    .where(TelegramBotAdminState.admin_id == admin_id)
                )
            ).first()
            return (row[0], row[1]) if row else None

    # ---- APK ----
    async def get_apk(self) -> dict[str, Any] | None:
        async with self._sessions() as session:
            value = await session.scalar(
                select(TelegramBotSetting.value).where(
                    TelegramBotSetting.key == APK_KEY
                )
            )
        try:
            data = json.loads(value) if value else None
        except ValueError:
            return None
        return data if isinstance(data, dict) and data.get("file_id") else None

    async def set_apk(self, data: dict[str, Any]) -> None:
        now = get_utc_now()
        value = json.dumps(data, ensure_ascii=False)
        stmt = insert(TelegramBotSetting).values(
            key=APK_KEY, value=value, created_at=now, updated_at=now
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[TelegramBotSetting.key],
            set_={"value": value, "updated_at": now},
        )
        async with self._sessions() as session:
            await session.execute(stmt)
            await session.commit()

    # ---- Ishga tushishda ----
    async def sync_number_sequence(self) -> None:
        """Murojaat raqami eng kattasidan keyin davom etsin (eski bot sync qilgan
        bo'lsa ham to'qnashmasin)."""
        async with self._sessions() as session:
            await session.execute(
                text(
                    f"SELECT setval('{MESSAGE_NUMBER_SEQ.name}', "
                    "GREATEST((SELECT COALESCE(MAX(bot_message_id), 0) "
                    f"FROM telegram_bot_messages), (SELECT last_value FROM {MESSAGE_NUMBER_SEQ.name})))"
                )
            )
            await session.commit()
