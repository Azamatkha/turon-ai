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
from src.edo_structure.sync import recently_synced, run_sync
from src.main.config import config

logger = get_logger(__name__)


# acks_late=False — umumiy sozlamadan (True) farqli. Worker `solo` pool'da:
# uzoq vazifa paytida RabbitMQ heartbeat yuborilmaydi, ulanish uzilib,
# tasdiqlanmagan xabar QAYTA yetkaziladi va sinx tugagach boshidan boshlanardi.
# Worker yarmida o'chsa, vazifa yo'qoladi — ertangi jadval yoki tugma bajaradi.
@typed_shared_task(name="sync_edo_structure", acks_late=False)
def sync_edo_structure() -> str:
    if not config.edo_sync.configured:
        return "not configured"
    return execute_coroutine_sync(coroutine=_sync)


async def _sync() -> str:
    redis = create_redis_client(config.redis.dsn)
    try:
        if await recently_synced(redis):
            logger.info("[EDO] Yaqinda sinx qilingan — o'tkazib yuborildi")
            return "recently synced"
        report = await run_sync(local_async_session, redis)
        logger.info("[EDO] Sinx tugadi: %s", report)
        return str(report)
    except EdoError as exc:
        logger.error("[EDO] Sinx bajarilmadi: %s", exc)
        return f"failed: {exc}"
    finally:
        await redis.aclose()
