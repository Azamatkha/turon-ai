import json

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from loggers import get_logger
from src.core.database.session import get_session
from src.core.errors.exceptions import InstanceProcessingException
from src.core.redis.dependencies import get_redis_client
from src.edo_structure.models import EdoDepartment, EdoEmployee
from src.edo_structure.schemas import (
    EdoDepartmentView,
    EdoEmployeeView,
    EdoStructureView,
    EdoSyncResultView,
)
from src.edo_structure.sync import (
    AUTH_BLOCK_KEY,
    LAST_KEY,
    RUNNING_KEY,
    recently_synced,
)
from src.main.config import config

logger = get_logger(__name__)


class GetEdoStructureUseCase:
    """Admin panel uchun: tuzilma (faqat o'qish) va oxirgi sinx holati."""

    def __init__(self, session: AsyncSession, redis: Redis) -> None:
        self.session = session
        self.redis = redis

    async def execute(self) -> EdoStructureView:
        rows = (
            await self.session.scalars(
                select(EdoDepartment).order_by(
                    EdoDepartment.sort_order, EdoDepartment.edo_id
                )
            )
        ).all()
        people = (
            await self.session.scalars(
                select(EdoEmployee).order_by(
                    EdoEmployee.department_id, EdoEmployee.sort_order, EdoEmployee.edo_id
                )
            )
        ).all()
        last: EdoSyncResultView | None = None
        raw = await self.redis.get(LAST_KEY)
        if raw:
            try:
                last = EdoSyncResultView.model_validate(json.loads(raw))
            except ValueError:
                logger.warning("[EDO] Oxirgi sinx natijasi o'qilmadi")
        return EdoStructureView(
            configured=config.edo_sync.configured,
            running=bool(await self.redis.exists(RUNNING_KEY)),
            last_synced_at=max((r.synced_at for r in rows), default=None),
            last=last,
            items=[EdoDepartmentView.model_validate(r) for r in rows],
            employees=[EdoEmployeeView.model_validate(p) for p in people],
        )


class TriggerEdoSyncUseCase:
    """Sinxni hoziroq navbatga qo'yadi (Celery worker bajaradi)."""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def execute(self) -> None:
        if not config.edo_sync.configured:
            raise InstanceProcessingException("EDO sinxi .env da sozlanmagan")
        if await self.redis.exists(RUNNING_KEY):
            raise InstanceProcessingException("Sinx hozir ishlayapti")
        if await recently_synced(self.redis):
            raise InstanceProcessingException(
                "Sinx hozirgina tugagan — 10 daqiqadan keyin qayta urinib ko'ring"
            )
        if await self.redis.exists(AUTH_BLOCK_KEY):
            raise InstanceProcessingException(
                "EDO oldingi urinishda login/parolni rad etgan — .env ni to'g'rilab, "
                "sinxni buyruq orqali ishga tushiring"
            )
        # Import shu yerda: router yuklanganda Celery ilovasi kerak bo'lmasin
        from src.edo_structure.tasks import sync_edo_structure

        sync_edo_structure.delay()


def get_edo_structure_use_case(
    session: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> GetEdoStructureUseCase:
    return GetEdoStructureUseCase(session, redis)


def get_trigger_edo_sync_use_case(
    redis: Redis = Depends(get_redis_client),
) -> TriggerEdoSyncUseCase:
    return TriggerEdoSyncUseCase(redis)
