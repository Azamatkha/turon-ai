"""Ikki provayderli klient: asosiy (masalan vLLM) ishlamasa — zaxira (Ollama).

.env:  AI_PROVIDER=vllm  AI_FALLBACK_PROVIDER=ollama

Asosiy server xato bersa (ulanib bo'lmadi, timeout, 5xx, model yo'q...),
o'sha so'rov darhol zaxira serverga yuboriladi. Keyin FALLBACK_COOLDOWN
soniya davomida asosiy server umuman so'ralmaydi — har savolda avval
o'lik serverni kutib vaqt yo'qotmaslik uchun. Muddat tugagach asosiy server
yana sinab ko'riladi; javob bersa, logga "tiklandi" yoziladi.
"""

from collections.abc import AsyncIterator
import time
from typing import Any

from loggers import get_logger
from src.core.ai.interfaces import BaseAIClient
from src.core.ai.schemas import CallResult, DiagnosticResponse, TextGenResult, ToolTurn
from src.core.errors.exceptions import InfrastructureException
from src.core.patterns.singleton import singleton

logger = get_logger(__name__)

# Asosiy server yiqilgandan keyin shuncha soniya to'g'ridan-to'g'ri zaxiraga
FALLBACK_COOLDOWN = 60.0


@singleton
class FallbackAIClient(BaseAIClient):
    def __init__(
        self,
        primary: BaseAIClient,
        secondary: BaseAIClient,
        primary_name: str = "asosiy",
        secondary_name: str = "zaxira",
    ) -> None:
        self.primary = primary
        self.secondary = secondary
        self.primary_name = primary_name
        self.secondary_name = secondary_name
        # Shu vaqtgacha asosiy server so'ralmaydi (time.monotonic)
        self._down_until = 0.0
        self._was_down = False

    # ----- holat ----- #
    def _primary_ok(self) -> bool:
        return time.monotonic() >= self._down_until

    def _trip(self, exc: Exception) -> None:
        self._down_until = time.monotonic() + FALLBACK_COOLDOWN
        logger.warning(
            "%s LLM ishlamadi (%s) — %d s davomida %s ishlatiladi",
            self.primary_name,
            exc,
            int(FALLBACK_COOLDOWN),
            self.secondary_name,
        )
        self._was_down = True

    def _recovered(self) -> None:
        if self._was_down:
            logger.info("%s LLM tiklandi — yana u ishlatilmoqda", self.primary_name)
            self._was_down = False

    async def _run(self, method: str, *args: Any, **kwargs: Any) -> tuple[Any, bool]:
        """(natija, zaxira_ishlatildimi)."""
        if self._primary_ok():
            try:
                result = await getattr(self.primary, method)(*args, **kwargs)
                self._recovered()
                return result, False
            except InfrastructureException as exc:
                self._trip(exc)
        return await getattr(self.secondary, method)(*args, **kwargs), True

    @property
    def active(self) -> BaseAIClient:
        return self.primary if self._primary_ok() else self.secondary

    # ----- interface ----- #
    async def generate_text(self, prompt: str, **kwargs: Any) -> str:
        result, _ = await self._run("generate_text", prompt, **kwargs)
        return str(result)

    async def generate_text_with_usage(self, prompt: str, **kwargs: Any) -> TextGenResult:
        result, _ = await self._run("generate_text_with_usage", prompt, **kwargs)
        return result  # type: ignore[no-any-return]

    async def generate_json(
        self,
        prompt: str | list[dict[str, Any]],
        schema: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> CallResult:
        result, used = await self._run("generate_json", prompt, schema, **kwargs)
        if used:
            result = result.model_copy(update={"fallback_used": True})
        return result  # type: ignore[no-any-return]

    async def chat_tools(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs: Any
    ) -> ToolTurn:
        result, _ = await self._run("chat_tools", messages, tools, **kwargs)
        return result  # type: ignore[no-any-return]

    async def read_image(self, image_png: bytes, **kwargs: Any) -> TextGenResult:
        result, _ = await self._run("read_image", image_png, **kwargs)
        return result  # type: ignore[no-any-return]

    async def stream_generate(self, prompt: str, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        """Oqim: asosiy server birinchi bo'lakni berishdan OLDIN yiqilsa —
        zaxiraga o'tiladi. Matn chiqa boshlagandan keyin uzilsa — xato
        yuqoriga ketadi (yarim javobni boshqa model davom ettirmaydi)."""
        if self._primary_ok():
            started = False
            try:
                async for event in self.primary.stream_generate(prompt, **kwargs):
                    started = True
                    yield event
                self._recovered()
                return
            except InfrastructureException as exc:
                if started:
                    raise
                self._trip(exc)
        async for event in self.secondary.stream_generate(prompt, **kwargs):
            yield event

    async def ping(self) -> DiagnosticResponse:
        """Diagnostika: asosiy ishlamasa — zaxira tekshiriladi va
        `fallback_used=True` bilan qaytadi (admin qaysi biri ishlayotganini ko'radi)."""
        res = await self.primary.ping()
        if res.ok:
            self._recovered()
            return res
        backup = await self.secondary.ping()
        return backup.model_copy(
            update={
                "fallback_used": True,
                "attempts": list(res.attempts) + list(backup.attempts),
                "model_chain": list(res.model_chain) + list(backup.model_chain),
                "total_attempts": res.total_attempts + backup.total_attempts,
            }
        )

    async def supports_vision(self) -> bool:
        return await self.active.supports_vision()

    async def context_window(self) -> int | None:
        return await self.active.context_window()
