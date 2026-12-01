"""EDO tashkiliy tuzilmasi — admin panel (faqat o'qish + sinxni boshlash).

GET  /v1/admin/edo-structure       -> tugunlar va oxirgi sinx holati
POST /v1/admin/edo-structure/sync  -> sinxni navbatga qo'yadi (202)

Tugunlarni qo'lda tahrirlash yo'q: ularni faqat sinx yozadi.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from src.audit.actions import AuditAction
from src.audit.usecases import AuditRecorder, get_audit_recorder
from src.core.limiter.depends import RateLimiter
from src.edo_structure.schemas import EdoStructureView
from src.edo_structure.usecases import (
    GetEdoStructureUseCase,
    TriggerEdoSyncUseCase,
    get_edo_structure_use_case,
    get_trigger_edo_sync_use_case,
)
from src.user.auth.dependencies import get_user_id_from_token
from src.user.auth.permissions.checker import require_permission
from src.user.auth.permissions.enum import Permission
from src.user.models import User

router = APIRouter()


@router.get("", response_model=EdoStructureView)
async def get_edo_structure(
    current_user: Annotated[
        User, Depends(require_permission(Permission.VIEW_SETTINGS))
    ],
    use_case: Annotated[GetEdoStructureUseCase, Depends(get_edo_structure_use_case)],
) -> EdoStructureView:
    """Tashkiliy tuzilma va oxirgi sinx holati."""
    return await use_case.execute()


@router.post(
    "/sync",
    status_code=status.HTTP_202_ACCEPTED,
    # Har sinx EDO'ga yangi login — tugma tez-tez bosilmasin
    dependencies=[
        Depends(RateLimiter(times=3, hours=1, identifier=get_user_id_from_token))
    ],
)
async def sync_edo_structure(
    current_user: Annotated[
        User, Depends(require_permission(Permission.EDIT_SETTINGS))
    ],
    use_case: Annotated[
        TriggerEdoSyncUseCase, Depends(get_trigger_edo_sync_use_case)
    ],
    audit: Annotated[AuditRecorder, Depends(get_audit_recorder)],
) -> None:
    """Sinxni hoziroq navbatga qo'yadi."""
    await use_case.execute()
    await audit.log(current_user, AuditAction.EDO_STRUCTURE_SYNC, "edo_structure")
