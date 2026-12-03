"""Telegram yordam boti mantig'i: soxta Telegram API va xotiradagi baza bilan."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import count
from typing import Any
from uuid import UUID, uuid4

import pytest

from src.telegram_bot.bot import texts
from src.telegram_bot.bot.albums import AlbumCollector
from src.telegram_bot.bot.api import TelegramError
from src.telegram_bot.bot.handlers import (
    SupportBot,
    card_text,
    command_of,
    content_type,
    summarize,
)
from src.telegram_bot.bot.store import (
    ANSWERED,
    CLOSED,
    IN,
    NEW,
    STEP_DONE,
    STEP_PHONE,
    Card,
)
from src.telegram_bot.models import (
    TelegramBotAdminCard,
    TelegramBotMessage,
    TelegramBotUser,
)

ADMIN = 900
USER = 111
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._ids = count(5000)
        self.fail_for: set[int] = set()

    def _record(self, method: str, **kw: Any) -> int:
        chat = kw.get("chat_id")
        if chat in self.fail_for:
            raise TelegramError(method, 403, "Forbidden: bot was blocked by the user")
        self.calls.append((method, kw))
        return next(self._ids)

    def sent(self, chat_id: int) -> list[str]:
        return [
            kw["text"]
            for m, kw in self.calls
            if m == "sendMessage" and kw["chat_id"] == chat_id
        ]

    async def send_message(self, chat_id: int, text: str, **kw: Any) -> dict[str, Any]:
        return {
            "message_id": self._record("sendMessage", chat_id=chat_id, text=text, **kw)
        }

    async def edit_message_text(
        self, chat_id: int, message_id: int, text: str, **kw: Any
    ) -> None:
        self._record(
            "editMessageText", chat_id=chat_id, message_id=message_id, text=text, **kw
        )

    async def copy_message(
        self, chat_id: int, from_chat_id: int, message_id: int, reply_to: int | None
    ) -> int:
        return self._record(
            "copyMessage", chat_id=chat_id, message_id=message_id, reply_to=reply_to
        )

    async def send_media_group(
        self, chat_id: int, media: list[Any], reply_to: int | None
    ) -> list[int]:
        first = self._record(
            "sendMediaGroup", chat_id=chat_id, media=media, reply_to=reply_to
        )
        return [first] + [next(self._ids) for _ in media[1:]]

    async def send_document(self, chat_id: int, file_id: str, caption: str) -> None:
        self._record("sendDocument", chat_id=chat_id, file_id=file_id)

    async def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        self._record("answerCallbackQuery", text=text)

    async def set_my_commands(
        self,
        commands: Any,
        chat_id: int | None = None,
        language_code: str | None = None,
    ) -> None:
        self._record("setMyCommands", chat_id=chat_id)


class FakeStore:
    """BotStore'ning xotiradagi nusxasi."""

    def __init__(self) -> None:
        self.users: dict[int, TelegramBotUser] = {}
        self.messages: list[TelegramBotMessage] = []
        self.cards: list[TelegramBotAdminCard] = []
        self.states: dict[int, UUID | None] = {}
        self.apk: dict[str, Any] | None = None
        self._numbers = count(59)

    def _user(self, user_id: UUID) -> TelegramBotUser:
        return next(u for u in self.users.values() if u.id == user_id)

    def _msg(self, message_id: UUID) -> TelegramBotMessage:
        return next(m for m in self.messages if m.id == message_id)

    async def upsert_user(
        self, telegram_id: int, username: str, full_name: str
    ) -> TelegramBotUser:
        user = self.users.get(telegram_id)
        if user is None:
            user = TelegramBotUser(
                id=uuid4(), telegram_id=telegram_id, language="", phone="",
                reg_step="lang", is_banned=False, first_seen_at=NOW,
            )  # fmt: skip
            self.users[telegram_id] = user
        user.username, user.full_name = username, full_name
        return user

    async def update_user(self, user_id: UUID, **fields: Any) -> None:
        user = self._user(user_id)
        for k, v in fields.items():
            setattr(user, k, v)

    async def has_pending(self, user_id: UUID) -> bool:
        return any(
            m.user_id == user_id and m.direction == IN and m.status == NEW
            for m in self.messages
        )

    async def create_message(self, user_id: UUID, **fields: Any) -> TelegramBotMessage:
        fields.setdefault("admin_name", "")
        fields.setdefault("user_msg_id", None)
        msg = TelegramBotMessage(
            id=uuid4(), user_id=user_id, bot_message_id=next(self._numbers),
            sent_at=NOW, answered_at=None, **fields,
        )  # fmt: skip
        self.messages.append(msg)
        return msg

    async def get_message(
        self, number: int
    ) -> tuple[TelegramBotMessage, TelegramBotUser] | None:
        msg = next((m for m in self.messages if m.bot_message_id == number), None)
        return (msg, self._user(msg.user_id)) if msg else None

    async def pending(self, limit: int = 20) -> tuple[list[Any], int]:
        rows = [
            (m, self._user(m.user_id))
            for m in self.messages
            if m.direction == IN and m.status == NEW
        ]
        return rows[:limit], len(rows)

    async def answer_pending(
        self, user_id: UUID, admin_name: str
    ) -> list[TelegramBotMessage]:
        rows = [
            m
            for m in self.messages
            if m.user_id == user_id and m.direction == IN and m.status == NEW
        ]
        for m in rows:
            m.status, m.answered_at, m.admin_name = ANSWERED, NOW, admin_name
        return rows

    async def close_message(
        self, message_id: UUID, admin_name: str
    ) -> TelegramBotMessage | None:
        msg = self._msg(message_id)
        if msg.status != NEW:
            return None
        msg.status, msg.answered_at, msg.admin_name = CLOSED, NOW, admin_name
        return msg

    async def add_cards(self, message_id: UUID, cards: list[Card]) -> None:
        self.cards += [
            TelegramBotAdminCard(
                message_id=message_id,
                admin_chat_id=c.admin_chat_id,
                card_msg_id=c.card_msg_id,
                is_card=c.is_card,
            )  # fmt: skip
            for c in cards
        ]

    async def cards_of(self, message_ids: list[UUID]) -> list[TelegramBotAdminCard]:
        return [c for c in self.cards if c.message_id in message_ids and c.is_card]

    async def find_by_card(self, admin_chat_id: int, card_msg_id: int) -> Any:
        card = next(
            (
                c
                for c in self.cards
                if c.admin_chat_id == admin_chat_id and c.card_msg_id == card_msg_id
            ),
            None,
        )
        if card is None:
            return None
        msg = self._msg(card.message_id)
        return msg, self._user(msg.user_id)

    async def set_reply_target(self, admin_id: int, message_id: UUID | None) -> None:
        self.states[admin_id] = message_id

    async def reply_target(self, admin_id: int) -> Any:
        message_id = self.states.get(admin_id)
        if not message_id:
            return None
        msg = self._msg(message_id)
        return msg, self._user(msg.user_id)

    async def get_apk(self) -> dict[str, Any] | None:
        return self.apk

    async def set_apk(self, data: dict[str, Any]) -> None:
        self.apk = data


_msg_ids = count(1)


def message(from_id: int, **kw: Any) -> dict[str, Any]:
    return {
        "message_id": next(_msg_ids),
        "chat": {"id": from_id, "type": "private"},
        "from": {"id": from_id, "first_name": "Admin" if from_id == ADMIN else "Ali"},
        **kw,
    }


def callback(from_id: int, data: str) -> dict[str, Any]:
    return {
        "id": "cb1",
        "data": data,
        "from": {"id": from_id, "first_name": "Admin"},
        "message": {"message_id": 77, "chat": {"id": from_id}},
    }


@pytest.fixture
def env() -> tuple[SupportBot, FakeApi, FakeStore]:
    api, store = FakeApi(), FakeStore()
    bot = SupportBot(api, store, [ADMIN], albums=AlbumCollector(delay=0.01))  # type: ignore[arg-type]
    return bot, api, store


async def registered(store: FakeStore) -> TelegramBotUser:
    user = await store.upsert_user(USER, "ali", "Ali")
    user.language, user.reg_step = "uz", STEP_DONE
    return user


# ---- sof yordamchilar ----
def test_content_type_and_command() -> None:
    assert content_type({"text": "x"}) == "text"
    # GIF'da "document" ham bor — GIF deb tanilishi kerak
    assert content_type({"animation": {}, "document": {}}) == "animation"
    # venue ichida location ham bor — qo'llab-quvvatlanmaydi
    assert content_type({"venue": {}, "location": {}}) == "unsupported"
    assert command_of({"text": "/start@turon_bot payload"}) == "start"
    assert command_of({"text": "salom"}) is None


def test_summarize_album_takes_caption() -> None:
    parts = [
        {"photo": [{"file_id": "a"}]},
        {"photo": [{"file_id": "b"}], "caption": "chek"},
    ]
    assert summarize(parts) == ("album", "chek", 2)
    assert summarize([{"location": {"latitude": 41.3, "longitude": 69.2}}]) == (
        "location",
        "41.3, 69.2",
        1,
    )


def test_card_text_escapes_html() -> None:
    user = TelegramBotUser(
        telegram_id=USER,
        full_name="<b>Ali</b>",
        username="",
        language="uz",
        phone="",
        is_banned=False,
    )
    msg = TelegramBotMessage(
        bot_message_id=60, content_type="text", items=1, text="1 < 2",
        status=NEW, sent_at=NOW, admin_name="",
    )  # fmt: skip
    text = card_text(msg, user)
    assert "Murojaat #60" in text
    assert "&lt;b&gt;Ali&lt;/b&gt;" in text and "1 &lt; 2" in text


# ---- ro'yxatdan o'tish ----
async def test_registration_lang_then_skip_phone(env: Any) -> None:
    bot, api, store = env
    await bot.on_message(message(USER, text="/start"))
    assert api.sent(USER)[-1] == texts.CHOOSE_LANG

    await bot.on_callback(
        callback(USER, "lang:ru") | {"from": {"id": USER, "first_name": "Ali"}}
    )
    user = store.users[USER]
    assert (user.language, user.reg_step) == ("ru", STEP_PHONE)

    await bot.on_message(message(USER, text=texts.t("skip", "ru")))
    assert user.reg_step == STEP_DONE
    # Ro'yxatdan o'tguncha yozgani adminga ketmaydi
    assert not store.messages


async def test_foreign_contact_is_rejected(env: Any) -> None:
    bot, api, store = env
    user = await store.upsert_user(USER, "", "Ali")
    user.language, user.reg_step = "uz", STEP_PHONE
    await bot.on_message(
        message(USER, contact={"user_id": 5, "phone_number": "998901112233"})
    )
    assert user.reg_step == STEP_PHONE
    await bot.on_message(
        message(USER, contact={"user_id": USER, "phone_number": "998901112233"})
    )
    assert (user.reg_step, user.phone) == (STEP_DONE, "+998901112233")


# ---- user -> admin -> user ----
async def test_user_message_creates_card_and_admin_reply_closes_it(env: Any) -> None:
    bot, api, store = env
    await registered(store)
    first = message(USER, text="Kirolmayapman")
    await bot.on_message(first)
    await bot.on_message(message(USER, text="Yordam bering"))

    assert [m.status for m in store.messages] == [NEW, NEW]
    # "qabul qilindi" faqat birinchisiga
    assert api.sent(USER) == [texts.t("received", "uz")]
    card = store.cards[0]
    assert card.admin_chat_id == ADMIN and card.is_card

    # Admin kartaga Reply qiladi
    await bot.on_message(
        message(
            ADMIN,
            text="Parolni tiklang",
            reply_to_message={"message_id": card.card_msg_id},
        )
    )
    copy = next(
        kw for m, kw in api.calls if m == "copyMessage" and kw["chat_id"] == USER
    )
    assert copy["reply_to"] == first["message_id"]
    incoming = [m for m in store.messages if m.direction == IN]
    assert all(m.status == ANSWERED and m.admin_name == "Admin" for m in incoming)
    assert store.messages[-1].direction == "out" and store.messages[-1].status == "sent"
    edited = [kw for m, kw in api.calls if m == "editMessageText"]
    assert len(edited) == 2 and "Javob berildi" in edited[0]["text"]


async def test_reply_button_then_answer_and_undelivered(env: Any) -> None:
    bot, api, store = env
    await registered(store)
    await bot.on_message(message(USER, text="savol"))
    number = store.messages[0].bot_message_id

    await bot.on_callback(callback(ADMIN, f"r:{number}"))
    assert store.states[ADMIN] == store.messages[0].id

    api.fail_for.add(USER)  # user botni bloklagan
    await bot.on_message(message(ADMIN, text="javob"))
    assert store.messages[0].status == NEW
    assert store.messages[-1].status == "failed"
    assert "yetkazilmadi" in api.sent(ADMIN)[-1]
    # Bitta bosish = bitta javob
    assert store.states[ADMIN] is None


async def test_admin_message_without_target_asks_whom(env: Any) -> None:
    bot, api, store = env
    await bot.on_message(message(ADMIN, text="salom"))
    assert "Kimga javob" in api.sent(ADMIN)[-1]


async def test_close_and_ban_buttons(env: Any) -> None:
    bot, api, store = env
    user = await registered(store)
    await bot.on_message(message(USER, text="savol"))
    number = store.messages[0].bot_message_id

    await bot.on_callback(callback(ADMIN, f"c:{number}"))
    assert store.messages[0].status == CLOSED
    await bot.on_callback(callback(ADMIN, f"c:{number}"))
    answers = [kw["text"] for m, kw in api.calls if m == "answerCallbackQuery"]
    assert answers[-2:] == ["Yopildi", "Allaqachon yopilgan"]

    await bot.on_callback(callback(ADMIN, f"b:{number}"))
    assert user.is_banned
    await bot.on_message(message(USER, text="yana"))
    assert api.sent(USER)[-1] == texts.t("banned", "uz")
    assert len(store.messages) == 1


async def test_non_admin_cannot_press_admin_buttons(env: Any) -> None:
    bot, api, store = env
    await registered(store)
    await bot.on_message(message(USER, text="savol"))
    await bot.on_callback(callback(USER, f"c:{store.messages[0].bot_message_id}"))
    assert store.messages[0].status == NEW


async def test_album_is_forwarded_once(env: Any) -> None:
    bot, api, store = env
    await registered(store)
    for i in range(3):
        await bot.on_message(
            message(USER, media_group_id="g1", photo=[{"file_id": f"f{i}"}])
        )
    await bot.albums.drain()
    assert len(store.messages) == 1 and store.messages[0].content_type == "album"
    groups = [kw for m, kw in api.calls if m == "sendMediaGroup"]
    assert len(groups) == 1 and len(groups[0]["media"]) == 3
    # 3 ta media nusxasi + 1 karta; karta albomning birinchisiga reply
    assert [c.is_card for c in store.cards] == [False, False, False, True]


# ---- APK ----
async def test_admin_uploads_apk_and_user_gets_it(env: Any) -> None:
    bot, api, store = env
    await registered(store)
    await bot.on_message(message(USER, text="/yuklash"))
    assert api.sent(USER)[-1] == texts.t("apk_missing", "uz")

    doc = {"file_id": "APKID", "file_name": "TuronAI.apk", "file_size": 2_000_000}
    await bot.on_message(message(ADMIN, document=doc))
    assert store.apk and store.apk["file_id"] == "APKID"

    await bot.on_callback(
        callback(USER, "app") | {"from": {"id": USER, "first_name": "Ali"}}
    )
    sent = [kw for m, kw in api.calls if m == "sendDocument"]
    assert sent == [{"chat_id": USER, "file_id": "APKID"}]
    # APK so'rovi adminga karta bo'lib ketmaydi
    assert not store.messages


async def test_group_chats_are_ignored(env: Any) -> None:
    bot, api, store = env
    m = message(USER, text="/start")
    m["chat"]["type"] = "group"
    await bot.on_message(m)
    assert not api.calls
