"""Noutbukdagi aihelp botining bazasini (SQLite) Postgres'ga bir marta ko'chirish.

Userlar va xabarlar sync orqali allaqachon bor — skript ularni yana bir bor
yangilaydi (oxirgi sync'dan keyingi xabarlar ham tushsin) va sync bermagan
narsalarni qo'shadi: userdagi xabar ID (reply uchun), adminlarga ketgan
kartalar, "Javob yozish" holati va APK file_id. Qayta ishga tushirish xavfsiz.

Ishlatish (app konteyneri ichida, avval noutbuk botini TO'XTATING):

    python -m scripts.import_aihelp_sqlite /tmp/aihelp/db.sqlite3 --apk /tmp/aihelp/apk.json --dry-run
    python -m scripts.import_aihelp_sqlite /tmp/aihelp/db.sqlite3 --apk /tmp/aihelp/apk.json
"""

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.main.config import config
from src.telegram_bot.models import (
    MESSAGE_NUMBER_SEQ,
    TelegramBotAdminCard,
    TelegramBotAdminState,
    TelegramBotMessage,
    TelegramBotSetting,
)
from src.telegram_bot.repositories import (
    TelegramBotMessageRepository,
    TelegramBotUserRepository,
)

APK_KEY = "apk"


@dataclass
class AihelpDump:
    users: list[dict[str, Any]] = field(default_factory=list)
    # telegram_id bilan — Postgres'dagi user_id keyin topiladi
    messages: list[dict[str, Any]] = field(default_factory=list)
    # bot_message_id bilan
    cards: list[dict[str, Any]] = field(default_factory=list)
    states: list[dict[str, Any]] = field(default_factory=list)


def _dt(value: str | None) -> datetime | None:
    """Django SQLite'da vaqtni UTC'da, timezone'siz matn qilib saqlaydi."""
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def read_sqlite(path: Path) -> AihelpDump:
    """aihelp (Django) bazasini o'qiydi. Faylga yozmaydi."""
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        dump = AihelpDump()
        tg_by_pk: dict[int, int] = {}
        for r in conn.execute("SELECT * FROM support_telegramuser"):
            tg_by_pk[r["id"]] = r["telegram_id"]
            dump.users.append(
                {
                    "telegram_id": r["telegram_id"],
                    "username": r["username"] or "",
                    "full_name": r["full_name"] or "",
                    "language": r["language"] or "",
                    "phone": r["phone"] or "",
                    "reg_step": r["reg_step"] or "",
                    "is_banned": bool(r["is_banned"]),
                    "first_seen_at": _dt(r["created_at"]),
                    "last_message_at": _dt(r["last_message_at"]),
                }
            )
        for r in conn.execute("SELECT * FROM support_message ORDER BY id"):
            dump.messages.append(
                {
                    "bot_message_id": r["id"],
                    "telegram_id": tg_by_pk[r["user_id"]],
                    "direction": r["direction"],
                    "status": r["status"],
                    "content_type": r["content_type"],
                    "items": r["items"],
                    "text": r["text"] or "",
                    "user_msg_id": r["user_msg_id"],
                    "admin_name": r["admin_name"] or "",
                    "sent_at": _dt(r["created_at"]),
                    "answered_at": _dt(r["answered_at"]),
                }
            )
        for r in conn.execute("SELECT * FROM support_admincard"):
            dump.cards.append(
                {
                    "bot_message_id": r["message_id"],
                    "admin_chat_id": r["admin_chat_id"],
                    "card_msg_id": r["card_msg_id"],
                    "is_card": bool(r["is_card"]),
                }
            )
        for r in conn.execute("SELECT * FROM support_adminstate"):
            dump.states.append(
                {"admin_id": r["admin_id"], "bot_message_id": r["reply_to_id"]}
            )
        return dump
    finally:
        conn.close()


def read_apk(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if data.get("file_id") else None


async def write_dump(
    session: AsyncSession, dump: AihelpDump, apk: dict[str, Any] | None
) -> dict[str, int]:
    """Hammasini bitta tranzaksiyada yozadi (commit chaqiruvchida)."""
    user_ids = await TelegramBotUserRepository().upsert_many(session, dump.users)

    rows = [
        {
            **{k: v for k, v in m.items() if k != "telegram_id"},
            "user_id": user_ids[m["telegram_id"]],
        }
        for m in dump.messages
    ]
    await TelegramBotMessageRepository().upsert_many(session, rows)

    numbers = [m["bot_message_id"] for m in dump.messages] + [
        s["bot_message_id"] for s in dump.states if s["bot_message_id"]
    ]
    result = await session.execute(
        select(TelegramBotMessage.bot_message_id, TelegramBotMessage.id).where(
            TelegramBotMessage.bot_message_id.in_(numbers or [-1])
        )
    )
    msg_ids = dict(result.all())

    cards = [
        {
            "message_id": msg_ids[c["bot_message_id"]],
            "admin_chat_id": c["admin_chat_id"],
            "card_msg_id": c["card_msg_id"],
            "is_card": c["is_card"],
        }
        for c in dump.cards
        if c["bot_message_id"] in msg_ids
    ]
    if cards:
        await session.execute(
            insert(TelegramBotAdminCard)
            .values(cards)
            .on_conflict_do_nothing(
                index_elements=[
                    TelegramBotAdminCard.admin_chat_id,
                    TelegramBotAdminCard.card_msg_id,
                ]
            )
        )

    for s in dump.states:
        stmt = insert(TelegramBotAdminState).values(
            admin_id=s["admin_id"], reply_to_id=msg_ids.get(s["bot_message_id"])
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[TelegramBotAdminState.admin_id],
                set_={"reply_to_id": stmt.excluded.reply_to_id},
            )
        )

    if apk:
        stmt = insert(TelegramBotSetting).values(
            key=APK_KEY, value=json.dumps(apk, ensure_ascii=False)
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[TelegramBotSetting.key],
                set_={"value": stmt.excluded.value},
            )
        )

    # Yangi murojaatlar raqami eng kattasidan keyin davom etsin
    await session.execute(
        text(
            f"SELECT setval('{MESSAGE_NUMBER_SEQ.name}', "
            "(SELECT COALESCE(MAX(bot_message_id), 0) + 1 FROM telegram_bot_messages), false)"
        )
    )
    return {
        "users": len(dump.users),
        "messages": len(rows),
        "cards": len(cards),
        "states": len(dump.states),
        "apk": 1 if apk else 0,
    }


async def main(db_path: Path, apk_path: Path | None, dry_run: bool) -> int:
    try:
        dump = read_sqlite(db_path)
        apk = read_apk(apk_path)
    except (OSError, sqlite3.Error, KeyError, ValueError) as exc:
        print(f"XATO: faylni o'qib bo'lmadi: {exc}", file=sys.stderr)
        return 1
    # Shaxsiy ma'lumot chiqarilmaydi — faqat sonlar
    print(
        f"SQLite: {len(dump.users)} user, {len(dump.messages)} xabar, "
        f"{len(dump.cards)} karta, {len(dump.states)} holat, APK: {'bor' if apk else 'yoq'}"
    )
    if dry_run:
        print("Bazaga hech narsa yozilmadi (--dry-run).")
        return 0

    engine = create_async_engine(config.postgres.dsn_async)
    try:
        async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
            report = await write_dump(session, dump, apk)
            await session.commit()
    finally:
        await engine.dispose()
    print("Yozildi: " + ", ".join(f"{k}={v}" for k, v in report.items()))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="aihelp SQLite → Postgres")
    parser.add_argument("db", type=Path, help="db.sqlite3 yo'li")
    parser.add_argument("--apk", type=Path, default=None, help="apk.json yo'li")
    parser.add_argument("--dry-run", action="store_true", help="bazaga yozmaslik")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.db, args.apk, args.dry_run)))
