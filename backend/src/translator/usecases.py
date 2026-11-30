"""Bir martalik tarjima: "ruschaga tarjima qilib ber: <matn>".

Bunday so'rov to'g'ridan-to'g'ri tarjimonga ketadi: router ham, Qdrant ham
chaqirilmaydi. Holat saqlanmaydi — keyingi xabar yana oddiy savol.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
import re
from typing import Any

from fastapi import Depends

from loggers import get_logger
from src.core.ai.dependencies import get_ai_client
from src.core.ai.interfaces import BaseAIClient
from src.core.utils.uzbek_script import (
    StreamingScriptFixer,
    StreamingTransliterator,
    fix_mixed_script,
    is_cyrillic_text,
    to_cyrillic,
    to_latin,
)
from src.knowledge.schemas import AnswerResult
from src.translator.prompts import translate_system

logger = get_logger(__name__)

# Til nomini tanish: so'z o'zagi bo'yicha, lotinga keltirilgan matnda
# ("русский" -> "russkij", "ўзбекча" -> "o'zbekcha"). Tartib muhim: kirill
# birinchi — "o'zbek kirill" o'zbek lotin emas.
_LANG_STEMS: list[tuple[str, tuple[str, ...], frozenset[str]]] = [
    ("uz_cyrl", ("kiril", "kril", "cyril", "cyrl"), frozenset()),
    ("en", ("ingliz", "engl", "angl"), frozenset({"en", "eng"})),
    ("ru", ("rus",), frozenset({"ru"})),
    ("uz", ("o'zbek", "ozbek", "uzbek", "lotin"), frozenset({"uz", "uzb"})),
]
_APOSTROPHES = dict.fromkeys(map(ord, "‘’ʻʼ`´"), "'")

TEMPERATURE = 0.1
MAX_TOKENS = 2048
# ~1300 token kirish; javob ham shuncha — MAX_TOKENS ga sig'adi.
MAX_TEXT_CHARS = 4000


TOO_LONG = (
    "Matn juda uzun ({size} belgi). Bir martada {limit} belgigacha tarjima "
    "qilaman — matnni bo'laklab yuboring."
)


def _norm(text: str) -> str:
    return to_latin(text).translate(_APOSTROPHES).lower().strip()


# Bir martalik so'rov: "ruschaga tarjima qilib ber: <matn>" yoki matn oxirida
# "shuni inglizchaga o'gir". Ilgari bu umumiy chat yo'liga (til savoli)
# tushardi va u yerdagi "javob o'zbekcha" qoidasi ustun kelib, matn ruschaga
# emas, o'zbekchada qayta yozilib qaytardi (2026-11-18/19). Endi to'g'ridan-
# to'g'ri tarjimonga — uning prompti faqat tarjima uchun.
_TRANSLATE_VERBS = ("tarjima", "o'gir", "ogir", "perevod", "pereved", "translat")
_MAX_INSTRUCTION_CHARS = 80
_MAX_INSTRUCTION_WORDS = 8
_QUOTES = "\"'“”«»„`"


def _instruction_language(line: str) -> str | None:
    """Qisqa ko'rsatma qatoridan maqsad til ("ruschaga tarjima qilib ber" -> ru)."""
    norm = _norm(line)
    words = re.findall(r"[a-z0-9']+", norm)
    if (
        not words
        or len(line.strip()) > _MAX_INSTRUCTION_CHARS
        or len(words) > _MAX_INSTRUCTION_WORDS
        or not any(w.startswith(_TRANSLATE_VERBS) for w in words)
    ):
        return None
    for code, stems, exact in _LANG_STEMS:
        if any(w in exact or w.startswith(stems) for w in words):
            return code
    return None


def parse_one_shot(question: str) -> tuple[str, str] | None:
    """(til kodi, tarjima qilinadigan matn) — bir martalik tarjima so'rovi
    bo'lsa. Ko'rsatma matnning birinchi yoki oxirgi qatorida (yoki ikki
    nuqtagacha) turadi; matnning o'rtasidagi til nomlari hisobga olinmaydi."""
    text = question.strip()
    lines = text.split("\n")
    candidates: list[tuple[str, str]] = []
    first = lines[0]
    head, colon, after = first.partition(":")
    if colon:
        candidates.append((head, "\n".join([after, *lines[1:]])))
    candidates.append((first, "\n".join(lines[1:])))
    if len(lines) > 1:
        candidates.append((lines[-1], "\n".join(lines[:-1])))
    for instruction, body in candidates:
        lang = _instruction_language(instruction)
        body = body.strip().strip(_QUOTES).strip()
        if lang is not None and body:
            return lang, body
    return None


@dataclass(frozen=True)
class TranslatorStep:
    """`prepare` natijasi: yo tayyor javob (`reply`), yo tarjima vazifasi."""

    cyrillic: bool  # bot matnlari foydalanuvchi alifbosida qaytadi
    reply: str | None = None
    target: str | None = None
    text: str = ""


class TranslatorUseCase:
    def __init__(self, ai_client: BaseAIClient) -> None:
        self.ai_client = ai_client

    @staticmethod
    def prepare(question: str) -> TranslatorStep | None:
        """Savol tarjima so'rovimi. None — yo'q, oddiy bank-bot javob beradi."""
        one_shot = parse_one_shot(question)
        if one_shot is None:
            return None
        lang, body = one_shot
        cyrillic = is_cyrillic_text(question)
        if len(body) > MAX_TEXT_CHARS:
            return TranslatorStep(
                cyrillic=cyrillic,
                reply=TOO_LONG.format(size=len(body), limit=MAX_TEXT_CHARS),
            )
        logger.info("Bir martalik tarjima: %s, %d belgi", lang, len(body))
        return TranslatorStep(cyrillic=cyrillic, target=lang, text=body)

    @staticmethod
    def _reply_text(step: TranslatorStep) -> str:
        reply = step.reply or ""
        return to_cyrillic(reply) if step.cyrillic else reply

    async def stream(self, step: TranslatorStep) -> AsyncIterator[dict[str, Any]]:
        """`/ask/stream` bilan bir xil hodisalar: delta... va oxirida done."""
        if step.target is None:
            yield {"type": "delta", "text": self._reply_text(step)}
            yield {
                "type": "done",
                "completion_tokens": 0,
                "finish_reason": "stop",
                "max_tokens": MAX_TOKENS,
                "sources": [],
            }
            return

        # Kirill: model lotincha yozadi, kod o'giradi. Lotin: model ba'zan
        # so'z ichida alifbolarni aralashtiradi — tuzatamiz.
        tr = StreamingTransliterator() if step.target == "uz_cyrl" else None
        sf = StreamingScriptFixer() if step.target == "uz" else None
        async for ev in self.ai_client.stream_generate(
            step.text,
            system_prompt=translate_system(step.target),
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
        ):
            if ev.get("type") == "delta":
                text = ev["text"]
                if tr is not None:
                    text = tr.feed(text)
                elif sf is not None:
                    text = sf.feed(text)
                if not text:
                    continue
                ev = {**ev, "text": text}
            if ev.get("type") == "done":
                rest = ""
                if tr is not None:
                    rest = tr.flush()
                elif sf is not None:
                    rest = sf.flush()
                if rest:
                    yield {"type": "delta", "text": rest}
                ev["max_tokens"] = MAX_TOKENS
                ev["sources"] = []
            yield ev

    async def answer(self, step: TranslatorStep) -> AnswerResult:
        """`/ask` (oqimsiz) uchun."""
        if step.target is None:
            return AnswerResult(
                answer=self._reply_text(step),
                sources=[],
                finish_reason="stop",
                completion_tokens=0,
                max_tokens=MAX_TOKENS,
            )
        gen = await self.ai_client.generate_text_with_usage(
            step.text,
            system_prompt=translate_system(step.target),
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
        )
        text = gen.text.strip()
        if step.target == "uz_cyrl":
            text = to_cyrillic(text)
        elif step.target == "uz":
            text = fix_mixed_script(text)
        return AnswerResult(
            answer=text,
            sources=[],
            finish_reason=gen.finish_reason,
            completion_tokens=gen.completion_tokens,
            max_tokens=MAX_TOKENS,
        )


def get_translator_use_case(
    ai_client: BaseAIClient = Depends(get_ai_client),
) -> TranslatorUseCase:
    return TranslatorUseCase(ai_client=ai_client)
