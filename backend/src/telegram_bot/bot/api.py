"""Telegram Bot API uchun yupqa async mijoz (httpx ustida).

Bot faqat o'nga yaqin metod ishlatadi, fayllar ham faqat file_id orqali
yuboriladi — shuning uchun alohida kutubxona (va uning aiohttp'i) shart emas.
Update'lar oddiy dict bo'lib qoladi.
"""

from typing import Any

import httpx

API_URL = "https://api.telegram.org/bot{token}/{method}"
# getUpdates kutish vaqti; HTTP timeout undan biroz uzun bo'lishi kerak
LONG_POLL = 25


class TelegramError(Exception):
    def __init__(self, method: str, code: int, description: str) -> None:
        super().__init__(f"{method}: {code} {description}")
        self.code = code
        self.description = description


def reply_params(message_id: int | None) -> dict[str, Any] | None:
    """Javob qaysi xabarga reply bo'lishi; asl xabar o'chirilgan bo'lsa ham yuboriladi."""
    if not message_id:
        return None
    return {"message_id": message_id, "allow_sending_without_reply": True}


class TelegramApi:
    def __init__(self, token: str, proxy: str = "") -> None:
        self._token = token
        self._client = httpx.AsyncClient(
            proxy=proxy or None, timeout=httpx.Timeout(LONG_POLL + 15, connect=10)
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def call(self, method: str, **params: Any) -> Any:
        # None qiymatlar yuborilmaydi — Telegram ularni "bo'sh" deb tushunmaydi
        body = {k: v for k, v in params.items() if v is not None}
        url = API_URL.format(token=self._token, method=method)
        try:
            resp = await self._client.post(url, json=body)
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            # Tokenli URL logga tushmasin — faqat xato turi
            raise TelegramError(method, 0, type(exc).__name__) from None
        if not data.get("ok"):
            raise TelegramError(
                method, int(data.get("error_code") or 0), str(data.get("description"))
            )
        return data.get("result")

    # ---- Bot ishlatadigan metodlar ----
    async def get_updates(self, offset: int) -> list[dict[str, Any]]:
        return await self.call(
            "getUpdates",
            offset=offset,
            timeout=LONG_POLL,
            allowed_updates=["message", "callback_query"],
        )

    async def send_message(
        self,
        chat_id: int,
        text: str,
        reply_to: int | None = None,
        reply_markup: dict[str, Any] | None = None,
        html: bool = False,
    ) -> dict[str, Any]:
        return await self.call(
            "sendMessage",
            chat_id=chat_id,
            text=text,
            parse_mode="HTML" if html else None,
            reply_parameters=reply_params(reply_to),
            reply_markup=reply_markup,
        )

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        html: bool = False,
    ) -> Any:
        return await self.call(
            "editMessageText",
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            parse_mode="HTML" if html else None,
            reply_markup=reply_markup,
        )

    async def copy_message(
        self, chat_id: int, from_chat_id: int, message_id: int, reply_to: int | None
    ) -> int:
        result = await self.call(
            "copyMessage",
            chat_id=chat_id,
            from_chat_id=from_chat_id,
            message_id=message_id,
            reply_parameters=reply_params(reply_to),
        )
        return int(result["message_id"])

    async def send_media_group(
        self, chat_id: int, media: list[dict[str, Any]], reply_to: int | None
    ) -> list[int]:
        result = await self.call(
            "sendMediaGroup",
            chat_id=chat_id,
            media=media,
            reply_parameters=reply_params(reply_to),
        )
        return [int(m["message_id"]) for m in result]

    async def send_document(self, chat_id: int, file_id: str, caption: str) -> Any:
        return await self.call(
            "sendDocument",
            chat_id=chat_id,
            document=file_id,
            caption=caption,
            parse_mode="HTML",
        )

    async def answer_callback(self, callback_id: str, text: str | None = None) -> Any:
        return await self.call(
            "answerCallbackQuery", callback_query_id=callback_id, text=text
        )

    async def set_my_commands(
        self,
        commands: list[tuple[str, str]],
        chat_id: int | None = None,
        language_code: str | None = None,
    ) -> Any:
        return await self.call(
            "setMyCommands",
            commands=[{"command": c, "description": d} for c, d in commands],
            scope={"type": "chat", "chat_id": chat_id} if chat_id else None,
            language_code=language_code,
        )
