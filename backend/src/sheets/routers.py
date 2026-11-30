"""
Excel hisobot endpointi: jadval izohsiz yuboriladi, diagrammali sahifa qaytadi.

─── SWAGGER'DA QANDAY TEKSHIRISH ───────────────────────────────────────────
1) /v1/users/auth/login orqali access_token oling va "Authorize" ga kiriting.
2) POST /v1/tools/sheet-report — `file` ga .xlsx/.xls/.ods/.csv tanlang,
   ixtiyoriy `lang` (uz|uz_cyrl|ru) va `table` (fayldagi jadval raqami, 0 dan).
   Javob — SSE oqim: status (sheet_read / sheet_plan / sheet_write),
   report yoki error.
─────────────────────────────────────────────────────────────────────────────
"""

from collections.abc import AsyncIterator
import json
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse

from loggers import get_logger
from src.chat.usecases import QuestionLogEntry, log_question
from src.core.ai.dependencies import get_ai_client
from src.core.ai.interfaces import BaseAIClient
from src.core.errors.exceptions import InstanceProcessingException
from src.core.limiter.depends import RateLimiter
from src.core.storage.media import read_upload_limited
from src.main.config import config
from src.sheets.strings import t
from src.sheets.usecases import SheetReportUseCase
from src.user.auth.dependencies import get_current_user, get_user_id_from_token
from src.user.models import User

router = APIRouter()
logger = get_logger(__name__)

SHEET_RATE_LIMIT = RateLimiter(times=6, minutes=1, identifier=get_user_id_from_token)


def _sse(ev: dict[str, Any]) -> str:
    return f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"


@router.post("/sheet-report", dependencies=[Depends(SHEET_RATE_LIMIT)])
async def sheet_report(
    file: Annotated[UploadFile, File(description="Excel (.xlsx, .xls), .ods yoki .csv")],
    current_user: Annotated[User, Depends(get_current_user)],
    ai_client: Annotated[BaseAIClient, Depends(get_ai_client)],
    lang: Annotated[str, Form(pattern="^(uz|uz_cyrl|ru)$")] = "uz",
    table: Annotated[int | None, Form(ge=0, le=50)] = None,
) -> StreamingResponse:
    """Jadvalni o'zi tushunib, bitta sahifalik diagrammali hisobot beradi.
    Fayl va natija serverda saqlanmaydi."""
    # Hajm oqim BOSHLANISHIDAN oldin tekshiriladi — 413 oddiy HTTP xato bo'lib qaytadi
    data = await read_upload_limited(file, config.app.DOC_ANALYZE_MAX_BYTES)
    filename = (file.filename or "jadval").strip()[:200]
    use_case = SheetReportUseCase(
        ai_client=ai_client, convert_timeout=config.app.CONVERT_TIMEOUT_SECONDS
    )

    async def event_stream() -> AsyncIterator[str]:
        started = time.monotonic()
        outcome = "answered"
        try:
            async for ev in use_case.stream(
                data=data, filename=filename, lang=lang, table=table
            ):
                yield _sse(ev)
        except InstanceProcessingException as exc:
            # Foydalanuvchiga tushunarli sabab (tur qo'llanmaydi, jadval yo'q...)
            outcome = "no_info"
            yield _sse({"type": "error", "message": str(exc)})
        except Exception:  # noqa: BLE001 - oqim uzilsa, klientga xabar beramiz
            outcome = "error"
            logger.exception("Excel hisobot uzildi: %r", filename)
            yield _sse({"type": "error", "message": t(lang, "err_failed")})

        # Jurnalga faqat fayl nomi va natija holati — jadval mazmuni emas
        await log_question(
            QuestionLogEntry(
                user_id=current_user.id,
                question=f"📊 {filename}",
                intent="sheet_report",
                outcome=outcome,
                top_score=None,
                sources_count=0,
                completion_tokens=0,
                duration_ms=int((time.monotonic() - started) * 1000),
                verdict_note=use_case.summary or None,
            )
        )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
