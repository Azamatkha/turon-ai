"""Bot mantig'i: ro'yxatdan o'tish (til + telefon), user -> admin karta,
admin javobi -> user. Hamma holat bazada (BotStore) saqlanadi.

User botga yozadi -> har adminga karta keladi -> admin "✍️ Javob yozish" ni
bosadi yoki kartaga Reply qiladi -> javob userga uning savoliga reply bo'lib
boradi va userning barcha ochiq murojaatlari yopiladi.
"""

import html
from typing import Any

from loggers import get_logger
from src.core.utils.datetime_utils import LOCAL_TZ, get_utc_now
from src.telegram_bot.bot import texts
from src.telegram_bot.bot.albums import AlbumCollector
from src.telegram_bot.bot.api import TelegramApi, TelegramError
from src.telegram_bot.bot.store import (
    ANSWERED,
    FAILED,
    IN,
    NEW,
    OUT,
    SENT,
    STEP_DONE,
    STEP_LANG,
    STEP_PHONE,
    BotStore,
    Card,
)
from src.telegram_bot.models import TelegramBotMessage, TelegramBotUser

logger = get_logger(__name__)

Msg = dict[str, Any]

# Tartib muhim: GIF xabarida "document" ham bo'ladi, shuning uchun "animation" oldin
CONTENT_TYPES = [
    "text", "animation", "photo", "video", "video_note", "voice",
    "audio", "document", "sticker", "location", "contact",
]  # fmt: skip
# "venue" ichida "location" ham bor — shuning uchun avval shular tekshiriladi
UNSUPPORTED_TYPES = ["venue", "poll", "dice", "game"]

CONTENT_LABELS = {
    "photo": "🖼 Rasm", "video": "🎬 Video", "voice": "🎤 Ovozli xabar",
    "video_note": "⏺ Dumaloq video", "audio": "🎵 Audio", "document": "📎 Fayl",
    "sticker": "Stiker", "animation": "GIF", "location": "📍 Lokatsiya",
    "contact": "👤 Kontakt", "album": "🖼 Albom",
}  # fmt: skip

ADMIN_COMMANDS = [
    ("pending", "Javob kutayotganlar"),
    ("cancel", "Javob yozishni bekor qilish"),
    ("yuklash", "APK ni tekshirish (yangisini — faylni shu yerga tashlang)"),
]
APP_COMMANDS = {"yuklash", "app", "apk"}


# ------------------------------------------------------------------ #
# Sof yordamchilar
# ------------------------------------------------------------------ #
def content_type(m: Msg) -> str | None:
    """Xabar turi; qo'llab-quvvatlanmasa "unsupported", tanilmasa None."""
    if any(k in m for k in UNSUPPORTED_TYPES):
        return "unsupported"
    return next((k for k in CONTENT_TYPES if k in m), None)


def command_of(m: Msg) -> str | None:
    """ "/start@turon_bot arg" -> "start"."""
    text = m.get("text") or ""
    if not text.startswith("/"):
        return None
    return text.split()[0][1:].split("@")[0].lower() or None


def full_name(u: dict[str, Any]) -> str:
    return " ".join(p for p in (u.get("first_name"), u.get("last_name")) if p)


def first_name(u: dict[str, Any]) -> str:
    return u.get("first_name") or u.get("username") or ""


def user_label(u: TelegramBotUser) -> str:
    name = u.full_name or str(u.telegram_id)
    return f"{name} (@{u.username})" if u.username else name


def summarize(msgs: list[Msg]) -> tuple[str, str, int]:
    """(turi, matn, fayllar soni) — bazaga yozish uchun."""
    first = msgs[0]
    text = next((m["caption"] for m in msgs if m.get("caption")), None) or first.get(
        "text", ""
    )
    ctype = content_type(first) or "text"
    if not text and ctype == "location":
        loc = first["location"]
        text = f"{loc['latitude']}, {loc['longitude']}"
    elif not text and ctype == "contact":
        c = first["contact"]
        text = f"{c.get('first_name', '')} {c.get('phone_number', '')}"
    elif not text and ctype == "sticker":
        text = first["sticker"].get("emoji") or ""
    if len(msgs) > 1:
        ctype = "album"
    return ctype, text, len(msgs)


def input_media(m: Msg) -> dict[str, Any]:
    """Albomni qayta yuborish uchun element (fayl Telegram'da, faqat file_id)."""
    if "photo" in m:
        kind, file_id = "photo", m["photo"][-1]["file_id"]
    elif "video" in m:
        kind, file_id = "video", m["video"]["file_id"]
    elif "audio" in m:
        kind, file_id = "audio", m["audio"]["file_id"]
    else:
        kind, file_id = "document", m["document"]["file_id"]
    item: dict[str, Any] = {"type": kind, "media": file_id}
    if m.get("caption"):
        item["caption"] = m["caption"]
        if m.get("caption_entities"):
            item["caption_entities"] = m["caption_entities"]
    return item


def card_text(msg: TelegramBotMessage, user: TelegramBotUser) -> str:
    when = msg.sent_at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M")
    lines = [
        f"📩 <b>Murojaat #{msg.bot_message_id}</b> · {when}",
        f"👤 {html.escape(user_label(user))} · <code>{user.telegram_id}</code>",
    ]
    extra = texts.FLAGS.get(user.language, "")
    if user.phone:
        extra += f"  📞 {html.escape(user.phone)}"
    if extra.strip():
        lines.append(extra.strip())
    lines.append("")
    if msg.content_type != "text":
        label = CONTENT_LABELS.get(msg.content_type, msg.content_type)
        if msg.items > 1:
            label += f" · {msg.items} ta"
        lines.append(f"<i>[{label}]</i>")
    if msg.text:
        lines.append(html.escape(msg.text[:3000]))
    lines.append("")
    if msg.status == NEW:
        lines.append("⏳ <b>Javob kutilmoqda</b>")
    else:
        at = (
            msg.answered_at.astimezone(LOCAL_TZ).strftime("%H:%M")
            if msg.answered_at
            else ""
        )
        icon = "✅ Javob berildi" if msg.status == ANSWERED else "☑️ Yopildi"
        lines.append(f"<b>{icon}</b> · {html.escape(msg.admin_name)} · {at}")
    if user.is_banned:
        lines.append("🚫 <b>User bloklangan</b>")
    return "\n".join(lines)


def _button(label: str, data: str) -> dict[str, str]:
    return {"text": label, "callback_data": data}


def card_keyboard(msg: TelegramBotMessage, user: TelegramBotUser) -> dict[str, Any]:
    rows = []
    if msg.status == NEW:
        rows.append(
            [
                _button("✍️ Javob yozish", f"r:{msg.bot_message_id}"),
                _button("✅ Yopish", f"c:{msg.bot_message_id}"),
            ]
        )
    ban = "♻️ Blokdan chiqarish" if user.is_banned else "🚫 Bloklash"
    rows.append([_button(ban, f"b:{msg.bot_message_id}")])
    return {"inline_keyboard": rows}


def lang_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [_button(label, f"lang:{code}") for code, label in texts.LANG_BUTTONS]
        ]
    }


def phone_keyboard(lang: str) -> dict[str, Any]:
    return {
        "keyboard": [
            [{"text": texts.t("share_phone", lang), "request_contact": True}],
            [{"text": texts.t("skip", lang)}],
        ],
        "resize_keyboard": True,
        "one_time_keyboard": True,
    }


def app_keyboard(lang: str) -> dict[str, Any]:
    """Salomlashuv xabari tagidagi «Ilovani yuklab olish» tugmasi."""
    return {"inline_keyboard": [[_button(texts.t("get_app", lang), "app")]]}


def is_apk(m: Msg) -> bool:
    doc = m.get("document")
    return bool(doc) and (doc.get("file_name") or "").lower().endswith(".apk")


# ------------------------------------------------------------------ #
# Bot
# ------------------------------------------------------------------ #
class SupportBot:
    def __init__(
        self,
        api: TelegramApi,
        store: BotStore,
        admin_ids: list[int],
        albums: AlbumCollector | None = None,
    ) -> None:
        self.api = api
        self.store = store
        self.admin_ids = admin_ids
        self.albums = albums or AlbumCollector()

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids

    async def send(
        self, chat_id: int, text: str, reply_to: int | None = None, **kw: Any
    ) -> dict[str, Any]:
        """HTML matn yuborish. reply_to — qaysi xabarga javob qilib."""
        return await self.api.send_message(
            chat_id, text, reply_to=reply_to, html=True, **kw
        )

    async def upsert_user(self, u: dict[str, Any]) -> TelegramBotUser:
        return await self.store.upsert_user(
            u["id"], u.get("username") or "", full_name(u)
        )

    async def copy_to(
        self, chat_id: int, msgs: list[Msg], reply_to: int | None = None
    ) -> list[int]:
        """Bitta xabarni yoki butun albomni boshqa chatga nusxalaydi."""
        if len(msgs) == 1:
            m = msgs[0]
            return [
                await self.api.copy_message(
                    chat_id, m["chat"]["id"], m["message_id"], reply_to
                )
            ]
        return await self.api.send_media_group(
            chat_id, [input_media(m) for m in msgs], reply_to
        )

    # ---- Ishga tushishda ----
    async def setup_commands(self) -> None:
        """Menyu: userlarga /start /yuklash /lang (o'z tilida), adminlarga o'z buyruqlari."""
        for lang, cmds in texts.USER_COMMANDS.items():
            await self.api.set_my_commands(cmds, language_code=lang)
        await self.api.set_my_commands(texts.USER_COMMANDS["uz"])
        for admin_id in self.admin_ids:
            try:
                await self.api.set_my_commands(ADMIN_COMMANDS, chat_id=admin_id)
            except TelegramError:
                logger.warning("Admin %s hali botga /start bosmagan", admin_id)

    # ---- Update tarqatish ----
    async def handle_update(self, update: dict[str, Any]) -> None:
        try:
            if "message" in update:
                await self.on_message(update["message"])
            elif "callback_query" in update:
                await self.on_callback(update["callback_query"])
        except Exception:
            logger.exception("Update'ni qayta ishlashda xato")

    async def on_message(self, m: Msg) -> None:
        if m.get("chat", {}).get("type") != "private" or "from" not in m:
            return
        uid = m["from"]["id"]
        admin = self.is_admin(uid)
        cmd = command_of(m)

        if cmd == "start":
            await self.on_start(m)
        elif cmd == "lang" and not admin:
            await self.upsert_user(m["from"])
            await self.api.send_message(
                m["chat"]["id"], texts.CHOOSE_LANG, reply_markup=lang_keyboard()
            )
        # Ilova so'rovi adminlarga karta bo'lib ketmasligi uchun umumiy oqimdan OLDIN
        elif cmd in APP_COMMANDS or m.get("text") in texts.GET_APP_TEXTS:
            await self.request_apk(m["chat"]["id"], m["from"])
        elif cmd == "cancel" and admin:
            await self.store.set_reply_target(uid, None)
            await self.send(m["chat"]["id"], "Bekor qilindi.")
        elif cmd == "pending" and admin:
            await self.on_pending(m)
        else:
            ctype = content_type(m)
            if ctype == "unsupported":
                if not admin:
                    user = await self.upsert_user(m["from"])
                    await self.api.send_message(
                        m["chat"]["id"], texts.t("unsupported", user.language)
                    )
                return
            if ctype is None:
                return
            handler = self.handle_admin if admin else self.handle_user
            if m.get("media_group_id"):
                self.albums.add(m, handler)  # albom — qismlar yig'ilgach bir martada
            else:
                await handler([m])

    async def on_start(self, m: Msg) -> None:
        chat_id = m["chat"]["id"]
        if self.is_admin(m["from"]["id"]):
            await self.send(
                chat_id,
                "👋 Siz adminsiz. Murojaatlar shu yerga keladi.\n\n"
                "/pending — javob kutayotganlar\n/cancel — javob yozishni bekor qilish\n"
                "/yuklash — userlarga ketadigan APK ni tekshirish\n\n"
                "📲 Yangi APK: faylni shu chatga tashlang (Reply qilmasdan) — userlarga shu yuboriladi.",
            )
            return
        user = await self.upsert_user(m["from"])
        if user.reg_step == STEP_DONE:
            await self.set_user_commands(user)
            await self.greet(chat_id, m["from"], user.language)
        else:
            await self.continue_registration(user, m)

    async def on_pending(self, m: Msg) -> None:
        rows, total = await self.store.pending(limit=20)
        if not total:
            await self.send(m["chat"]["id"], "🎉 Javob kutayotgan murojaat yo'q.")
            return
        lines = []
        for msg, user in rows:
            preview = html.escape(msg.text[:60]) or CONTENT_LABELS.get(
                msg.content_type, msg.content_type
            )
            lines.append(
                f"#{msg.bot_message_id} · {html.escape(user_label(user))}: {preview}"
            )
        await self.send(
            m["chat"]["id"],
            f"⏳ <b>Javob kutayotganlar: {total}</b>\n\n" + "\n".join(lines),
        )

    # ---- Ro'yxatdan o'tish ----
    async def greet(self, chat_id: int, from_user: dict[str, Any], lang: str) -> None:
        await self.api.send_message(
            chat_id,
            texts.t("greeting", lang, name=first_name(from_user)),
            reply_markup=app_keyboard(lang),
        )

    async def set_user_commands(self, user: TelegramBotUser) -> None:
        """Menyudagi buyruqlar izohini shu userga uning tilida o'rnatadi."""
        cmds = texts.USER_COMMANDS.get(user.language) or texts.USER_COMMANDS["uz"]
        try:
            await self.api.set_my_commands(cmds, chat_id=user.telegram_id)
        except TelegramError as exc:
            logger.warning("Menyuni o'rnatib bo'lmadi (%s): %s", user.telegram_id, exc)

    async def ask_phone(self, chat_id: int, lang: str) -> None:
        await self.api.send_message(
            chat_id, texts.t("ask_phone", lang), reply_markup=phone_keyboard(lang)
        )

    async def finish_registration(
        self, user: TelegramBotUser, m: Msg, phone: str | None
    ) -> None:
        fields: dict[str, Any] = {"reg_step": STEP_DONE}
        if phone is not None:
            fields["phone"] = phone
        await self.store.update_user(user.id, **fields)
        chat_id = m["chat"]["id"]
        # Telefon klaviaturasini olib tashlaymiz, keyin salom + yuklab olish tugmasi
        await self.api.send_message(
            chat_id,
            texts.t("registered", user.language),
            reply_markup={"remove_keyboard": True},
        )
        await self.greet(chat_id, m["from"], user.language)

    async def continue_registration(self, user: TelegramBotUser, m: Msg) -> None:
        """Ro'yxatdan o'tmagan user nima yozsa ham — qolgan bosqichini davom ettiramiz."""
        chat_id = m["chat"]["id"]
        if user.reg_step in ("", STEP_LANG) or not user.language:
            await self.api.send_message(
                chat_id, texts.CHOOSE_LANG, reply_markup=lang_keyboard()
            )
            return
        lang = user.language
        contact = m.get("contact")
        if contact:
            if contact.get("user_id") != m["from"]["id"]:
                await self.api.send_message(
                    chat_id,
                    texts.t("not_own_phone", lang),
                    reply_markup=phone_keyboard(lang),
                )
                return
            phone = str(contact.get("phone_number", ""))
            await self.finish_registration(
                user, m, phone if phone.startswith("+") else f"+{phone}"
            )
        elif m.get("text") in texts.SKIP_TEXTS:
            await self.finish_registration(user, m, None)
        else:
            await self.ask_phone(chat_id, lang)

    async def on_lang(self, c: dict[str, Any]) -> None:
        code = c["data"].split(":", 1)[1]
        if code not in texts.FLAGS:
            await self.api.answer_callback(c["id"])
            return
        user = await self.upsert_user(c["from"])
        step = STEP_PHONE if user.reg_step in ("", STEP_LANG) else user.reg_step
        await self.store.update_user(user.id, language=code, reg_step=step)
        user.language, user.reg_step = code, step
        if not self.is_admin(user.telegram_id):
            await self.set_user_commands(user)
        await self.api.answer_callback(c["id"])
        message = c.get("message") or {}
        chat_id = message.get("chat", {}).get("id", c["from"]["id"])
        try:
            await self.api.edit_message_text(
                chat_id, message.get("message_id", 0), texts.t("lang_saved", code)
            )
        except TelegramError:
            pass
        if step == STEP_PHONE:
            await self.ask_phone(chat_id, code)

    # ---- Ilova (APK) ----
    # Admin APK ni botga tashlaydi, bot uning file_id sini bazaga saqlaydi va
    # userlarga shu file_id bilan yuboradi. Fayl Telegram serverida turadi.
    async def save_apk(self, m: Msg) -> None:
        doc = m["document"]
        await self.store.set_apk(
            {
                "file_id": doc["file_id"],
                "file_name": doc.get("file_name", ""),
                "file_size": doc.get("file_size", 0),
                "set_by": m["from"].get("first_name") or str(m["from"]["id"]),
                "set_at": get_utc_now().astimezone(LOCAL_TZ).strftime("%d.%m.%Y %H:%M"),
            }
        )
        mb = (doc.get("file_size") or 0) / 1024 / 1024
        await self.send(
            m["chat"]["id"],
            f"✅ Yangi APK saqlandi: <b>{html.escape(doc.get('file_name', ''))}</b> ({mb:.1f} MB).\n"
            "Endi userlar /yuklash bosganda shu fayl yuboriladi. Tekshirish: /yuklash",
            reply_to=m["message_id"],
        )

    async def request_apk(self, chat_id: int, from_user: dict[str, Any]) -> None:
        """Buyruq, menyu yoki tugma orqali kelgan so'rov — bloklanganga yubormaymiz."""
        user = await self.upsert_user(from_user)
        if user.is_banned:
            await self.api.send_message(chat_id, texts.t("banned", user.language))
            return
        apk = await self.store.get_apk()
        if apk:
            try:
                await self.api.send_document(
                    chat_id, apk["file_id"], texts.t("apk_caption", user.language)
                )
                return
            except TelegramError as exc:
                logger.error("Saqlangan APK (file_id) yuborilmadi: %s", exc)
        else:
            logger.warning("APK yo'q: adminlar hali botga .apk tashlamagan")
        await self.api.send_message(chat_id, texts.t("apk_missing", user.language))

    # ---- User -> admin ----
    async def handle_user(self, msgs: list[Msg]) -> None:
        first = msgs[0]
        chat_id = first["chat"]["id"]
        user = await self.upsert_user(first["from"])
        if user.is_banned:
            await self.api.send_message(chat_id, texts.t("banned", user.language))
            return
        if user.reg_step != STEP_DONE:
            await self.continue_registration(user, first)
            return

        had_pending = await self.store.has_pending(user.id)
        ctype, text, count = summarize(msgs)
        msg = await self.store.create_message(
            user.id, direction=IN, status=NEW, content_type=ctype,
            text=text, items=count, user_msg_id=first["message_id"],
        )  # fmt: skip

        for admin_id in self.admin_ids:
            cards: list[Card] = []
            try:
                reply_to = None
                if ctype != "text":
                    # Avval media (albom bo'lsa — albomligicha), karta unga reply bo'ladi
                    ids = await self.copy_to(admin_id, msgs)
                    cards += [Card(admin_id, i, is_card=False) for i in ids]
                    reply_to = ids[0]
                card = await self.send(
                    admin_id, card_text(msg, user), reply_to=reply_to,
                    reply_markup=card_keyboard(msg, user),
                )  # fmt: skip
                cards.append(Card(admin_id, int(card["message_id"])))
            except TelegramError as exc:
                logger.error("Admin %s ga yuborib bo'lmadi: %s", admin_id, exc)
            await self.store.add_cards(msg.id, cards)

        # Ketma-ket yozsa, "qabul qilindi" faqat bir marta
        if not had_pending:
            await self.send(
                chat_id,
                texts.t("received", user.language),
                reply_to=first["message_id"],
            )

    # ---- Admin -> user ----
    async def handle_admin(self, msgs: list[Msg]) -> None:
        first = msgs[0]
        target = None
        # 1-usul: kartaga (yoki media nusxasiga) Telegram'da Reply
        replied = first.get("reply_to_message")
        if replied:
            target = await self.store.find_by_card(
                first["chat"]["id"], replied["message_id"]
            )
        # 2-usul: avval "✍️ Javob yozish" bosilgan
        if target is None:
            target = await self.store.reply_target(first["from"]["id"])
        # Hech kimga javob emas, shunchaki .apk tashlandi — bu yangi ilova versiyasi
        if target is None and len(msgs) == 1 and is_apk(first):
            await self.save_apk(first)
            return
        if target is None:
            await self.send(
                first["chat"]["id"],
                "Kimga javob? Kartadagi <b>✍️ Javob yozish</b> tugmasini bosing "
                "yoki kartaga <b>Reply</b> qilib yozing.",
                reply_to=first["message_id"],
            )
            return
        await self.send_answer(msgs, *target)

    async def send_answer(
        self, msgs: list[Msg], target: TelegramBotMessage, user: TelegramBotUser
    ) -> None:
        first = msgs[0]
        admin_name = first["from"].get("first_name") or "Admin"
        try:
            await self.copy_to(user.telegram_id, msgs, reply_to=target.user_msg_id)
            delivered = True
        except TelegramError as exc:
            logger.warning("Userga yetmadi: %s", exc)
            delivered = False

        ctype, text, count = summarize(msgs)
        await self.store.create_message(
            user.id, direction=OUT, status=SENT if delivered else FAILED,
            content_type=ctype, text=text, items=count, admin_name=admin_name,
        )  # fmt: skip
        # Bitta bosish = bitta javob (adashib boshqa xabar ketib qolmasin)
        await self.store.set_reply_target(first["from"]["id"], None)

        if not delivered:
            await self.send(
                first["chat"]["id"],
                "⚠️ Javob yetkazilmadi — user botni bloklagan bo'lishi mumkin.",
                reply_to=first["message_id"],
            )
            return

        # Userning javob kutayotgan BARCHA xabarlari yopiladi
        answered = await self.store.answer_pending(user.id, admin_name)
        await self.update_cards(answered, user)
        await self.send(
            first["chat"]["id"],
            f"✅ Javob yuborildi: {html.escape(user_label(user))}",
            reply_to=first["message_id"],
        )

    async def update_cards(
        self, msgs: list[TelegramBotMessage], user: TelegramBotUser
    ) -> None:
        """Barcha adminlardagi kartalarni yangi holatga o'tkazadi."""
        by_id = {m.id: m for m in msgs}
        for card in await self.store.cards_of(list(by_id)):
            msg = by_id[card.message_id]
            try:
                await self.api.edit_message_text(
                    card.admin_chat_id, card.card_msg_id, card_text(msg, user),
                    reply_markup=card_keyboard(msg, user), html=True,
                )  # fmt: skip
            except TelegramError as exc:
                if "not modified" not in exc.description:
                    logger.warning("Kartani yangilab bo'lmadi: %s", exc)

    # ---- Tugmalar ----
    async def on_callback(self, c: dict[str, Any]) -> None:
        data = c.get("data") or ""
        if data.startswith("lang:"):
            await self.on_lang(c)
            return
        chat_id = (c.get("message") or {}).get("chat", {}).get("id", c["from"]["id"])
        if data == "app":
            await self.api.answer_callback(c["id"])
            await self.request_apk(chat_id, c["from"])
            return
        if not self.is_admin(c["from"]["id"]):
            await self.api.answer_callback(c["id"])
            return
        action, _, arg = data.partition(":")
        found = await self.store.get_message(int(arg)) if arg.isdigit() else None
        if found is None:
            await self.api.answer_callback(c["id"], "Xabar topilmadi")
            return
        msg, user = found
        admin_name = c["from"].get("first_name") or "Admin"

        if action == "r":
            await self.store.set_reply_target(c["from"]["id"], msg.id)
            await self.api.answer_callback(c["id"])
            await self.send(
                chat_id,
                f"✍️ <b>{html.escape(user_label(user))}</b> ga javobingizni yozing "
                "(matn, rasm, albom, fayl, ovoz...).\n/cancel — bekor qilish",
                reply_to=(c.get("message") or {}).get("message_id"),
            )
        elif action == "c":
            closed = await self.store.close_message(msg.id, admin_name)
            await self.update_cards([closed or msg], user)
            await self.api.answer_callback(
                c["id"], "Yopildi" if closed else "Allaqachon yopilgan"
            )
        elif action == "b":
            user.is_banned = not user.is_banned
            await self.store.update_user(user.id, is_banned=user.is_banned)
            await self.update_cards([msg], user)
            await self.api.answer_callback(
                c["id"], "Bloklandi" if user.is_banned else "Blokdan chiqarildi"
            )
        else:
            await self.api.answer_callback(c["id"])
