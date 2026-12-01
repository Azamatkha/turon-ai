from typing import cast

from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from src.admin import routers as admin_routers
from src.calculator import routers as calculator_routers
from src.chat import routers as chat_routers
from src.core.errors.exceptions import (
    AccessForbiddenException,
    CoreException,
    FilteringError,
    InfrastructureException,
    InstanceAlreadyExistsException,
    InstanceNotFoundException,
    InstanceProcessingException,
    NotAcceptableException,
    PayloadTooLargeException,
    PermissionDeniedException,
    TooManyRequestsException,
    UnauthorizedException,
)
from src.core.errors.handlers import (
    HandlerCallable,
    handle_access_forbidden_exception,
    handle_core_exception,
    handle_filtering_error,
    handle_infrastructure_exception,
    handle_instance_already_exists_exception,
    handle_instance_not_found_exception,
    handle_instance_processing_exception,
    handle_not_acceptable_exception,
    handle_payload_too_large_exception,
    handle_permission_denied_exception,
    handle_request_validation_exception,
    handle_too_many_requests_exception,
    handle_unauthorized_exception,
    handle_unexpected_exception,
    handle_validation_error,
)
from src.documents import routers as documents_routers
from src.edo_structure import routers as edo_structure_routers
from src.evaluation import routers as evaluation_routers
from src.guides import routers as guide_routers
from src.knowledge import routers as knowledge_routers
from src.notifications import routers as notification_routers
from src.reports import routers as report_routers
from src.sheets import routers as sheet_routers
from src.system import routers as system_routers
from src.telegram_bot import routers as telegram_bot_routers
from src.tools import routers as tools_routers
from src.user import routers as user_routers

EXCEPTION_HANDLERS: tuple[tuple[type[Exception], HandlerCallable], ...] = (
    (
        InfrastructureException,
        cast(HandlerCallable, handle_infrastructure_exception),
    ),
    (
        RequestValidationError,
        cast(HandlerCallable, handle_request_validation_exception),
    ),
    (
        ValidationError,
        cast(HandlerCallable, handle_validation_error),
    ),
    (
        InstanceNotFoundException,
        cast(HandlerCallable, handle_instance_not_found_exception),
    ),
    (
        InstanceAlreadyExistsException,
        cast(HandlerCallable, handle_instance_already_exists_exception),
    ),
    (
        InstanceProcessingException,
        cast(HandlerCallable, handle_instance_processing_exception),
    ),
    (
        PayloadTooLargeException,
        cast(HandlerCallable, handle_payload_too_large_exception),
    ),
    (
        FilteringError,
        cast(HandlerCallable, handle_filtering_error),
    ),
    (
        CoreException,
        cast(HandlerCallable, handle_core_exception),
    ),
    (
        AccessForbiddenException,
        cast(HandlerCallable, handle_access_forbidden_exception),
    ),
    (
        UnauthorizedException,
        cast(HandlerCallable, handle_unauthorized_exception),
    ),
    (
        NotAcceptableException,
        cast(HandlerCallable, handle_not_acceptable_exception),
    ),
    (
        PermissionDeniedException,
        cast(HandlerCallable, handle_permission_denied_exception),
    ),
    (
        TooManyRequestsException,
        cast(HandlerCallable, handle_too_many_requests_exception),
    ),
    (
        # Zaxira: CoreException ierarxiyasiga kirmaydigan har qanday kutilmagan xato
        # (masalan scraper/embedder/vectorstore ichidan chiqadigan xom exception'lar)
        # shu yerda ushlanadi — foydalanuvchiga hech qachon xom 500/traceback ko'rinmaydi.
        Exception,
        cast(HandlerCallable, handle_unexpected_exception),
    ),
)


def include_routers(app: FastAPI) -> None:
    """
    Includes API routers into the FastAPI application.

    Parameters:
        app (FastAPI): The FastAPI application instance to which routers will
        be added.

    Returns:
        None
    """
    v1_router = APIRouter()
    v1_router.include_router(user_routers.router, prefix="/users", tags=["Users"])
    v1_router.include_router(chat_routers.router, prefix="/chat", tags=["Chat"])
    v1_router.include_router(
        documents_routers.router, prefix="/chat", tags=["Documents"]
    )
    v1_router.include_router(
        calculator_routers.router, prefix="/calculator", tags=["Calculator"]
    )
    v1_router.include_router(admin_routers.router, prefix="/admin", tags=["Admin"])
    v1_router.include_router(
        evaluation_routers.router, prefix="/admin/eval", tags=["Eval"]
    )
    v1_router.include_router(
        knowledge_routers.router, prefix="/admin/knowledge", tags=["Knowledge"]
    )
    v1_router.include_router(
        notification_routers.router, prefix="/notifications", tags=["Notifications"]
    )
    v1_router.include_router(report_routers.router, prefix="/reports", tags=["Reports"])
    v1_router.include_router(tools_routers.router, prefix="/tools", tags=["Tools"])
    v1_router.include_router(sheet_routers.router, prefix="/tools", tags=["Tools"])
    v1_router.include_router(
        report_routers.admin_router, prefix="/admin/reports", tags=["Reports"]
    )
    v1_router.include_router(guide_routers.router, prefix="/guides", tags=["EDO Guides"])
    v1_router.include_router(
        guide_routers.admin_router, prefix="/admin/guides", tags=["EDO Guides"]
    )
    v1_router.include_router(
        edo_structure_routers.router,
        prefix="/admin/edo-structure",
        tags=["EDO structure"],
    )
    v1_router.include_router(
        telegram_bot_routers.router, prefix="/telegram-bot", tags=["Telegram bot"]
    )
    v1_router.include_router(
        telegram_bot_routers.admin_router,
        prefix="/admin/telegram-bot",
        tags=["Telegram bot"],
    )

    app.include_router(v1_router, prefix="/v1")
    app.include_router(system_routers.router, tags=["System"])


def include_exceptions_handlers(app: FastAPI) -> None:
    """
    Registers exception handlers for various custom exceptions with the provided FastAPI
    application instance.

    Parameters:
        app (FastAPI): The FastAPI application instance to which the exception handlers
        will be added.

    Returns:
        None
    """
    for exception_type, handler in EXCEPTION_HANDLERS:
        app.add_exception_handler(exception_type, handler)
