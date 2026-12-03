"""Telegram albomni (bir nechta rasm/video) har biri alohida xabar qilib
yuboradi, ularda faqat umumiy media_group_id bo'ladi. Qismlarni qisqa vaqt
yig'ib turamiz va keyin BITTA guruh qilib qayta ishlaymiz."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from loggers import get_logger

logger = get_logger(__name__)

Handler = Callable[[list[dict[str, Any]]], Awaitable[None]]


class AlbumCollector:
    def __init__(self, delay: float = 1.5) -> None:
        self.delay = delay
        self._parts: dict[str, list[dict[str, Any]]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def add(self, message: dict[str, Any], handler: Handler) -> None:
        key = f"{message['chat']['id']}:{message['media_group_id']}"
        self._parts.setdefault(key, []).append(message)
        # Har yangi qism kelganda kutishni qaytadan boshlaymiz
        old = self._tasks.get(key)
        if old:
            old.cancel()
        self._tasks[key] = asyncio.create_task(self._flush_later(key, handler))

    async def _flush_later(self, key: str, handler: Handler) -> None:
        await asyncio.sleep(self.delay)
        self._tasks.pop(key, None)
        parts = sorted(self._parts.pop(key, []), key=lambda m: m["message_id"])
        if not parts:
            return
        try:
            await handler(parts)
        except Exception:
            logger.exception("Albomni qayta ishlashda xato")

    async def drain(self) -> None:
        """To'xtashdan oldin yig'ilib turgan albomlarni ham qayta ishlaydi."""
        tasks = list(self._tasks.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
