"""EDO tashkiliy tuzilmasini sinxlash vazifasi (kunlik jadval + admin tugmasi)."""

from celery_tasks.main import (
    celery_app,  # noqa: F401
    local_async_session,
)
from celery_tasks.types import typed_shared_task
from loggers import get_logger
from src.core.redis.core import create_redis_client
from src.core.utils.coroutine_runner import execute_coroutine_sync
from src.edo_structure.client import EdoError
from src.edo_structure.sync import run_sync
from src.main.config import config

logger = get_logger(__name__)


@typed_shared_task(name="sync_edo_structure")
def sync_edo_structure() -> str:
    if not config.edo_sync.configured:
        return "not configured"
    return execute_coroutine_sync(coroutine=_sync)


async def _sync() -> str:
    redis = create_redis_client(config.redis.dsn)
    try:
        report = await run_sync(local_async_session, redis)
        logger.info("[EDO] Sinx tugadi: %s", report)
        return str(report)
    except EdoError as exc:
        logger.error("[EDO] Sinx bajarilmadi: %s", exc)
        return f"failed: {exc}"
    finally:
        await redis.aclose()
