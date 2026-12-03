"""Matn -> vektor (bge-m3) OpenAI-mos /v1/embeddings orqali.

Chat klientidan alohida: chat matn YOZADI, embedding matnni O'LCHAYDI.
vLLM'da embedding serveri alohida portda (EMBEDDING_BASE_URL) va API-kalit
talab qiladi; eski Ollama'da — chat bilan bir server (OLLAMA_BASE_URL).
Klass nomi (OllamaEmbedder) ko'p joyda import qilingani uchun saqlandi.
"""

from collections.abc import Callable
import time
from typing import Any

from fastapi import Depends
import httpx

from loggers import get_logger
from src.core.ai.clients.ollama import ollama_error_message
from src.core.ai.clients.openai_compat import openai_error_message
from src.core.errors.exceptions import InfrastructureException
from src.core.http.dependencies import get_http_client
from src.main.config import config

logger = get_logger(__name__)


# Asosiy embedding serveri yiqilgandan keyin shu vaqtgacha (time.monotonic)
# to'g'ridan-to'g'ri zaxiraga boriladi — har so'rovda o'lik serverni kutmaslik uchun
_EMB_DOWN_UNTIL = 0.0
EMB_FALLBACK_COOLDOWN = 60.0


class OllamaEmbedder:
    def __init__(self, http: httpx.AsyncClient) -> None:
        # /v1 bilan tugagan manzil
        self.base_url = config.ai.embedding_url
        self.model = config.ai.EMBEDDING_MODEL
        key = config.ai.embedding_key
        # Kalit faqat sarlavhada — logga hech qachon chiqmaydi
        self.headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.timeout = config.ai.TIMEOUT_SECONDS
        self.http = http
        # Zaxira: vLLM ishlamasa — Ollama'dagi o'sha bge-m3 (vektorlar mos).
        # Faqat AI_FALLBACK_PROVIDER=ollama va OLLAMA_BASE_URL berilganda.
        self.fallback_url = ""
        if (
            config.ai.is_vllm
            and config.ai.AI_FALLBACK_PROVIDER.strip().lower() == "ollama"
            and config.ai.OLLAMA_BASE_URL
        ):
            self.fallback_url = config.ai.OLLAMA_BASE_URL.rstrip("/") + "/v1"

    # Bitta so'rovda yuboriladigan matnlar soni (yuklashda ishlatiladi).
    BATCH_SIZE = 32

    async def _request(self, payload_input: str | list[str]) -> list[list[float]]:
        global _EMB_DOWN_UNTIL
        if self.fallback_url and time.monotonic() < _EMB_DOWN_UNTIL:
            return await self._post(self.fallback_url, {}, payload_input, ollama_error_message)
        try:
            return await self._post(
                self.base_url,
                self.headers,
                payload_input,
                openai_error_message if config.ai.is_vllm else ollama_error_message,
            )
        except InfrastructureException as exc:
            if not self.fallback_url:
                raise
            _EMB_DOWN_UNTIL = time.monotonic() + EMB_FALLBACK_COOLDOWN
            logger.warning(
                "Embedding serveri ishlamadi (%s) — %d s davomida Ollama ishlatiladi",
                exc,
                int(EMB_FALLBACK_COOLDOWN),
            )
            return await self._post(self.fallback_url, {}, payload_input, ollama_error_message)

    async def _post(
        self,
        base_url: str,
        headers: dict[str, str],
        payload_input: str | list[str],
        error_message: Callable[[int, str, str], str],
    ) -> list[list[float]]:
        try:
            resp = await self.http.post(
                f"{base_url}/embeddings",
                json={"model": self.model, "input": payload_input},
                headers=headers,
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise InfrastructureException(
                f"Embedding connection error: {type(exc).__name__} {exc}".rstrip()
            ) from exc

        if resp.status_code != 200:
            raise InfrastructureException(
                "Embedding: " + error_message(resp.status_code, resp.text, self.model)
            )

        data: dict[str, Any] = resp.json()
        try:
            items = sorted(data["data"], key=lambda d: d.get("index", 0))
            vectors: list[list[float]] = [item["embedding"] for item in items]
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise InfrastructureException(
                f"Unexpected embedding response: {str(data)[:200]}"
            ) from exc
        return vectors

    async def embed(self, text: str) -> list[float]:
        """Return the embedding vector for a single piece of text."""
        vectors = await self._request(text)
        if not vectors:
            raise InfrastructureException("Unexpected embedding response: empty")
        return vectors[0]

    async def embed_many(self, texts: list[str]) -> list[list[float]]:
        """Ko'p matnni BATCH qilib vektorga o'giradi (tartib saqlanadi).

        Yuklashda har bo'lak uchun alohida HTTP so'rov o'rniga BATCH_SIZE
        tadan yuboriladi — katta PDF/xodimlar ro'yxati ancha tez yoziladi."""
        out: list[list[float]] = []
        for start in range(0, len(texts), self.BATCH_SIZE):
            batch = texts[start : start + self.BATCH_SIZE]
            vectors = await self._request(batch)
            if len(vectors) != len(batch):
                raise InfrastructureException(
                    f"Embedding: {len(batch)} ta matnga {len(vectors)} ta vektor qaytdi"
                )
            out.extend(vectors)
        return out


async def get_embedder(
    http: httpx.AsyncClient = Depends(get_http_client),
) -> OllamaEmbedder:
    return OllamaEmbedder(http=http)
