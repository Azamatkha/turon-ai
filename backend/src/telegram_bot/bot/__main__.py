"""Telegram yordam botini ishga tushirish (long polling).

    python -m src.telegram_bot.bot

Alohida konteynerda (docker-compose: telegram_bot) BITTA nusxada ishlaydi:
bitta token bilan ikki bot bir vaqtda polling qila olmaydi (409 Conflict).
Shuning uchun API (gunicorn, 4 worker) ichiga qo'yilmagan.
"""

import asyncio
import signal
import sys

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from loggers import get_logger
from src.main.config import config
from src.telegram_bot.bot.api import TelegramApi, TelegramError
from src.telegram_bot.bot.handlers import SupportBot
from src.telegram_bot.bot.store import BotStore

logger = get_logger(__name__)

# Tarmoq/Telegram xatosida qayta urinish oralig'i (soniya), eng ko'pi
MAX_BACKOFF = 60


async def poll(bot: SupportBot, stop: asyncio.Event) -> None:
    # offset=0 — bot o'chiq paytda kelgan xabarlar ham qayta ishlanadi
    # (Telegram ularni 24 soatgacha saqlaydi)
    offset, backoff = 0, 1
    stopping = asyncio.create_task(stop.wait())
    while not stop.is_set():
        # Long polling 25 soniya kutadi — to'xtash signali kelsa, kutmasdan chiqamiz
        fetch = asyncio.create_task(bot.api.get_updates(offset))
        await asyncio.wait({fetch, stopping}, return_when=asyncio.FIRST_COMPLETED)
        if stop.is_set():
            fetch.cancel()
            break
        try:
            updates = fetch.result()
            backoff = 1
        except TelegramError as exc:
            if exc.code == 409:
                logger.error("Boshqa bot nusxasi shu token bilan ishlayapti (409)")
            else:
                logger.warning("getUpdates xatosi: %s", exc)
            await sleep_or_stop(stop, backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)
            continue
        for update in updates:
            offset = max(offset, int(update["update_id"]) + 1)
            await bot.handle_update(update)


async def sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def start(bot: SupportBot, store: BotStore, stop: asyncio.Event) -> bool:
    """Ishga tushish qadamlari. Baza (migratsiya hali o'tmagan) yoki Telegram
    tayyor bo'lmasa — yiqilmasdan, oraliq bilan qayta uriniladi."""
    backoff = 2
    while not stop.is_set():
        try:
            await store.sync_number_sequence()
            await bot.api.call("deleteWebhook", drop_pending_updates=False)
            await bot.setup_commands()
            me = await bot.api.call("getMe")
            logger.info("@%s ishga tushdi", me.get("username"))
            return True
        except Exception as exc:
            logger.warning("Bot ishga tushmadi (%s), qayta urinamiz", exc)
            await sleep_or_stop(stop, backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)
    return False


async def main() -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows'da lokal ishga tushirilganda
            pass

    settings = config.telegram_bot
    if not settings.TELEGRAM_BOT_TOKEN or not settings.admin_ids:
        # Konteyner qayta-qayta yiqilib turmasin: sozlanmagan bo'lsa jim kutadi
        logger.warning(
            "TELEGRAM_BOT_TOKEN yoki TELEGRAM_BOT_ADMIN_IDS berilmagan — bot o'chiq"
        )
        await stop.wait()
        return 0

    engine = create_async_engine(config.postgres.dsn_async, pool_size=5)
    api = TelegramApi(settings.TELEGRAM_BOT_TOKEN, settings.TELEGRAM_BOT_PROXY)
    store = BotStore(async_sessionmaker(bind=engine, expire_on_commit=False))
    bot = SupportBot(api, store, settings.admin_ids)
    try:
        if await start(bot, store, stop):
            await poll(bot, stop)
            await bot.albums.drain()
    finally:
        await api.close()
        await engine.dispose()
    logger.info("Bot to'xtadi")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
