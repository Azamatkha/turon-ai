import httpx

from src.core.ai.clients.fallback import FallbackAIClient
from src.core.ai.clients.ollama import OllamaClient
from src.core.ai.clients.openai_compat import OpenAICompatClient
from src.core.ai.interfaces import BaseAIClient
from src.core.errors.exceptions import InfrastructureException
from src.main.config import config


class AIClientFactory:

    # "vllm"/"openai" — OpenAI-mos server (vLLM), "ollama" — eski server
    _clients = {
        "ollama": OllamaClient,
        "vllm": OpenAICompatClient,
        "openai": OpenAICompatClient,
    }

    @classmethod
    def _single(cls, name: str, http: httpx.AsyncClient) -> BaseAIClient:
        client_class = cls._clients.get(name.lower())
        if not client_class:
            raise InfrastructureException(f"Unsupported client: {name}")
        return client_class(http=http)

    @classmethod
    def create(cls, name: str, http: httpx.AsyncClient) -> BaseAIClient:
        """Provayder klienti. .env da AI_FALLBACK_PROVIDER berilgan bo'lsa
        (va u asosiysidan farqli) — asosiy ishlamaganda zaxiraga o'tadigan
        klient qaytadi (qara: clients/fallback.py)."""
        primary = cls._single(name, http)
        backup = config.ai.AI_FALLBACK_PROVIDER.strip().lower()
        if not backup or cls._clients.get(backup) is cls._clients.get(name.lower()):
            return primary
        return FallbackAIClient(
            primary, cls._single(backup, http), primary_name=name, secondary_name=backup
        )
