"""
This module centralizes the imports for all models to ensure that
relationships between them are properly registered and work seamlessly.
It serves as an entry point for the application's ORM to recognize and manage
table relationships effectively.
"""

# Import all models here

from src.user.models import User as User
from src.user.models import LoginEvent as LoginEvent
from src.user.models import FaceIdSignatureLog as FaceIdSignatureLog
from src.chat.models import ChatSession as ChatSession
from src.chat.models import ChatMessage as ChatMessage
from src.chat.models import QuestionLog as QuestionLog
from src.audit.models import AuditLog as AuditLog
from src.notifications.models import Notification as Notification
from src.reports.models import UserReport as UserReport
from src.guides.models import EdoGuide as EdoGuide
from src.edo_structure.models import (
    EdoDepartment as EdoDepartment,
    EdoEmployee as EdoEmployee,
)
from src.knowledge.models import KbCategory as KbCategory
from src.telegram_bot.models import TelegramBotUser as TelegramBotUser
from src.telegram_bot.models import TelegramBotMessage as TelegramBotMessage
from src.telegram_bot.models import TelegramBotAdminCard as TelegramBotAdminCard
from src.telegram_bot.models import TelegramBotAdminState as TelegramBotAdminState
from src.telegram_bot.models import TelegramBotSetting as TelegramBotSetting
from src.evaluation.models import EvalCaseRow as EvalCaseRow
from src.evaluation.models import EvalRun as EvalRun
from src.evaluation.models import EvalResultRow as EvalResultRow
