"""Savolga javob berish (RAG) usecase'i.

Yordamchi funksiyalar — `answer_helpers.py`, bilim bazasiga yozish
usecase'lari — `ingest_usecases.py`. Ular bu yerdan qayta eksport
qilinadi: eski `from src.knowledge.usecases import ...` importlari ishlayveradi.
"""

from collections.abc import AsyncIterator
import json
import math
import re
from typing import Any

from loggers import get_logger
from src.core.ai.embeddings import OllamaEmbedder
from src.core.ai.interfaces import BaseAIClient
from src.core.ai.safety import has_profanity
from src.core.errors.exceptions import (
    InfrastructureException,
)
from src.core.utils.uzbek_script import (
    StreamingScriptFixer,
    StreamingTransliterator,
    fix_mixed_script,
    from_new_alphabet,
    to_cyrillic,
    to_latin,
)
from src.core.vectorstore.qdrant_store import QdrantStore
from src.knowledge import web_search
from src.knowledge.agent import AgentAnswer, ToolAgent
from src.knowledge.agent_tools import ToolContext
from src.knowledge.answer_helpers import (
    _BARE_IP_RE,
    _BROAD_QUESTION_STOPWORDS,
    _CLARIFY_MAX_OPTIONS,
    _CURRENCY_ALIASES,
    _EMPLOYEE_HINT_MAX_CHARS,
    _GENERIC_TITLE_WORDS,
    _RATE_CHANNEL_HINTS,
    _RESPONSIBLE_STEMS,
    _UNIT_LIST_NOTE_RE,
    _all_employees,
    _asked_person_tokens,
    _asks_about_organization,
    _asks_all,
    _asks_contacts_howto,
    _asks_for_advice,
    _asks_general_meaning,
    _asks_unknown_person,
    _best_name_matches,
    _blind_employee_guess,
    _bot_reply,
    _branch_other_topic,
    _clarify_reply,
    _clean_concept_answer,
    _ConceptLineFilter,
    _declined_clarify_titles,
    _dedupe_source_links,
    _employee_list_question,
    _expand_query,
    _format_employee_answer,
    _format_history,
    _guard_input,
    _has_contact,
    _has_employee_intent,
    _has_non_employee_signal,
    _has_unexplained_words,
    _hide_phones,
    _ip_lookup_numbers,
    _is_generic_employee_request,
    _is_meaningless_query,
    _is_ru_doc,
    _is_web_lookup,
    _is_web_not_found,
    _join_file_unit,
    _kb_employees,
    _keyword_hit,
    _last_turn_was_clarify,
    _listed_employees,
    _localize,
    _localize_employee,
    _match_by_number,
    _match_employees_ex,
    _mentions_catalog_title,
    _merge_employee_sources,
    _merge_results,
    _name_query_tokens,
    _narrow_by_title,
    _norm_apostrophes,
    _norm_for_match,
    _numbers_in,
    _question_region,
    _rates_calculation,
    _rates_direction,
    _rates_to_cyrillic,
    _refine_employee_list,
    _region_of,
    _resolve_clarification,
    _resolve_list_choice,
    _strip_stray_followup,
    _text_words,
    _translit_preserving_titles,
    _web_eligible,
    _web_prompt,
    _web_sources,
    _with_lang,
    _word_match,
    _words,
    asks_comparison,
    terms_digest,
    translation_target,
    translation_task_note,
)
from src.knowledge.categories import (
    AUDIENCE_LIST_CLOSING,
    UNCATEGORIZED_LABEL,
    audience_fits,
    audience_followup,
    audience_groups,
    is_audience_word,
    kb_categories,
    match_categories,
    payload_categories,
    question_audience,
)
from src.knowledge.colleagues import (
    MAX_COLLEAGUES,
    edo_only_people,
    silent_in_unit,
    suggest_colleagues,
)
from src.knowledge.context import context_blocks, source_refs
from src.knowledge.directory import (
    directory_users,
    org_structure,
    users_with_keywords,
)
from src.knowledge.employee_picker import pick_employees
from src.knowledge.ingest_usecases import (
    DeleteKnowledgeUseCase,
    GetKnowledgeDetailUseCase,
    ListKnowledgeUseCase,
    ScrapeUrlUseCase,
    SetKnowledgeValidityUseCase,
    UpdateKnowledgeUseCase,
    UploadEmployeesUseCase,
    UploadKnowledgeUseCase,
    UploadPdfUseCase,
)
from src.knowledge.lang import ReplyLang, detect_reply_lang
from src.knowledge.press_scraper import PRESS_DOC_TYPE
from src.knowledge.prompts import (
    AGENT_SYSTEM,
    CONCEPT_SYSTEM,
    CONCEPT_WEB_ADDENDUM,
    CONTACTS_HOWTO_REPLY,
    EMPLOYEE_ASK_REPLY,
    EMPLOYEE_IP_NOT_FOUND_REPLY,
    EMPLOYEE_NOT_FOUND_REPLY,
    EMPLOYEE_SYSTEM,
    HARMFUL_REPLY,
    HISTORY_SYSTEM,
    INJECTION_REPLY,
    LANGUAGE_SYSTEM,
    LANGUAGE_WEB_ADDENDUM,
    NO_INFO_REPLY,
    OFF_TOPIC_REPLY,
    OTHER_BANK_REPLY,
    PROFANITY_REPLY,
    QUERY_REWRITE_SYSTEM,
    RAG_WEB_ADDENDUM,
    RATES_PANEL_HINT,
    RATES_SYSTEM,
    STRICT_RAG_SYSTEM,
    VERIFY_FAILED_REPLY,
    WEB_LOOKUP_TOKEN,
    WEB_NOT_FOUND_TOKEN,
    WEB_QUERY_SYSTEM,
    WEB_RAG_SYSTEM,
    WEB_UNAVAILABLE_HINT,
)
from src.knowledge.rates_scraper import RATES_TITLE, RATES_URL, channel_lines
from src.knowledge.router import Intent, QuestionRouter, Route
from src.knowledge.schemas import (
    AnswerResult,
    ChatTurn,
    SourceRef,
)
from src.knowledge.validity import penalize_expired
from src.knowledge.verifier import join_review_notes, verify_answer
from src.main.config import config

logger = get_logger(__name__)


def _audience_followup_question(
    question: str, history: list[ChatTurn] | None
) -> str | None:
    """Oxirgi javob mijoz turi bo'yicha guruhlangan ro'yxat bo'lsa va
    foydalanuvchi faqat "yuridik"/"jismoniy" deb yozsa — oldingi savol shu
    mijoz turi bilan (qara: categories.audience_followup)."""
    if not history:
        return None
    last_assistant = next(
        (t.content for t in reversed(history) if t.role == "assistant"), None
    )
    last_user = next((t.content for t in reversed(history) if t.role == "user"), None)
    return audience_followup(question, last_assistant, last_user)

__all__ = [
    "AnswerQuestionUseCase",
    "DeleteKnowledgeUseCase",
    "GetKnowledgeDetailUseCase",
    "ListKnowledgeUseCase",
    "ScrapeUrlUseCase",
    "SetKnowledgeValidityUseCase",
    "UpdateKnowledgeUseCase",
    "UploadEmployeesUseCase",
    "UploadKnowledgeUseCase",
    "UploadPdfUseCase",
]

def _drop_unwanted_employee_route(
    route: tuple[str, list[dict[str, Any]]] | None,
    decision: Route | None,
    question: str,
) -> tuple[str, list[dict[str, Any]]] | None:
    """Xodim yo'li "topilmadi"/"aniqlashtiring" desa-yu, router savolni xodim
    haqida EMAS deb bilgan bo'lsa — xodim yo'li bekor, savol bilim bazasiga.

    Xodim yo'li savoldagi "xodim" so'zining o'zidan ochiladi. "Bank xodimlari
    nima qilsa mukofotlanadi" savolida router to'g'ri "product" degan, lekin
    so'z sabab xodim qidirilib, "xodim topilmadi" chiqqan edi — bazadagi
    mukofotlash tartibi umuman qidirilmagan (2026-11-24). Xodim TOPILGAN
    ("answer") yoki IP egasi so'ralgan ("no_ip") holatlar o'zgarmaydi."""
    if (
        route is not None
        and route[0] in ("ask", "none")
        and decision is not None
        and decision.intent is not Intent.EMPLOYEE
    ):
        logger.info(
            "Xodim yo'li bekor: router %s dedi | %r", decision.intent.value, question[:200]
        )
        return None
    return route


class AnswerQuestionUseCase:
    """RAG: savolni embed qiladi, Qdrant'dan eng yaqin bo'laklarni topadi va
    ularni kontekst sifatida Qwen'ga berib javob oldiradi."""

    # Bitta mahsulotning bir necha bo'lagi bo'ladi (masalan omonatning aniq
    # shartlari alohida qisqa bo'lakda) — hammasi tushishi uchun yetarlicha keng.
    # 8 -> 10: chegara kontekst byudjeti edi, u num_ctx=16384 bilan ikki
    # baravar bo'shadi. Ortiqcha bo'laklar baribir MAX_CONTEXT_CHARS da
    # kesiladi, ya'ni bu "topilsa tushsin" zaxirasi.
    TOP_K = 10
    TEMPERATURE = 0.2
    # 2048 token ~ 6500 belgi o'zbekcha matn. Bu limit num_ctx ichidan JOY
    # BAND QILADI — 8192 oynada 1536 dan oshirib bo'lmasdi, 16384 da esa
    # bemalol. Odatdagi javob 500 tokendan qisqa; limit faqat eng batafsil
    # mahsulot javobi o'rtasidan uzilmasligi uchun kerak.
    MAX_TOKENS = 2048
    # Xodimlar ro'yxati uchun alohida, kattaroq limit: katta bo'limda 30+ xodim
    # bo'ladi va 2048 token yetmay, javob o'rtasida kesilib qolardi.
    EMPLOYEE_MAX_TOKENS = 6000
    # Umumiy (soha) savoli — javob 2-5 gap. Kichik limit ATAYIN: joy
    # yetishmagani uchun emas, javob qisqa bo'lishi KERAK bo'lgani uchun —
    # model uzoq "ma'ruza" yozib ketmasin.
    CONCEPT_MAX_TOKENS = 500
    # Til savoli (so'z ma'nosi, tarjima, matnni tuzatish). Odatda 100-200
    # token; 1200 — foydalanuvchi uzunroq matnni tuzattirganda kesilmasin.
    LANGUAGE_MAX_TOKENS = 1200
    # Promptga qo'shiladigan oxirgi xabarlar soni. 6 -> 8: chegara byudjet
    # edi, u 16384 oyna bilan bo'shadi. Mavzu bir necha almashuv oldin
    # aytilgan bo'lishi mumkin ("kompaniya" -> Visa) — kengroq oyna
    # olmoshlarni to'g'ri yechishga bevosita yordam beradi.
    HISTORY_LIMIT = 8
    # --- Prompt byudjeti (belgilarda) ---------------------------------- #
    # Oyna — serverdagi model qaysi bilan yuklangan bo'lsa (amalda 65536; num_ctx
    # biz tomondan majburlanmaydi, qara: OllamaClient._resolve_num_ctx). Quyidagi
    # hisob eng kichik ruxsat etilgan oyna — OLLAMA_MIN_NUM_CTX=16384 — uchun
    # yozilgan, shuning uchun har qanday kattaroq oynaga sig'adi.
    # O'zbek lotinida ~3.2 belgi = 1 token.
    #
    # HAMMASI SHU OYNAGA SIG'ISHI KERAK — system prompt, kontekst, katalog,
    # suhbat tarixi VA javob. Sig'masa Ollama promptning BOSHINI jimgina
    # kesib tashlaydi, ya'ni birinchi bo'lib SYSTEM PROMPT yo'qoladi va model
    # barcha qoidalarni "unutadi" (javob inglizcha chiqadi, raqamlar to'qib
    # chiqariladi). Xato xabari berilmaydi — shuning uchun byudjet shu yerda
    # aniq yozilgan.
    #
    # Joriy hisob (eng yomon holat — hamma chegara to'lgan):
    #   STRICT_RAG_SYSTEM  ~3 885 token   (prompts.py — o'lchash: len(s)/3.2)
    #   MAX_CONTEXT_CHARS   3 000 token   (9600 belgi)
    #   MAX_CATALOG_CHARS     940 token   (3000 belgi)
    #   MAX_HISTORY_CHARS     940 token   (3000 belgi)
    #   MAX_TOKENS (javob)  2 048 token
    #   ────────────────────────────────
    #   JAMI               ~10 815 token  -> 16384 dan ~5 570 token zaxira
    #
    # TARIX (nega bu izoh shu qadar batafsil): prompt bir vaqtlar oynadan
    # oshib ketib, system prompt jimgina kesilardi. Xato har savolda emas,
    # faqat "og'ir" savolda yuz bergani uchun beqaror ko'rinardi.
    #
    # Chegaralar avval juda tor edi (kontekst 4000, tarix 1200, xabar 300
    # belgi) — chunki oyna 8192 edi va o'sha 8192 ga hammasi zo'rg'a
    # sig'ardi. Oqibati: mahsulot konteksti kesilib, javobda shartlarning
    # bir qismi yetishmasdi; suhbat tarixi kesilib, model oldingi mavzuni
    # ("kompaniya" kim edi) yo'qotardi. Model GPU'da ishlagani aniqlangach
    # oyna 16384 ga ko'tarildi va chegaralar shunga yarasha bo'shatildi.
    #
    # DIQQAT: STRICT_RAG_SYSTEM ga yangi qoida qo'shishdan yoki quyidagi
    # CHARS chegaralarini oshirishdan OLDIN shu hisobni qayta chiqaring.
    MAX_CONTEXT_CHARS = 9600
    # Turkum ichida SOLISHTIRISH (qara: _comparison_results): turkumdagi
    # HAR mahsulotning shartlari beriladi, shuning uchun byudjet kattaroq
    # (~5000 token; 65k oynada bemalol sig'adi, katalog esa berilmaydi).
    COMPARE_CONTEXT_CHARS = 16000
    # Bitta mahsulot ko'chirmasi bundan qisqa bo'lmaydi (shartlar sig'sin)
    COMPARE_MIN_ITEM_CHARS = 300
    MAX_CATALOG_CHARS = 3000
    MAX_HISTORY_CHARS = 3000
    MAX_HISTORY_MSG_CHARS = 800
    # Umumiy (soha) savolida kontekst ham, katalog ham promptga kirmaydi —
    # ~4000 token bo'shaydi. Tarixni kengroq beramiz: mavzuni ("kompaniya" kimi)
    # aniqlash aynan tarixdan bilinadi, kesilgan javobda esa u yo'qolib
    # ketishi mumkin.
    CONCEPT_HISTORY_CHARS = 4800
    CONCEPT_HISTORY_MSG_CHARS = 1200
    # Savol suhbatning O'ZI haqida bo'lsa — javob tarixda turibdi, shuning
    # uchun tarix yana kengroq beriladi va xabar deyarli kesilmaydi.
    HISTORY_ANSWER_MAX_TOKENS = 700
    HISTORY_CTX_CHARS = 6400
    HISTORY_CTX_MSG_CHARS = 2000
    # Eng yaqin bo'lakning cosine o'xshashligi shundan past bo'lsa — savol bazaga
    # aloqasiz (bema'ni yoki mavzudan tashqari) deb hisoblaymiz va LLM'ni umuman
    # chaqirmasdan tayyor "ma'lumotim yo'q" javobini qaytaramiz (tez javob uchun).
    #
    # PAST chegara ATAYIN: avval 0.35 edi va bu erkin yozilgan (tugma orqali
    # emas) savollarning ko'pini LLM'ga yetib bormasdan turib rad etardi —
    # foydalanuvchi "faqat tugmalar ishlayapti" deb shikoyat qilgan sabab shu.
    # Endi faqat CHINDAN aloqasiz (bema'ni) savol kesiladi; qolganida
    # kontekst LLM'ga beriladi va u yetarli ma'lumot yo'qligini o'zi aytadi.
    # Chegara `.env` dan boshqariladi (RAG_MIN_SCORE): real ballarni loglardan
    # ko'rib, javoblarni qattiqroq yoki yumshoqroq qilish mumkin — kodni qayta
    # qurmasdan.
    MIN_SCORE = config.ai.RAG_MIN_SCORE

    def __init__(
        self,
        embedder: OllamaEmbedder,
        store: QdrantStore,
        ai_client: BaseAIClient,
    ) -> None:
        self.embedder = embedder
        self.store = store
        self.ai_client = ai_client
        # Savolni javobdan OLDIN tushunadigan bosqich (o'ylash shu yerda yoqiq)
        self.router = QuestionRouter(ai_client)
        # Oxirgi execute_stream natijasi — savollar statistikasi (question_logs)
        # uchun. Router oqim tugagach o'qiydi; javob oqimiga aralashmaydi.
        self.last_intent: str | None = None
        # Tool-calling agenti chaqirgan asboblar (bo'sh — agent ishlamadi)
        self.last_tools: list[str] = []
        self.last_outcome: str = "answered"
        self.last_top_score: float | None = None
        # "flagged" bo'lganda sabab: "harmful" (router) yoki "profanity" (lug'at)
        self.last_flag: str | None = None
        # Bitta so'rov davomidagi baza keshi (_scroll_points)
        self._points: list[dict[str, Any]] | None = None
        # Bilim bazasining qaysi tilidagi hujjatlardan javob beriladi: ruscha
        # savolda "ru" (ruscha hujjat bo'lsa), aks holda "uz". execute /
        # execute_stream boshida o'rnatiladi.
        self._kb_lang = "uz"
        # Javob tekshiruvi (qara: execute_stream, verifier.py)
        self.last_verdict: str | None = None
        self.last_verdict_note: str | None = None
        # Hujjat -> mijoz turi (payload `audience`); katalog o'qilganda to'ladi
        self._title_audience: dict[str, str] = {}
        self._retry_hint: str | None = None
        self._last_context: str | None = None
        self._effective_question: str | None = None
        self._buf_text = ""
        self._buf_done: dict[str, Any] | None = None

    async def _catalog_groups(self) -> dict[str, list[str]]:
        """Bazadagi BARCHA mahsulotlarning to'liq ro'yxati (title bo'yicha noyob),
        turkumlarga ajratilgan (faqat nomlar, URL'siz). _build_catalog (LLM uchun
        matn) va _broad_category_reply (keng savolga deterministik javob) shu
        yerdan foydalanadi."""
        detailed = await self._catalog_groups_detailed()
        return {cat: [t for t, _ in items] for cat, items in detailed.items()}

    async def _catalog_groups_detailed(self) -> dict[str, list[tuple[str, str]]]:
        """_catalog_groups bilan bir xil, lekin har bir mahsulot uchun uning
        BUTUN matni ham qaytariladi: (nom, to'liq matn).

        Matn kerak, chunki foydalanuvchi turkum ichida QO'SHIMCHA shart bilan
        so'rashi mumkin ("Toshkentdagi filiallar") — manzil/hudud faqat
        mahsulot matnida bo'ladi, nomida emas."""
        # BUTUN baza sahifalab o'qiladi. Ilgari `scroll_all(limit=2000)` edi —
        # ya'ni katalog faqat BIRINCHI 2000 bo'lakdan yig'ilardi. Baza o'sgach
        # (xodimlar bo'laklari ham shu 2000 tani yeydi) ayrim mahsulotlar
        # ro'yxatdan tushib qolardi: "Omonatlar" so'ralganda «Meros omonati»
        # chiqmay qo'ygan edi, garchi bazada tursa ham.
        payloads = await self._scroll_points()
        self._title_audience = {}
        # Turkum — FAQAT admin qo'ygani (payload "category" = turkum kalitlari;
        # hujjat bir NECHTA turkumda bo'lishi mumkin va har birida ko'rinadi).
        # Avtomatik taxmin yo'q: u ko'p adashardi (2026-11-19). Turkumi
        # qo'yilmagan yoki turkumi o'chirilgan hujjat UNCATEGORIZED_LABEL
        # ostida turadi — katalogda bor, lekin hech qaysi turkum ro'yxatida emas.
        names = {c.key: c.name for c in await kb_categories()}

        def build(ru: bool) -> dict[str, list[tuple[str, str]]]:
            # title bo'yicha noyob mahsulotlar. Xodimlar (doc_type=employee)
            # mahsulot katalogiga kirmaydi.
            texts: dict[str, list[str]] = {}
            labels: dict[str, list[str]] = {}
            for p in payloads:
                # Sayt yangiliklari/e'lonlari ham katalogga kirmaydi: ular yuzlab
                # bo'lib, har RAG promptidagi katalogni to'ldirib yuborardi
                if p.get("doc_type") in ("employee", PRESS_DOC_TYPE) or _is_ru_doc(p) != ru:
                    continue
                title = str(p.get("title", "")).strip()
                if not title:
                    continue
                if title not in labels:
                    own = [names[k] for k in payload_categories(p) if k in names]
                    if own:
                        labels[title] = list(dict.fromkeys(own))
                if p.get("audience"):
                    self._title_audience.setdefault(title, str(p["audience"]))
                # Bitta mahsulot bir necha bo'lakdan iborat — hammasini
                # yig'amiz, manzil qaysi bo'lakda bo'lishidan qat'i nazar topilsin.
                texts.setdefault(title, []).append(str(p.get("chunk_text", "")))

            groups: dict[str, list[tuple[str, str]]] = {}
            for title, parts in texts.items():
                text = " ".join(parts)
                for label in labels.get(title) or [UNCATEGORIZED_LABEL]:
                    groups.setdefault(label, []).append((title, text))
            return groups

        uz_groups = build(ru=False)
        if self._kb_lang != "ru":
            return uz_groups
        # Ruscha savol: turkum ruscha hujjatlar bilan TO'LIQ qamralgan bo'lsa
        # (kamida o'zbekchadagicha) — ruscha nomlar. Aks holda o'zbekcha
        # ro'yxat qoladi: ruschasi qisman qo'shilgan turkumda mahsulotlar
        # ro'yxatdan tushib qolmasin (model o'zbekcha matnni tarjima qiladi).
        # Bitta mahsulotning ikki tildagi nomi BIR ro'yxatga aralashmaydi.
        ru_groups = build(ru=True)
        merged: dict[str, list[tuple[str, str]]] = {}
        for label in {**uz_groups, **ru_groups}:
            uz_items = uz_groups.get(label, [])
            ru_items = ru_groups.get(label, [])
            merged[label] = ru_items if len(ru_items) >= len(uz_items) else uz_items
        return merged

    async def _build_catalog(self, question: str = "") -> str:
        """Semantik qidiruv faqat eng yaqin bir nechtasini topadi — bu esa keng
        savolga ("barcha kredit turlari") TO'LIQ javob berish uchun katalogni
        matn ko'rinishida beradi.

        Katalog SAVOLGA TEGISHLI turkum bilan cheklanadi. Ilgari har safar
        BUTUN katalog (filiallar bilan birga — yuzlab nom) qo'shilardi va
        yolg'iz o'zi ~2200 token joy egallab, promptni num_ctx dan chiqarib
        yubordi. Filiallar ro'yxati bundan tashqari deterministik yo'l bilan
        (_branch_reply) beriladi, ya'ni promptda takrorlanishi shart emas."""
        groups = await self._catalog_groups()
        if not groups:
            return ""
        cats = await kb_categories()
        wanted = [c.name for c in match_categories(question, cats) if c.name in groups]
        if wanted:
            # Aniq turkum so'ralgan — o'sha turkum TO'LIQ beriladi (sanab
            # o'tish savoliga bitta mahsulot ham tushib qolmasligi kerak).
            groups = {label: groups[label] for label in wanted}
        else:
            branch = {c.name for c in cats if c.is_branch}
            groups = {k: v for k, v in groups.items() if k not in branch}
        # "Yuridik shaxslar uchun ..." — boshqa mijoz turiga belgilangan
        # mahsulotlar katalogga kirmaydi (belgilanmaganlar qoladi)
        want_aud = question_audience(question)
        if want_aud:
            groups = {
                k: [t for t in v if audience_fits(self._title_audience.get(t, ""), want_aud)]
                for k, v in groups.items()
            }
            groups = {k: v for k, v in groups.items() if v}

        blocks: list[str] = []
        used = 0
        for cat, items in groups.items():
            block = f"### {cat}\n" + "\n".join(f"- {t}" for t in items)
            if blocks and used + len(block) > self.MAX_CATALOG_CHARS:
                break
            blocks.append(block)
            used += len(block)
        return "\n\n".join(blocks)

    async def _catalog_title_match(
        self, question: str
    ) -> tuple[str | None, list[str]]:
        """Savolda bazadagi mahsulot NOMI aytilganmi.

        Qaytaradi: (aniq_nom, qisman_mos_nomlar).
          * aniq_nom — nomning BARCHA so'zi savolda bor ("meros omonati" ->
            «Meros omonati»): javob bazadan beriladi;
          * qisman — nomning o'ziga xos so'zi bor, lekin nom to'liq aytilmagan
            ("meros"): javob to'qilmaydi, aniqlashtirib so'raladi.

        Turkum so'zigina mos kelgan nomlar (`_GENERIC_TITLE_WORDS`) qisman
        moslikka KIRMAYDI — aks holda "kredit" so'zi bor har qanday umumiy
        savolga qayta savol berilardi.
        """
        groups = await self._catalog_groups_detailed()
        if not groups:
            return None, []
        qwords = set(
            _words(_norm_for_match(_norm_apostrophes(to_latin(question).lower())))
        )
        if not qwords:
            return None, []

        exact, exact_len = None, 0
        partial: list[str] = []
        for items in groups.values():
            for title, _ in items:
                toks = [t for t in _words(_norm_for_match(to_latin(title))) if len(t) >= 3]
                if not toks:
                    continue
                common = [t for t in toks if t in qwords]
                if not common:
                    continue
                if len(common) == len(toks):
                    # To'liqroq nom ustun ("Tez pul mikroqarz" > "Mikroqarz")
                    if len(title) > exact_len:
                        exact, exact_len = title, len(title)
                else:
                    # Qisman moslik faqat nomning O'ZIGA XOS qismi TO'LIQ
                    # aytilganda: "meros" -> «Meros omonati» (yetishmagani
                    # faqat turkum so'zi). Ilgari BITTA tasodifiy so'z yetardi:
                    # "...banklar BILAN hamkorlik" -> «Biz bilan bog'lanish»,
                    # "tez" -> «Tez pul mikroqarz» — bot savol ma'nosini
                    # tashlab, o'sha sahifa haqida so'rab qolardi.
                    distinct = [t for t in toks if t not in _GENERIC_TITLE_WORDS]
                    if distinct and all(t in qwords for t in distinct):
                        partial.append(title)
        # Bittadan ko'p bo'lsa ham chegaradan ortig'i kerak emas: chaqiruvchi
        # faqat "nechta" ekanini biladi va ko'p bo'lsa aniqlashtirmaydi.
        # Ko'p turkumli hujjat bir necha guruhda turadi — takrorsiz
        partial = list(dict.fromkeys(partial))
        return exact, partial[: _CLARIFY_MAX_OPTIONS + 1]

    async def _broad_category_reply(
        self, question: str, want_cyrillic: bool
    ) -> tuple[str | None, str | None]:
        """(tayyor_javob, aniqlangan_mahsulot_nomi) qaytaradi.

        Ikkinchi qiymat — savol turkum ichida ayni BITTA mahsulotga toraysa
        ("Yunusobod filiali" -> bitta ofis) qaytariladi: bunda ro'yxat berib
        "qaysi biri?" deb so'rash ma'nosiz, chaqiruvchi savolni shu nom bilan
        almashtirib to'g'ridan-to'g'ri batafsil javob beradi.

        Savol aniq bir mahsulotni emas, balki butun turkumni so'rasa (masalan
        "omonatlar", "kredit turlari") — nomlarni katalogdan DETERMINISTIK
        tarzda, LLM'ni chaqirmasdan, raqamlangan ro'yxat qilib qaytaradi.

        LLM'ga qoldirilganda format izchil bo'lmay qolgan (masalan "Omonatlar"
        uchun ba'zan vergul bilan sanab o'tish, ba'zan raqamlangan ro'yxat
        chiqib turgan) — bu yerda natijani kodning o'zi kafolatlaydi. Bunga
        qo'shimcha: keyingi "3-bandni tanladim" javobi ham FAQAT raqamlangan
        "N. nom" formatidan ishlaydi (_resolve_list_choice), shuning uchun
        format barqarorligi funksional jihatdan ham muhim.

        Mahsulot NOMLARI (Visa, MasterCard, UzCard kabi brend nomlari ham bor)
        kirillcha bo'lsa ham HAR DOIM lotincha qoladi — ularni harf-baharf
        kirillga o'girish g'alati ko'rinardi; faqat atrofidagi savol matni
        o'giriladi."""
        groups = await self._catalog_groups_detailed()
        if not groups:
            return None, None

        # Turkum kalit so'zlari va mahsulot nomlari LOTINCHA — savol kirillcha
        # yozilgan bo'lsa ("Кредит турлари") lotinga keltiramiz, aks holda
        # hech biri mos kelmay, ro'yxat o'rniga LLM javob berib qolardi.
        q = _norm_apostrophes(to_latin(question).lower())

        # Savolda aniq mahsulot NOMI tilga olinganmi. Uchta muhim nuqta:
        #  1) Qo'shtirnoqlar olib tashlanadi — nomlarda ular har xil ("Tez pul",
        #     “Green Avto”), foydalanuvchi esa ro'yxatdan nusxa ko'chiradi.
        #  2) Nomning BARCHA so'zi savolda bo'lishi shart. Ilgari faqat
        #     dastlabki 2 ta so'z tekshirilardi: `"Tez pul" mikroqarz` da bu
        #     faqat "mikroqarz" bo'lib, "mikroqarz" so'zi bor BIRINCHI nom
        #     (butunlay boshqa mahsulot) tanlanardi.
        #  3) Topilgan nom QAYTARILADI (ilgari tashlab yuborilardi) — shunda
        #     chaqiruvchi taxminiy vektor qidiruv o'rniga aynan shu sarlavha
        #     bo'laklarini oladi.
        qwords_n = set(_words(_norm_for_match(q)))
        best_title, best_title_score = "", 0
        for items in groups.values():
            for title, _ in items:
                toks = [t for t in _words(_norm_for_match(to_latin(title))) if len(t) >= 3]
                if not toks or not all(t in qwords_n for t in toks):
                    continue
                # Uzunroq/to'liqroq nom ustun ("Tez pul mikroqarz" > "Mikroqarz")
                score = sum(len(t) for t in toks)
                if score > best_title_score:
                    best_title_score, best_title = score, title
        if best_title:
            return None, best_title

        # Savol MASLAHAT so'rayapti ("mashina uchun qaysi kreditni tavsiya
        # qilasan") — tayyor ro'yxat javob emas. Modelga beramiz.
        if _asks_for_advice(q):
            return None, None

        # Savoldagi kalit so'z bo'yicha turkum — admin turkumlari va ularning
        # kalit so'zlari (categories.match_categories: eng aniq moslik birinchi).
        want_aud = question_audience(question)
        for cat in match_categories(question, await kb_categories()):
            items = groups.get(cat.name)
            if not items:
                continue
            # Mijoz turi so'ralgan ("yuridik shaxslar uchun kreditlar") va
            # turkumda belgilangan hujjat bor — ro'yxat shu bo'yicha
            # toraytiriladi. Hech biri belgilanmagan bo'lsa filtr ISHONCHSIZ:
            # savol avvalgidek modelga ketadi (u matnni o'qib ajratadi).
            aud_filter = bool(want_aud) and any(
                self._title_audience.get(t) for t, _ in items
            )
            if aud_filter:
                items = [
                    it for it in items
                    if audience_fits(self._title_audience.get(it[0], ""), want_aud)
                ]
                if not items:
                    continue

            # Filiallar — yagona turkum, unda toraytirish ISHONCHLI bajariladi:
            # shart har doim HUDUD bo'ladi va hudud ma'lumotning o'zida yozilgan.
            if cat.is_branch:
                # Savol ro'yxat emas, filiallar HAQIDA boshqa narsani so'rasa
                # ("filiallar tarmog'ini kengaytirish rejalari") — modelga.
                if _branch_other_topic(q, items):
                    return None, None
                return self._branch_reply(q, items, want_cyrillic)

            # Savolda turkum nomidan TASHQARI so'z bormi. Turkumning O'ZINI
            # bildiruvchi so'z (CategoryDef.generic) hisobga olinmaydi, lekin
            # TUR nomi ("ipoteka", "avtokredit", "mikroqarz") hisobga olinadi.
            # Ilgari bu yerda butun _CATEGORY_KEYWORDS chiqarib tashlanardi va
            # "ipoteka" ham o'sha ro'yxatda turgani uchun "Ipoteka kreditlari"
            # so'rovi "qo'shimcha shartsiz" deb qabul qilinib, BARCHA 20 ta
            # kredit qaytarilardi.
            # MUHIM: apostrofni OLIB TASHLAB bo'laklaymiz. `_words` apostrofni
            # so'z chegarasi deb biladi va "o'tkazmalari" -> "o" + "tkazmalari"
            # bo'lib ketardi.
            generic = cat.generic
            # Turkum NOMIDAGI so'zlar ham shart emas: "Xalqaro pul o'tkazmalari"
            # turkumida "xalqaro pul o'tkazmalari" savoli — butun turkum. Ilgari
            # "xalqaro" qo'shimcha shart deb olinib, savol modelga ketardi va u
            # qidiruvdan kelgan 3 ta bo'lakni ko'rib, 8 tadan 3 tasini aytardi.
            name_words = [
                n for n in _words(_norm_apostrophes(to_latin(cat.name).lower()).replace("'", ""))
                if len(n) >= 4
            ]
            extra = [
                w for w in _words(q.replace("'", ""))
                if len(w) >= 4
                and w not in _BROAD_QUESTION_STOPWORDS
                and not (aud_filter and is_audience_word(w))
                and not any(w.startswith(g) or g.startswith(w) for g in generic)
                and not any(w.startswith(n) or n.startswith(w) for n in name_words)
            ]
            shown = items
            if extra:
                narrowed = _narrow_by_title(extra, items)
                # Qo'shimcha so'z mahsulot NOMLARINI ajratmadi — demak bu shart
                # mahsulot XUSUSIYATI ("milliy valyutadagi omonatlar",
                # "xalqaro kartalar"). Uni so'z moslash bilan hal qilib
                # bo'lmaydi (dollardagi "Turon Oltin" milliy valyuta ro'yxatiga
                # tushib qolgan edi) — modelga beramiz, u matnni o'qiydi.
                if narrowed is None:
                    return None, None
                # Ayni bitta mahsulot qoldi — ro'yxat berib "qaysi biri?" deb
                # so'rash keraksiz, darrov shu bo'yicha javob beriladi.
                if len(narrowed) == 1:
                    return None, narrowed[0][0]
                shown = narrowed

            # Mijoz turi so'ralmagan, turkumda esa jismoniy VA yuridik
            # mahsulotlar bor — ro'yxat shu bo'yicha guruhlanadi va kimga
            # kerakligi so'raladi (xodim ko'pincha mijozga qarab izlaydi).
            grouped = None if aud_filter else audience_groups(
                [(t, self._title_audience.get(t, "")) for t, _ in shown],
                want_cyrillic,
            )
            if grouped:
                numbered = grouped
                closing = AUDIENCE_LIST_CLOSING
            else:
                numbered = "\n".join(f"{i}. {t}" for i, (t, _) in enumerate(shown, 1))
                closing = (
                    "Shu turlardan qaysi biri bo'yicha batafsil ma'lumot beray? "
                    "Nomini yoki tartib raqamini yozing."
                )
            if want_cyrillic:
                closing = to_cyrillic(closing)
            return f"{numbered}\n\n{closing}", None
        return None, None

    @staticmethod
    def _branch_reply(
        q: str, items: list[tuple[str, str]], want_cyrillic: bool
    ) -> tuple[str | None, str | None]:
        """Filiallar ro'yxati, kerak bo'lsa HUDUD bo'yicha toraytirilgan.

        Toraytirish ma'lumotdan ajratilgan hudud bo'yicha ketadi (_region_of),
        savoldagi so'zlar bo'yicha emas — sabab _ADMIN_RE izohida."""
        regions = {
            title: _region_of(f"{title} {text}") for title, text in items
        }
        known = {key for key, _, _ in regions.values() if key}
        want_key, want_level = _question_region(q, known)

        shown = items
        note = ""
        if want_key:
            matched = [
                (t, x)
                for t, x in items
                if regions[t][0] == want_key
                and (not want_level or regions[t][1] == want_level)
            ]
            if not matched:
                # Bu hududda filial yo'q — ro'yxat o'rniga model javob bersin.
                return None, None
            # Ayni bitta filial qoldi — "qaysi biri?" deb so'rash keraksiz.
            if len(matched) == 1:
                return None, matched[0][0]
            shown = matched
            _, level, display = regions[matched[0][0]]
            level_word = "shahridagi" if level == "shahar" else "viloyatidagi"
            note = (
                f"{display.capitalize()} {level_word} bank xizmatlari "
                f"markazlari va ofislari:\n\n"
            )

        numbered = "\n".join(f"{i}. {t}" for i, (t, _) in enumerate(shown, 1))
        closing = (
            "Qaysi biri bo'yicha batafsil ma'lumot beray? "
            "Nomini yoki tartib raqamini yozing."
        )
        if want_cyrillic:
            closing = to_cyrillic(closing)
            note = to_cyrillic(note)
        return f"{note}{numbered}\n\n{closing}", None

    @staticmethod
    def _employee_canned(kind: str, question: str, lang: ReplyLang) -> str:
        """Xodim qidiruvining tayyor (modelsiz) javobi foydalanuvchi tilida."""
        if kind == "ask":
            return _localize(EMPLOYEE_ASK_REPLY, lang)
        if kind == "no_ip":
            nums = _ip_lookup_numbers(to_latin(question).lower())
            return _localize(EMPLOYEE_IP_NOT_FOUND_REPLY, lang).format(
                ", ".join(dict.fromkeys(nums))
            )
        return _localize(EMPLOYEE_NOT_FOUND_REPLY, lang)

    async def _ip_owners(
        self, q_lower: str, users: list[dict[str, Any]] | None = None
    ) -> list[dict[str, Any]]:
        """Savoldagi ichki raqam (yoki telefon) egalari — users jadvali va
        yuklangan fayldan birga. Bir odam ikkalasida bo'lsa — bitta yozuv va
        o'zi kiritgan IP ustun (faylda eski raqam qolgan bo'lsa, u eski raqam
        bo'yicha chiqmaydi). Bitta IP bir nechta xodimniki bo'lsa — hammasi."""
        if users is None:
            users = await directory_users()
        direct = await self._lookup_by_ip_field(q_lower)
        return _match_by_number(_merge_employee_sources(users, direct), q_lower)

    async def _lookup_by_ip_field(self, q_lower: str) -> list[dict[str, Any]]:
        """Savoldagi 3-5 xonali raqamni Qdrant'da `ip` payload maydoni bo'yicha
        ANIQ qidiradi. scroll natijasiga bog'liq emas."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        nums = dict.fromkeys(
            [*re.findall(r"\b\d{3,5}\b", q_lower), *_ip_lookup_numbers(q_lower)]
        )
        for n in nums:
            for p in await self.store.search_by_field("ip", n, limit=60):
                if p.get("doc_type") != "employee":
                    continue
                key = f"{p.get('fish', '')}|{p.get('ip', '')}"
                if key not in seen:
                    seen.add(key)
                    out.append(p)
        return out

    async def _directory_hits(self, question: str) -> list[dict[str, Any]]:
        """Xodimlar MA'LUMOTNOMASI (users jadvali) — vektor bazadan OLDIN.

        * ichki raqam so'rovi ("2206", "2206 kimniki", "ip 2206") — xodimlar
          o'zi kiritgan IP raqam bo'yicha;
        * "EDO ga kim qaraydi" — admin qo'ygan kalit so'z bo'yicha.
        Bo'sh ro'yxat — topilmadi, odatdagi yo'l (router, vektor baza) davom
        etadi."""
        q_lower = question.lower()
        if len(q_lower) > _EMPLOYEE_HINT_MAX_CHARS:
            return []
        nums = set(re.findall(r"\b\d{2,4}\b", q_lower))
        # Raqam faqat aniq IP so'rovida: "2025-yil" yoki "1000 dollar" ichki
        # raqam emas.
        if nums and (_has_employee_intent(q_lower) or _BARE_IP_RE.fullmatch(q_lower)):
            return await self._ip_owners(q_lower)
        qwords = _text_words(q_lower)
        if not any(w.startswith(_RESPONSIBLE_STEMS) for w in qwords):
            return []
        return [
            rec
            for kws, rec in await users_with_keywords()
            if any(_keyword_hit(k, qwords) for k in kws)
        ]

    # Oxirgi xodim qidiruvi sarlavhasi (qara: _match_employees_ex)
    _emp_note: str | None = None
    # Oxirgi xodim qidiruvida qaralgan barcha xodimlar ("hammasini" uchun)
    _emp_people: list[dict[str, Any]] = []
    # Javob so'ralgan odam o'rniga BOSHQA xodimlar ekani sarlavhada ochiq aytilgan
    _emp_substitute: bool = False
    # Savolda kod tushuntira olmagan so'z bor — javob chiqishdan OLDIN tekshiriladi
    _emp_uncertain: bool = False

    async def _employee_route(
        self, question: str
    ) -> tuple[str, list[dict[str, Any]]] | None:
        """Savol xodim (telefon/IP) haqida bo'lsa yo'naltiradi:
        ("answer", [xodimlar]) — mos xodim(lar) topildi;
        ("ask", []) — umumiy so'rov, aniqlashtirish kerak;
        ("no_ip", []) — IP egasi so'raldi, bunday raqamli xodim yo'q;
        ("none", []) — xodim so'raldi, lekin topilmadi;
        None — bu xodim savoli emas (mahsulot RAG'ga o'tadi)."""
        self._emp_note = None
        self._emp_people = []
        self._emp_substitute = False
        self._emp_uncertain = False
        # Xodimlarni doc_type filtri bilan TO'LIQ sahifalab olamiz — 5000'lik
        # scroll_all cheklovi kolleksiya kattalashganda xodimlarni "yo'qotib"
        # qo'yardi (shuning uchun bir xil savol goh topib, goh topmasdi).
        q_lower = question.lower()
        # 1-MANBA: xodimlarning o'zi kiritgan raqamlar ro'yxati (users jadvali).
        # U vektor bazadagi yuklangan fayldan yangiroq. Xuddi shu qoidalar
        # (raqam -> bo'lim -> ism) bilan qidiriladi; topilmasa vektor bazaga.
        users = await directory_users()
        # Raqam bo'yicha — ikkala manbadagi BARCHA egalari (bitta IP 2-3 xodimga
        # tegishli bo'lishi mumkin). Faqat users'dan olsak, fayldagi sherigi
        # tushib qolardi.
        by_number = await self._ip_owners(q_lower, users)
        if by_number:
            return "answer", by_number[:60]

        # ASOSIY YO'L: filtrsiz to'liq sahifalab olib, Python'da ajratamiz.
        # Ilgari bu yerda Qdrant payload filtri (scroll_by_field) ishlatilardi —
        # lekin xodim qidiruvi ishlamay qolgani shunga ishora qilmoqda, chunki
        # ayni shu yozuvlarni vektor qidiruv muammosiz topadi. Python filtri
        # hech qanday Qdrant indeksiga bog'liq emas va ilgari ishlagan usul.
        all_points = await self._scroll_points()
        # Excel'dan yuklangan (doc_type=employee) + admin tahrirlagani sabab
        # oddiy matnga aylangan xodim yozuvlari (qara: _kb_employees)
        emps, emp_titles = _kb_employees(all_points)
        if not emps and not users:
            # Ro'yxat baribir bo'sh — hech bo'lmasa raqam bo'yicha ANIQ
            # payload qidiruvini sinab ko'ramiz.
            direct = await self._lookup_by_ip_field(q_lower)
            if direct:
                return "answer", direct[:60]
            return ("no_ip", []) if _ip_lookup_numbers(q_lower) else None

        # Eng kuchli signal: savoldagi raqam biror xodimning IP/telefoniga aniq
        # mos kelsa — bu direktoriya so'rovi. Katalog-title bostiruvidan OLDIN
        # tekshiramiz, aks holda yalang'och "2206" mahsulot RAG'iga ketib qolardi.
        # Ikki manba bitta ro'yxatga: bir odam ikkalasida bo'lsa — bitta
        # yozuv, IP/bo'lim/lavozim xodimning o'zi kiritganidan (u yangiroq).
        people = _merge_employee_sources(users, emps)
        self._emp_people = people
        by_number = _match_by_number(people, q_lower)
        if not by_number:
            # Zaxira: Qdrant'dan TO'G'RIDAN-TO'G'RI `ip` maydoni bo'yicha.
            # scroll bilan hamma xodimni yuklab Python'da solishtirish
            # kolleksiya kattalashganda ishonchsiz; bu esa aniq payload
            # filtri — bitta so'rov, hech narsa tushib qolmaydi. Natija ham
            # users bilan birlashtiriladi: faylda eski IP qolgan xodim o'zi
            # boshqa raqam kiritgan bo'lsa, eski raqam bo'yicha chiqmasin.
            direct = await self._lookup_by_ip_field(q_lower)
            by_number = _match_by_number(
                _merge_employee_sources(users, direct), q_lower
            )
        if by_number:
            return "answer", by_number[:60]
        # Faqat raqam so'ralgan ("4031", "4031 kimniki"), lekin bunday IP
        # egasi yo'q — aniq aytamiz. Aks holda savol mahsulot qidiruviga ketib,
        # umumiy "ma'lumot topilmadi" chiqardi.
        if _ip_lookup_numbers(q_lower):
            return "no_ip", []
        # Savolda bazadagi mahsulot/filial NOMI bo'lsa (va aniq xodim-niyat
        # bildirilmagan bo'lsa) — bu mahsulot savoli. Xodim qidiruvini umuman
        # sinamaymiz: aks holda "Yunusobod" kabi joy nomi xodim ismining
        # boshiga tasodifan mos kelib, butunlay boshqa javob qaytarardi.
        if not _has_employee_intent(q_lower):
            catalog = await self._scroll_points()
            titles = {
                str(p.get("title", ""))
                for p in catalog
                if p.get("doc_type") != "employee"
            } - emp_titles
            if _mentions_catalog_title(q_lower, sorted(t for t in titles if t)):
                return None

        # Ism / bo'lim / filial bo'yicha — birlashgan ro'yxatda. Ilgari users
        # va fayl alohida qaralardi: users'da biror moslik (masalan faqat
        # familiyasi bir xil boshqa odam) topilsa, fayl umuman qaralmasdi
        # ("ubaydulloyeva maftuna" so'roviga Umida chiqardi), filial so'rovida
        # esa xodimlarning bir qismi chiqmay qolardi.
        # Ro'yxatda faqat ichki raqami YOKI telefoni bor xodimlar. Raqamsizlar
        # faqat ular bilan moslik topilsagina qaraladi ("Akbar Mansurov raqami"
        # — "topilmadi" emas, uning raqami yo'qligi ko'rinsin).
        reachable = [p for p in people if _has_contact(p)]
        # So'ralgan odam bor, lekin raqami yo'q — bo'limdoshlari taklif qilinadi
        silent = await self._silent_people(q_lower, people, reachable)
        if silent:
            return "answer", await self._with_colleagues(silent[:60])
        matched, self._emp_note = _match_employees_ex(reachable, q_lower)
        if matched and "ismli xodim topilmadi" in (self._emp_note or ""):
            # "IT dagi Azamat": IT da raqami bor Azamat yo'q, lekin RAQAMSIZI bor —
            # boshqa bo'limdagi Azamatlar emas, o'sha odam so'ralgan
            silent = await self._silent_here(q_lower, people)
            if silent:
                self._emp_note = None
                return "answer", await self._with_colleagues(silent[:60])
        if not matched:
            matched, self._emp_note = _match_employees_ex(people, q_lower)
        if matched and (joined := _join_file_unit(reachable, users, q_lower, matched)):
            matched, self._emp_note = joined
        if not matched:
            # Faqat EDO tuzilmasida bor xodim. Bunday ismlar ko'p, shuning uchun
            # bitta so'zli moslik faqat savol aniq raqam/xodim haqida bo'lsa.
            asked = _has_employee_intent(q_lower) or re.search(
                r"\b(raqam|telefon|nomer)", q_lower
            )
            if asked:
                found = _best_name_matches(
                    await self._edo_only(people), _name_query_tokens(q_lower)
                )[1]
                if found:
                    return "answer", await self._with_colleagues(found[:60])
        if matched:
            matched = await self._with_colleagues(matched)
            # Javobni endi kod tuzadi (model emas), shuning uchun token cheklovi
            # yo'q — katta bo'lim ham to'liq chiqadi.
            return "answer", matched[:200]
        if _is_generic_employee_request(question.lower()):
            return "ask", []
        # Savol ANIQ xodim haqida, lekin moslik topilmadi. Mahsulot RAG'iga
        # o'tkazmaymiz: u yerda vektor qidiruv BOSHQA bo'lim xodimlarini
        # qaytarardi va model shular asosida mavjud bo'lmagan xodimlarni,
        # ketma-ket soxta IP va telefon raqamlarini to'qib chiqargan edi.
        # Bu holda model umuman chaqirilmaydi — tayyor matn qaytariladi.
        if _has_employee_intent(q_lower) or _asks_unknown_person(people, q_lower):
            return "none", []
        return None

    async def _employee_answer(
        self, question: str, decision: Route | None
    ) -> tuple[str, list[dict[str, Any]]] | None:
        """_employee_route + savolni TUSHUNISH.

        1) Kod so'zlardan topolmasa, router (model) ajratgan ism/bo'lim bilan
           qayta qidiriladi;
        2) ro'yxat chiqsa-yu, savolda kod tushunmagan so'z bo'lsa — model
           ro'yxatdan aynan so'ralganlarini tanlaydi (faqat tartib raqami bilan,
           qara: employee_picker.py)."""
        q = to_latin(question)
        route = await self._employee_route(q)
        if (
            decision is not None
            and decision.intent is Intent.EMPLOYEE
            and (route is None or route[0] in ("none", "ask"))
        ):
            person = to_latin(decision.person_name)
            unit = to_latin(decision.department)
            queries = [f"{q} ichki raqam"] if route is None else []
            if person and unit:
                queries.append(f"{unit} {person} ichki raqam")
            if person or unit:
                queries.append(f"{person or unit} ichki raqam")
            for alt in dict.fromkeys(queries):
                again = await self._employee_route(alt)
                if again is not None and again[0] == "answer":
                    route = again
                    break
        if route is None or route[0] != "answer":
            return route
        emps = route[1]
        q_lower = q.lower()
        # Raqam so'ralgan ("2210 kimniki") yoki o'rnini bosuvchilar allaqachon
        # tushuntirilgan — tekshiradigan narsa yo'q
        if re.search(r"\d{2,}", q_lower) or self._emp_substitute:
            return "answer", emps
        if decision is not None and decision.intent is Intent.EMPLOYEE:
            asked = _asked_person_tokens(decision.person_name, emps)
            if asked:
                return "answer", await self._only_asked(
                    asked, decision.department, emps
                )
        # Yagona odam va ismi savolda bor — bu aynan o'sha ("Muzaffar akaning raqami")
        if len(emps) == 1 and _best_name_matches(emps, _name_query_tokens(q_lower))[1]:
            return "answer", emps
        self._emp_uncertain = _has_unexplained_words(emps, q_lower)
        emps = await self._pick_asked(question, emps)
        if self._emp_substitute:
            self._emp_uncertain = False
        return "answer", emps

    async def _only_asked(
        self, asked: list[str], unit: str, emps: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Savolda ODAM ISMI aytilgan — javobda faqat shu ismdagilar bo'ladi.

        "Gulbaxor из бухгалтерии": bo'limda raqami bor yagona xodim (boshqa odam)
        hech qanday izohsiz qaytarilgan edi (2026-12-01). Ismi mos odam bo'lmasa,
        u raqamsizlar va tuzilmadan qidiriladi; topilmasa bu ochiq aytiladi."""
        fit = _best_name_matches(emps, asked)[1]
        if fit:
            if len(fit) < len(emps) and _best_name_matches(emps, asked)[0][0] == len(asked):
                self._emp_note = None
                return await self._with_colleagues(fit)
            return emps
        people = self._emp_people
        everyone = [*people, *await self._edo_only(people)]
        label = " ".join(t.capitalize() for t in asked)
        unit_lat = to_latin(unit).strip()
        if unit_lat:
            inside = silent_in_unit(everyone, f"{unit_lat} {' '.join(asked)}".lower())
            if inside:
                return await self._named(inside, label, "")
        found = _best_name_matches(everyone, asked)[1]
        dept = str(emps[0].get("department") or "").strip()
        missing = (
            f"«{dept}» bo'limida «{label}» ismli xodim topilmadi."
            if unit_lat and dept
            else f"«{label}» ismli xodim topilmadi."
        )
        if found:
            return await self._named(found, label, missing)
        self._emp_substitute = True
        self._emp_note = (
            f"{missing}\n\nQuyidagilar BOSHQA xodimlar — shu bo'limda ishlaydi, "
            "kerakli odamni ulardan so'rashingiz mumkin:"
        )
        return emps[:MAX_COLLEAGUES]

    async def _named(
        self, found: list[dict[str, Any]], label: str, missing: str
    ) -> list[dict[str, Any]]:
        """Ismi mos topilganlar: bittasi raqamsiz bo'lsa — bo'limdoshlari bilan,
        bir nechta bo'lsa — tanlash uchun ro'yxat (raqami borlar oldinda)."""
        self._emp_note = None
        if len(found) == 1:
            shown = await self._with_colleagues(found)
            if missing:
                rest = self._emp_note or (
                    f"Boshqa bo'limlarda «{label}» ismli 1 ta xodim bor:"
                )
                self._emp_note = f"{missing} {rest}"
            return shown
        shown = sorted(found, key=lambda e: not _has_contact(e))[:60]
        where = "Boshqa bo'limlarda " if missing else ""
        self._emp_note = f"{missing} {where}«{label}» ismli {len(shown)} ta xodim bor:".strip()
        return shown

    async def _checked_employee_text(
        self, question: str, text: str, history: list[ChatTurn] | None, lang: ReplyLang
    ) -> str:
        """Ishonchsiz xodim javobi foydalanuvchiga chiqishidan OLDIN modelga
        tekshirtiriladi. Mos kelmasa — begona raqam o'rniga aniqlashtirish
        so'raladi (model ro'yxatni qayta yozmaydi: soxta xodim to'qigan edi)."""
        if not self._emp_uncertain or not config.ai.ANSWER_VERIFY:
            return text
        v = await verify_answer(self.ai_client, question, text, history, review=True)
        if v is None:
            return text
        self.last_verdict = "ok" if v.ok else "failed"
        self.last_verdict_note = v.analysis or v.problem or None
        if v.ok:
            return text
        logger.warning("Xodim javobi rad etildi | %r | %s", question[:200], v.problem)
        self.last_outcome = "no_info"
        return _localize(EMPLOYEE_NOT_FOUND_REPLY, lang)

    async def _pick_asked(
        self, question: str, emps: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Bo'lim ro'yxatidan so'ralgan odam(lar). Savol butun bo'lim haqida
        bo'lsa yoki aniqlanmasa — ro'yxat o'zgarmaydi."""
        note = self._emp_note
        is_unit_list = (
            note is None
            or _UNIT_LIST_NOTE_RE.search(note) is not None
            or "Nomi o'xshash bo'lim ham bor" in note
        )
        q_lower = to_latin(question).lower()
        if (
            not emps
            or not is_unit_list
            or re.search(r"\d{2,}", q_lower)
            or not _has_unexplained_words(emps, q_lower)
        ):
            return emps
        picked = await pick_employees(self.ai_client, question, emps)
        if picked is None or picked[0] == "unit":
            return emps
        if picked[0] == "absent":
            silent = await self._silent_here(q_lower, self._emp_people)
            if silent:
                self._emp_note = None
                return await self._with_colleagues(silent[:60])
            self._emp_substitute = True
            self._emp_note = (
                "So'ralgan odam topilmadi.\n\nQuyidagilar BOSHQA xodimlar — shu "
                "bo'limda ishlaydi, kerakli odamni ulardan so'rashingiz mumkin:"
            )
            return emps[:MAX_COLLEAGUES]
        chosen = picked[1]
        if len(chosen) < len(emps):
            self._emp_note = (
                f"So'rovingizga mos {len(chosen)} ta xodim:" if len(chosen) > 1 else None
            )
        return chosen

    async def _edo_only(self, people: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return edo_only_people(people, await org_structure())

    async def _silent_people(
        self,
        q_lower: str,
        people: list[dict[str, Any]],
        reachable: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Ismi HAM, familiyasi HAM mos, lekin raqami yo'q xodim(lar).

        Raqami borlar orasida ikkala so'zi mos odam bo'lsa — bo'sh (o'sha javob
        beriladi). Aks holda "Xamdamov Azamat" so'roviga raqami bor BOSHQA
        Azamat chiqib, so'ralgan odam bazada yo'qdek ko'rinardi."""
        toks = _name_query_tokens(q_lower)
        if len(toks) < 2 or (
            _has_non_employee_signal(q_lower) and not _has_employee_intent(q_lower)
        ):
            return []
        if _best_name_matches(reachable, toks)[0][0] >= 2:
            return []
        silent = [p for p in people if not _has_contact(p)]
        for group in (silent, await self._edo_only(people)):
            hits, found = _best_name_matches(group, toks)
            if hits[0] >= 2:
                return found
        return []

    async def _silent_here(
        self, q_lower: str, people: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Savolda aytilgan bo'limdagi, ismi mos, lekin raqami yo'q xodim(lar)."""
        silent = [p for p in people if not _has_contact(p)]
        return silent_in_unit([*silent, *await self._edo_only(people)], q_lower)

    async def _with_colleagues(
        self, emps: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Javob BITTA raqamsiz xodim bo'lsa — uning bo'limdoshlari (sarlavhasi
        `_emp_note` da). Boshqa hollarda ro'yxat o'zgarmaydi."""
        if len(emps) != 1 or _has_contact(emps[0]) or not self._emp_people:
            return emps
        shown, self._emp_note = suggest_colleagues(
            emps[0], self._emp_people, await org_structure()
        )
        self._emp_substitute = True
        return shown

    async def _employee_followup(
        self, question: str, history: list[ChatTurn] | None
    ) -> list[dict[str, Any]] | None:
        """Oxirgi javob xodim ro'yxati bo'lsa — yangi savolni ("rahbari kerak",
        "7", "IT dagisi") AVVAL o'sha ro'yxat ichidan qidiradi. Ro'yxat oldingi
        savol bilan qayta tuziladi (xuddi shu kod, shu tartib). Mos kelmasa
        None — savol odatdagi yo'ldan ketadi.

        "Hammasini" — o'sha ro'yxatning o'zi, to'liq (qara: _all_employees);
        sarlavhasi `_emp_note` da."""
        self._emp_note = None
        self._emp_people = []
        self._emp_substitute = False
        self._emp_uncertain = False
        prev_q = _employee_list_question(history)
        if prev_q is None:
            return None
        prev_q = to_latin(prev_q)
        emps = await self._directory_hits(prev_q)
        if not emps:
            route = await self._employee_route(prev_q)
            emps = route[1] if route is not None and route[0] == "answer" else []
        last = history[-1].content if history else ""
        listed = _listed_employees(last, emps, self._emp_people)
        emps = emps or listed
        if not emps:
            return None
        if _asks_all(question):
            emps, self._emp_note = _all_employees(
                self._emp_people, prev_q.lower(), emps
            )
            return emps[:200]
        # Oldingi ro'yxatning sarlavhasi toraytirilgan javobga tegishli emas
        self._emp_note = None
        picked = _refine_employee_list(listed or emps, question)
        return await self._with_colleagues(picked) if picked else picked

    REWRITE_MAX_TOKENS = 120

    async def _results_by_title(
        self, title: str
    ) -> list[tuple[dict[str, Any], float]]:
        """Sarlavha ANIQ ma'lum bo'lganda (ro'yxatdan raqam tanlangan yoki
        turkum ichida bitta mahsulot qoldi) — vektor qidiruvga tayanmaymiz.

        Sabab: "16" deb tanlaganda savol "Sirdaryo bank xizmatlari markazi"ga
        almashtirilardi, lekin embedding qidiruvi BOSHQA filialning bo'lagini
        qaytarib, Sirdaryo sarlavhasi ostida Termiz manzili chiqib ketardi.
        Aniq sarlavha bor joyda taxminiy qidiruvning hojati yo'q."""
        payloads = await self.store.search_by_field("title", title, limit=40)
        if not payloads:
            # Ro'yxatdan tanlangan nom lotinga o'girilgan bo'ladi
            # (_resolve_list_choice), ruscha hujjat sarlavhasi esa kirillcha
            # ("Автокредит ..." -> "Avtokredit ..."). Bazadagi sarlavhani
            # lotinlashtirilgan ko'rinishi bo'yicha topamiz.
            key = _norm_for_match(to_latin(title))
            for p in await self._scroll_points():
                stored = str(p.get("title", ""))
                if stored and stored != title and _norm_for_match(to_latin(stored)) == key:
                    payloads = await self.store.search_by_field(
                        "title", stored, limit=40
                    )
                    break
        payloads.sort(key=lambda p: int(p.get("chunk_index", 0)))
        return [(p, 1.0) for p in payloads]

    # Leksik qidiruvdan qo'shiladigan bo'laklar soni. Vektor natijalari
    # ustiga qo'shiladi, ularni almashtirmaydi.
    LEXICAL_TOP_K = 4

    async def _load_rates(self) -> dict[str, Any] | None:
        """Bazadagi oxirgi kurs ma'lumoti (kunlik Celery vazifasi yozadi)."""
        payloads = await self.store.search_by_field("title", RATES_TITLE, limit=40)
        data: dict[str, Any] | None = None
        for payload in payloads:
            raw = payload.get("rates_json")
            if not raw:
                continue
            try:
                data = json.loads(str(raw))
            except json.JSONDecodeError:
                logger.warning("rates_json o'qib bo'lmadi — RAG yo'liga o'tamiz")
                data = None
            break
        if not data or not data.get("channels"):
            return None
        return data

    @staticmethod
    def _rates_wanted(q: str) -> tuple[set[str], set[str]]:
        """Savolda aytilgan valyutalar va kanallar (bo'sh = hammasi)."""
        wanted_codes = {
            code
            for code, aliases in _CURRENCY_ALIASES.items()
            if any(a in q for a in aliases)
        }
        wanted_channels = {
            key
            for key, hints in _RATE_CHANNEL_HINTS.items()
            if any(h in q for h in hints)
        }
        return wanted_codes, wanted_channels

    @staticmethod
    def _rates_table(
        data: dict[str, Any],
        wanted_codes: set[str],
        wanted_channels: set[str],
    ) -> str:
        blocks: list[str] = []
        for channel in data["channels"]:
            if wanted_channels and channel.get("key") not in wanted_channels:
                continue
            rows = channel.get("rows", [])
            if wanted_codes:
                rows = [r for r in rows if str(r.get("code")) in wanted_codes]
            lines = channel_lines(rows)
            if not lines:
                continue
            blocks.append(
                f"{channel['label']}:\n" + "\n".join(f"* {line}" for line in lines)
            )
        if not blocks:
            return ""

        stamp = str(data.get("stamp", "")).strip()
        head = f"Valyuta kurslari — {stamp}" if stamp else "Valyuta kurslari"
        return f"{head}\n\n" + "\n\n".join(blocks) + f"\n\nBatafsil: {RATES_URL}"

    # Kurs javobi qisqa (2-6 qator)
    RATES_MAX_TOKENS = 600

    async def _rates_reply(
        self,
        question: str,
        search_query: str,
        history: list[ChatTurn] | None,
        lang: ReplyLang,
    ) -> tuple[str, int] | None:
        """Valyuta savoliga javob: (matn, model_tokenlari). Kurs bazada yo'q
        bo'lsa None — chaqiruvchi odatdagi RAG yo'liga o'tadi.

        Ishni ikkiga bo'lamiz:
          * KOD — faktlar: kerakli valyuta/kanal jadvali va savolda summa
            bo'lsa, konvertatsiya hisobi. Raqamlar shu yerda tug'iladi.
          * MODEL — shu faktlardan AYNAN berilgan savolga javob yozadi.
        Bundan oldin (2026-11-02 gacha) javobni faqat kod tuzardi — undan
        ham oldin modelga qoldirilganda u sanani buzar, kirish so'zi qo'shar
        va eski sekin serverda ~40 s ketardi. Kod esa savoldan bitta valyuta nomini
        ushlab, doim butun jadvalni chiqarardi: "120 dollar necha so'm?" ga
        ham hisob berilmasdi, "unda so'mda qancha?" ga esa (xabarda "dollar"
        yo'q) hamma valyutalar chiqardi.

        Routerning search_query'si ham qo'shiladi: u suhbatdan olmoshlarni
        yechadi ("shu summa" -> "120 AQSh dollari so'mda").

        Model javobidagi har bir son faktlarda (yoki savol/tarixda) bo'lishi
        SHART — aks holda model raqamni buzgan yoki o'zi hisoblagan bo'ladi va
        biz kod tuzgan javobga (hisob + jadval) qaytamiz."""
        data = await self._load_rates()
        if data is None:
            return None
        q = _norm_apostrophes(to_latin(f"{question} {search_query}").lower())
        wanted_codes, wanted_channels = self._rates_wanted(q)
        table = self._rates_table(data, wanted_codes, wanted_channels)
        if not table:
            return None
        # Yo'nalish avval HOZIRGI savoldan ("bankdan sotib olsam-chi?"),
        # u yerda bo'lmasa — routerning qayta yozgan so'rovidan
        qn = _norm_apostrophes(to_latin(question).lower())
        direction = _rates_direction(qn) or _rates_direction(
            _norm_apostrophes(to_latin(search_query).lower())
        )
        calc = _rates_calculation(q, data, wanted_codes, wanted_channels, direction)
        hint = _localize(RATES_PANEL_HINT, lang)
        if not wanted_codes and not wanted_channels and not calc:
            # Umumiy savol ("valyuta kursi") — model 2-3 valyutani qisqa aytib
            # qo'yardi. Bunda hisob ham, tanlov ham yo'q: kodning o'zi asosiy
            # kanal (ayirboshlash shoxobchasi) bo'yicha BARCHA valyutalarni
            # beradi, qolgan kanallar uchun kurs oynasiga yo'llaymiz.
            first = data["channels"][0].get("key")
            full = self._rates_table(data, set(), {first} if first else set())
            return (full or table) + hint, 0
        facts = f"{calc}\n\n{table}" if calc else table

        convo = _format_history(
            history, self.HISTORY_LIMIT, self.MAX_HISTORY_MSG_CHARS, self.MAX_HISTORY_CHARS
        )
        prompt = f"FACTS:\n{facts}\n\nQUESTION: {question}"
        if convo:
            prompt = f"Previous conversation:\n{convo}\n\n{prompt}"
        try:
            gen = await self.ai_client.generate_text_with_usage(
                prompt,
                system_prompt=_with_lang(RATES_SYSTEM, lang),
                temperature=self.TEMPERATURE,
                max_tokens=self.RATES_MAX_TOKENS,
            )
        except InfrastructureException as exc:
            logger.warning("Kurs javobi: model ishlamadi (%s) — jadval beriladi", exc)
            return facts + hint, 0

        text = gen.text.strip()
        allowed = _numbers_in(facts) | _numbers_in(question) | _numbers_in(search_query)
        allowed |= _numbers_in(convo)
        # Ro'yxat raqami, "1-2 kun" kabi kichik sonlar — tekshirmaymiz
        stray = {n for n in _numbers_in(text) if n >= 10 and n not in allowed}
        if not text or stray or gen.finish_reason == "length":
            logger.warning(
                "Kurs javobi rad etildi (begona sonlar: %s, finish=%s) — jadval beriladi",
                sorted(stray)[:5],
                gen.finish_reason,
            )
            return facts + hint, gen.completion_tokens
        return text + hint, gen.completion_tokens

    async def _comparison_results(
        self, question: str
    ) -> list[tuple[dict[str, Any], float]]:
        """Turkum ichida SOLISHTIRISH savoli ("eng foizi past 3 ta kredit") —
        turkumdagi HAR mahsulotning shartlari (foiz, muddat, summa) kontekstga
        beriladi. Vektor qidiruv bunday savolga faqat eng yaqin 10 ta bo'lakni
        topadi va ular ko'pincha boshqa turkumdan bo'ladi ("foiz" so'zi
        omonatlarda ko'p): model qolgan mahsulotlarni ko'rmay, foizlarni
        to'qir edi. Mos turkum topilmasa — bo'sh (odatdagi qidiruv)."""
        q = _norm_apostrophes(to_latin(question).lower())
        if not asks_comparison(question, q):
            return []
        groups = await self._catalog_groups_detailed()
        # Mijoz turi aytilmasa — JISMONIY shaxs (bankda eng ko'p so'raladigani;
        # foydalanuvchi talabi, 2026-11-23). "Eng past foizli kredit"ga
        # yuridik shaxs krediti chiqib qolmasin.
        want_aud = question_audience(question) or "individual"
        for cat in match_categories(question, await kb_categories()):
            if cat.is_branch:
                continue
            items = groups.get(cat.name) or []
            # Turkumda mijoz turi belgilangan hujjat bor — faqat mos
            # keladiganlar (belgilanmagan va "ikkalasi" qoladi)
            if any(self._title_audience.get(t) for t, _ in items):
                items = [
                    it for it in items
                    if audience_fits(self._title_audience.get(it[0], ""), want_aud)
                ]
            if len(items) < 2:
                continue
            # ~150 belgi — blok sarlavhasi ([nom], FOR CLIENTS) uchun zaxira
            per_item = max(
                self.COMPARE_MIN_ITEM_CHARS,
                self.COMPARE_CONTEXT_CHARS // len(items) - 150,
            )
            logger.info(
                "Solishtirish: «%s» turkumidagi %d ta mahsulot", cat.name, len(items)
            )
            return [
                (
                    {
                        "title": title,
                        "chunk_text": terms_digest(text, per_item),
                        "audience": self._title_audience.get(title, ""),
                    },
                    1.0,
                )
                for title, text in items
            ]
        return []

    async def _scroll_points(self) -> list[dict[str, Any]]:
        """Bazadagi barcha bo'laklar — bitta so'rov davomida BIR MARTA o'qiladi.

        Use case har HTTP so'rovga qaytadan yaratiladi (routers.py), shuning
        uchun kesh eskirib qolmaydi. Ilgari xodim qidiruvi va leksik qidiruv
        bazani alohida-alohida o'qib chiqardi."""
        if self._points is None:
            self._points = await self.store.scroll_all_pages()
        return self._points

    # Ruscha hujjat o'zbekchasidan shuncha ballgacha past bo'lsa ham afzal
    # ko'riladi (javob tarjimasiz, asl ruscha matndan bo'lgani yaxshi).
    RU_PREFER_MARGIN = 0.05

    async def _search_chunks(
        self, question: str, search_q: str
    ) -> tuple[list[tuple[dict[str, Any], float]], list[tuple[dict[str, Any], float]]]:
        """Gibrid (vektor + leksik) qidiruv -> (birlashgan natija, leksik natija).

        O'zbekcha savol — faqat o'zbekcha hujjatlardan. Ruscha savol — ikkala
        tilda qidiriladi: ruscha hujjatlar RUSCHA savolning o'zi bilan,
        o'zbekchasi router yozgan o'zbekcha `search_query` bilan. Ruscha
        natija yetarlicha yaqin bo'lsa va o'zbekchasidan sezilarli past
        bo'lmasa — o'sha olinadi. Aks holda o'zbekcha (model tarjima qiladi):
        ruscha hujjatlar QISMAN qo'shilgan bo'lsa, so'ralgan mahsulot o'rniga
        boshqa ruscha hujjat tanlanib qolmasin."""
        query_vector = await self.embedder.embed(_expand_query(from_new_alphabet(search_q)))
        uz_results = await self.store.search(query_vector, top_k=self.TOP_K, lang="uz")
        # GIBRID QIDIRUV: vektor qidiruvi bo'lak SARLAVHASIGA tortiladi,
        # leksik qidiruv esa matn ICHIDAGI so'zni topadi. Ikkalasining
        # natijasi birga beriladi — shunda "qachon tashkil qilingan"
        # savoliga sarlavhada bunday so'z bo'lmasa ham javob topiladi.
        uz_lexical = await self._lexical_results(f"{question} {search_q}")
        if self._kb_lang == "ru":
            ru_vector = await self.embedder.embed(question)
            ru_results = await self.store.search(ru_vector, top_k=self.TOP_K, lang="ru")
            ru_top = ru_results[0][1] if ru_results else 0.0
            uz_top = uz_results[0][1] if uz_results else 0.0
            if ru_top >= self.MIN_SCORE and ru_top >= uz_top - self.RU_PREFER_MARGIN:
                logger.info("Ruscha hujjatlardan javob (ru %.3f, uz %.3f)", ru_top, uz_top)
                ru_lexical = await self._lexical_results(question, ru=True)
                merged = _merge_results(ru_results, ru_lexical)
                return _hide_phones(penalize_expired(merged)), ru_lexical
        # Muddati o'tgan hujjatlar yangilaridan keyin turadi (knowledge/validity.py)
        merged = _merge_results(uz_results, uz_lexical)
        return _hide_phones(penalize_expired(merged)), uz_lexical

    async def _lexical_results(
        self, query: str, ru: bool = False
    ) -> list[tuple[dict[str, Any], float]]:
        """SO'Z bo'yicha qidiruv — vektor qidiruvga QO'SHIMCHA, o'rniga emas.

        NEGA KERAK: embedding modeli ingliz tiliga moslashtirilgan
        (mxbai-embed-large), o'zbekcha savolda esa u bo'lakning SARLAVHASIGA
        yaqinlashadi, matn ICHIDAGI gapga emas. Shuning uchun "Turonbank
        qachon tashkil qilingan?" savoliga "ma'lumot topilmadi" qaytardi —
        garchi "Umumiy ma'lumotlar" bo'lagi ICHIDA "1990-yil noyabr oyida
        tashkil etilgan" jumlasi turgan bo'lsa ham. Foydalanuvchi aynan
        sarlavhani ("Umumiy ma'lumotlar") yozgandagina javob kelardi — ya'ni
        bot savolni emas, sarlavhani qidirardi.

        Ball IDF bo'yicha: kam uchraydigan so'z ("tashkil") ko'p uchraydigan
        so'zdan ("bank") ancha og'irroq baholanadi."""
        qwords = {
            w
            for w in _text_words(query)
            if len(w) >= 4 and w not in _BROAD_QUESTION_STOPWORDS
        }
        if not qwords:
            return []
        # Faqat kerakli tildagi hujjatlar (`ru` — ruscha, aks holda o'zbekcha)
        points = [
            p for p in await self._scroll_points()
            if p.get("doc_type") != "employee" and _is_ru_doc(p) == ru
        ]
        if not points:
            return []

        matches: list[tuple[dict[str, Any], set[str]]] = []
        doc_freq: dict[str, int] = dict.fromkeys(qwords, 0)
        for p in points:
            words = _text_words(
                f"{p.get('title', '')} {p.get('chunk_text', '')}"
            )
            hit = {q for q in qwords if any(_word_match(q, w) for w in words)}
            if hit:
                matches.append((p, hit))
                for w in hit:
                    doc_freq[w] += 1
        if not matches:
            return []

        total = len(points)
        scored = [
            (p, sum(math.log(total / doc_freq[w]) + 0.5 for w in hit))
            for p, hit in matches
        ]
        scored.sort(key=lambda pair: -pair[1])
        # Ballni 0..1 oralig'iga keltiramiz — vektor ballari bilan bir
        # shkalada ko'rinsin (ular manbalar ro'yxatida ko'rsatiladi).
        return [(p, s / (s + 3.0)) for p, s in scored[: self.LEXICAL_TOP_K]]

    async def _search_query(
        self, question: str, history: list[ChatTurn] | None
    ) -> str:
        """Qidiruv uchun MUSTAQIL savol qaytaradi (foydalanuvchi savoli emas).

        Suhbat bo'lmasa — savolning o'zi. Suhbat bo'lsa, modeldan savolni
        oldingi javobga bog'lab to'liq holga keltirishni so'raymiz: "foizlari
        qanday ularni" kabi savolda qidirish uchun hech narsa yo'q va vektor
        qidiruv butunlay boshqa mavzuni topib kelardi.

        Xatolikka chidamli: qayta yozish ishlamasa asl savol bilan davom
        etamiz (javobsiz qolishdan ko'ra yaxshi)."""
        if not history:
            return question
        recent = history[-self.HISTORY_LIMIT :]
        convo = "\n".join(
            f"{'User' if t.role == 'user' else 'Assistant'}: {t.content}"
            for t in recent
        )
        prompt = f"Conversation:\n{convo}\n\nLatest user message: {question}"
        try:
            rewritten = await self.ai_client.generate_text(
                prompt,
                system_prompt=QUERY_REWRITE_SYSTEM,
                temperature=0.0,
                max_tokens=self.REWRITE_MAX_TOKENS,
            )
        except Exception:
            return question
        cleaned = " ".join(rewritten.split()).strip().strip('"').strip()
        # Model izoh yozib yuborsa yoki bo'sh qaytarsa — asl savolga qaytamiz.
        if not cleaned or len(cleaned) > 400:
            return question
        return cleaned

    def _no_search_call(
        self, intent: Intent, question: str, history: list[ChatTurn] | None
    ) -> tuple[str, str, int]:
        """QIDIRUVSIZ javob beriladigan niyatlar uchun (prompt, system, limit).

        Ikkala niyatda ham bazaga borilmaydi, shuning uchun promptda kontekst
        ham, katalog ham yo'q — ~1800 token bo'shaydi va o'sha joyni suhbat
        tarixiga beramiz. Tarix bu yerda AYNAN eng muhim ma'lumot:
          * CONCEPT — mavzu kim/nima ekani ("kompaniya bosh ofisi qayerda"
            degan savolda gap Visa haqida ketayotgani faqat tarixdan bilinadi);
          * HISTORY — javobning O'ZI tarixda turibdi.
        Shuning uchun xabarlar MAX_HISTORY_MSG_CHARS (300) emas, kengroq
        chegara bilan kesiladi — 300 belgida javobning kerakli qismi
        (masalan manzil) kesilib qolardi."""
        if intent is Intent.HISTORY:
            system, max_toks = HISTORY_SYSTEM, self.HISTORY_ANSWER_MAX_TOKENS
            msg_chars, total_chars = (
                self.HISTORY_CTX_MSG_CHARS,
                self.HISTORY_CTX_CHARS,
            )
        elif intent is Intent.LANGUAGE:
            # Til savoli — tarix concept'dagi kabi (mavzu: "shu so'z" qaysi
            # so'z edi), limit esa kattaroq: matnni tuzatish so'ralishi mumkin
            system, max_toks = LANGUAGE_SYSTEM, self.LANGUAGE_MAX_TOKENS
            msg_chars, total_chars = (
                self.CONCEPT_HISTORY_MSG_CHARS,
                self.CONCEPT_HISTORY_CHARS,
            )
        else:
            system, max_toks = CONCEPT_SYSTEM, self.CONCEPT_MAX_TOKENS
            msg_chars, total_chars = (
                self.CONCEPT_HISTORY_MSG_CHARS,
                self.CONCEPT_HISTORY_CHARS,
            )
        convo = _format_history(history, self.HISTORY_LIMIT, msg_chars, total_chars)
        prompt = (
            f"Previous conversation:\n{convo}\n\nQUESTION: {question}"
            if convo
            else f"QUESTION: {question}"
        )
        if intent is Intent.LANGUAGE:
            # Maqsad tilni kod aniqlaydi va eng oxirida aytadi — aks holda
            # "javob o'zbekcha" qoidasi ustun kelib, matn o'zbekchada qaytardi
            target = translation_target(question)
            if target is not None:
                prompt += translation_task_note(target)
        return prompt, system, max_toks

    def _employee_prompt(
        self,
        question: str,
        history: list[ChatTurn] | None,
        emps: list[dict[str, Any]],
    ) -> str:
        context = "\n\n".join(str(e.get("chunk_text", "")) for e in emps)
        base = f"EMPLOYEE DATA:\n{context}\n\nQUESTION: {question}"
        if history:
            recent = history[-self.HISTORY_LIMIT :]
            convo = "\n".join(
                f"{'User' if t.role == 'user' else 'Assistant'}: {t.content}"
                for t in recent
            )
            return f"Previous conversation:\n{convo}\n\n{base}"
        return base

    async def _assemble(
        self,
        question: str,
        history: list[ChatTurn] | None,
        results: list[tuple[dict[str, Any], float]],
        include_catalog: bool = True,
        compare: bool = False,
    ) -> tuple[str, list[SourceRef]]:
        """Topilgan bo'laklar + katalog + suhbat tarixidan yakuniy promptni va
        manbalar ro'yxatini quradi (execute/execute_stream uchun umumiy).

        PROMPT HAJMI QAT'IY CHEKLANADI. Ilgari cheklov yo'q edi va prompt
        muntazam ravishda num_ctx (8192 token) dan oshib ketardi:
          system ~3600 + katalog ~2200 + kontekst ~2000 + tarix ~1300
          + javobga 2048 = ~11 000 token.
        Ollama ortiqchasini JIMGINA kesadi, chat qolipi buziladi va model
        bitta token chiqarib to'xtaydi — foydalanuvchi ko'rgan "1 token",
        "21 token" javoblar aynan shundan. Ustiga sekin (CPU) serverda har
        ortiqcha 1000 token promptni o'qishga qo'shimcha kutish qo'shadi."""
        # Batafsil kontekst (tanlangan mavzuga oid eng yaqin bo'laklar) —
        # aniq mahsulot bo'yicha to'liq (raqam/shart) javob berish uchun.
        # Format (sarlavha, SOURCE_URL, muddat, mijoz turi) — context.py da,
        # tool-calling agenti ham shuni ishlatadi.
        budget = self.COMPARE_CONTEXT_CHARS if compare else self.MAX_CONTEXT_CHARS
        context = context_blocks(results, budget)
        context_label = (
            "CONTEXT (key terms of EVERY product in the category the user asks "
            "about — compare all of them and pick from these figures only):"
            if compare
            else "CONTEXT (nearest blocks for the selected topic):"
        )

        # Katalog — turkumdagi HAMMA mahsulotni sanash uchun (keng savol).
        # ANIQ mahsulot javobida (foydalanuvchi ro'yxatdan tanlagan) katalog
        # keraksiz: u ~2000 token joy egallab, javobni kesilishga olib kelardi.
        catalog = await self._build_catalog(question) if include_catalog else ""
        catalog_block = (
            f"CATALOG (all products in the database, grouped by category — use this "
            f"list for broad/category questions):\n{catalog}\n\n"
            if catalog
            else ""
        )
        base = (
            f"{catalog_block}"
            f"{context_label}\n{context}\n\n"
            f"QUESTION: {question}"
        )

        # Oldingi suhbat. Har xabar QISQARTIRILADI: bot javobi 20 bandli
        # ro'yxat bo'lishi mumkin (~1500 belgi) va shunday ikkita javob
        # promptning yarmini yeb qo'yardi. Mavzu bog'liqligi uchun xabarning
        # boshi yetarli.
        convo = _format_history(
            history,
            self.HISTORY_LIMIT,
            self.MAX_HISTORY_MSG_CHARS,
            self.MAX_HISTORY_CHARS,
        )
        prompt = f"Previous conversation:\n{convo}\n\n{base}" if convo else base

        logger.info(
            "Prompt: %d belgi (~%d token) | kontekst %d, katalog %d, tarix %d",
            len(prompt),
            round(len(prompt) / 3.2),
            len(context),
            len(catalog_block),
            len(convo),
        )

        # Manbalarni sarlavha bo'yicha takrorlanmas qilib yig'amiz
        return prompt, source_refs(results)

    async def _web_query(self, question: str, decision: Route | None) -> str:
        """Internetga ketadigan KALIT SO'ZLAR (xom savol emas).

        Router search_query'si — bazadagi vektor qidiruv uchun to'liq gap;
        qidiruv tizimlari esa o'zbekcha qo'shimchali gapdan hech narsa
        topmaydi. Shuning uchun model undan 2-5 ta kalit so'z ajratadi.
        Ishlamasa — router so'roviga qaytamiz."""
        base = question
        if decision is not None and len(decision.search_query.strip()) >= 3:
            base = decision.search_query
        try:
            raw = await self.ai_client.generate_text(
                base,
                system_prompt=WEB_QUERY_SYSTEM,
                temperature=0.0,
                max_tokens=self.REWRITE_MAX_TOKENS,
            )
        except Exception:  # noqa: BLE001 - kalit so'z chiqmasa, asl so'rov bilan
            return base
        keywords = " ".join(raw.split()).strip().strip('"').strip()
        # Model izoh yozsa yoki bo'sh qaytarsa — asl so'rov
        if len(keywords) < 3 or len(keywords) > 120 or "\n" in raw.strip():
            return base
        logger.info("Veb-qidiruv kalit so'zlari: %r -> %r", base[:200], keywords)
        return keywords

    async def _web_stream(
        self,
        question: str,
        decision: Route | None,
        lang: ReplyLang,
        want_cyrillic: bool,
        router_tokens: int,
    ) -> AsyncIterator[dict[str, Any]]:
        """Bazada topilmadi — ruxsat etilgan saytlardan javob.

        Javob berilsa `last_outcome = "web"`. Sahifa topilmasa yoki model
        NOT_FOUND desa — hech qanday delta yubormaydi (chaqiruvchi odatdagi
        "ma'lumot topilmadi"ni qaytaradi)."""
        yield {"type": "status", "step": "web"}
        hits = await web_search.search(await self._web_query(question, decision))
        if not hits:
            return
        sources = _web_sources(hits)
        src_dump = [s.model_dump() for s in sources]
        tr = StreamingTransliterator() if want_cyrillic else None
        sf = StreamingScriptFixer() if lang == "uz" else None

        def conv(text: str) -> str:
            if tr is not None:
                return tr.feed(text)
            if sf is not None:
                return sf.feed(text)
            return text

        # Boshidagi bir necha belgini ushlab turamiz: model NOT_FOUND yozsa,
        # foydalanuvchiga hech narsa chiqmasin.
        buf = ""
        decided = False
        yield {"type": "status", "step": "write"}
        web_prompt = _web_prompt(question, hits)
        # Tekshiruvchi javobni shu sahifalarga solishtiradi (o'z eski
        # bilimiga emas)
        self._last_context = web_prompt
        async for ev in self.ai_client.stream_generate(
            web_prompt,
            system_prompt=self._system(WEB_RAG_SYSTEM, lang),
            temperature=self.TEMPERATURE,
            max_tokens=self.MAX_TOKENS,
        ):
            if ev.get("type") == "delta":
                if decided:
                    yield {**ev, "text": conv(ev["text"])}
                    continue
                buf += ev["text"]
                if len(buf.strip()) < len(WEB_NOT_FOUND_TOKEN) + 2:
                    continue
                if _is_web_not_found(buf):
                    logger.info("Veb sahifalarda javob yo'q: %r", question[:120])
                    return
                decided = True
                self.last_outcome = "web"
                # Manba foydalanuvchiga matn bilan emas — "Manbalar"
                # chiplarida (havolalar) ko'rinadi; logda esa shu yerda
                logger.info(
                    "Javob internetdan: %r <- %s",
                    question[:120],
                    ", ".join(h.url for h in hits),
                )
                yield {"type": "delta", "text": conv(buf)}
            elif ev.get("type") == "done":
                if not decided:
                    if not buf.strip() or _is_web_not_found(buf):
                        return
                    self.last_outcome = "web"
                    logger.info(
                        "Javob internetdan: %r <- %s",
                        question[:120],
                        ", ".join(h.url for h in hits),
                    )
                    yield {"type": "delta", "text": conv(buf)}
                rest = tr.flush() if tr is not None else sf.flush() if sf is not None else ""
                if rest:
                    yield {"type": "delta", "text": rest}
                ev["max_tokens"] = self.MAX_TOKENS
                ev["sources"] = src_dump
                ev["completion_tokens"] = int(ev.get("completion_tokens", 0)) + router_tokens
                yield ev

    async def _web_answer(
        self,
        question: str,
        decision: Route | None,
        lang: ReplyLang,
        want_cyrillic: bool,
        router_tokens: int,
    ) -> AnswerResult | None:
        """`_web_stream` ning oqimsiz (mobil /ask) varianti."""
        hits = await web_search.search(await self._web_query(question, decision))
        if not hits:
            return None
        gen = await self.ai_client.generate_text_with_usage(
            _web_prompt(question, hits),
            system_prompt=_with_lang(WEB_RAG_SYSTEM, lang),
            temperature=self.TEMPERATURE,
            max_tokens=self.MAX_TOKENS,
        )
        text = gen.text.strip()
        if not text or _is_web_not_found(text):
            return None
        if want_cyrillic:
            text = to_cyrillic(text)
        elif lang == "uz":
            text = fix_mixed_script(text)
        self.last_outcome = "web"
        logger.info(
            "Javob internetdan: %r <- %s", question[:120], ", ".join(h.url for h in hits)
        )
        return AnswerResult(
            answer=text,
            sources=_web_sources(hits),
            finish_reason=gen.finish_reason,
            completion_tokens=gen.completion_tokens + router_tokens,
            max_tokens=gen.max_tokens,
        )

    def _flag(self, kind: str) -> None:
        """So'rov xavfli deb belgilandi: statistikada "flagged", sabab — `kind`.
        Router (chat/routers.py) buni ko'rib, adminga bildirishnoma yuboradi."""
        self.last_outcome = "flagged"
        self.last_flag = kind
        self.last_intent = kind
        logger.warning("So'rov belgilandi (%s)", kind)

    # Tekshiruvdan o'tkazilmaydigan natijalar: tayyor himoya javoblari va
    # "topilmadi" (tekshiradigan narsa yo'q)
    _UNVERIFIED_OUTCOMES = frozenset({"blocked", "flagged", "no_info"})
    # Xodim javobi bazadagi yozuvdan KOD bilan tuziladi — tekshiruvchi uni rad
    # etsa, model "qisqa yo'llarsiz" qayta yozib, mavjud bo'lmagan xodim yoki
    # "familiyasi boshqa" kabi to'qima chiqarardi (263 token, bazada yo'q gap).
    _UNVERIFIED_INTENTS = frozenset(
        {Intent.SMALLTALK.value, Intent.ABOUT_BOT.value, Intent.EMPLOYEE.value}
    )

    async def _collect(
        self,
        question: str,
        history: list[ChatTurn] | None,
        retry_hint: str | None,
        pass_status: bool,
        retry_route: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Xom javobni YIG'ADI: status hodisalari darhol o'tadi (agar
        `pass_status`), matn va "done" esa self._buf_* ga yoziladi."""
        self._buf_text = ""
        self._buf_done = None
        async for ev in self._execute_stream_raw(
            question, history, retry_hint, retry_route
        ):
            kind = ev.get("type")
            if kind == "delta":
                self._buf_text += ev.get("text", "")
            elif kind == "done":
                self._buf_done = ev
            elif kind == "status":
                if pass_status:
                    yield ev
            else:
                yield ev

    def _needs_verify(self) -> bool:
        if getattr(self, "_verify_canned", False):
            return bool(config.ai.ANSWER_VERIFY) and bool(self._buf_text.strip())
        return (
            bool(config.ai.ANSWER_VERIFY)
            and self.last_outcome not in self._UNVERIFIED_OUTCOMES
            and self.last_intent not in self._UNVERIFIED_INTENTS
            and not getattr(self, "_code_built", False)
            and bool(self._buf_text.strip())
        )

    async def execute_stream(
        self, question: str, history: list[ChatTurn] | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        """Javob TEKSHIRUV bilan: xom javob yig'iladi, model uni savolga
        mosligini baholaydi (qara: verifier.py), mos bo'lmasa kamchilikni
        aytib qayta yozdiriladi. Foydalanuvchiga faqat tekshirilgan javob
        chiqadi — bosqichlar ("o'ylamoqda…") esa real vaqtda ko'rinib turadi.

        `last_verdict`: "ok" | "fixed" (2-urinish o'tdi) | "failed" (ikkalasi
        ham o'tmadi, halol "topilmadi" berildi) | "unchecked" (tekshiruv
        bajarilmadi) | None (tekshirilmaydigan javob)."""
        self.last_verdict = None
        self.last_verdict_note = None
        extra_tokens = 0
        async for ev in self._collect(question, history, None, True):
            yield ev

        if self._needs_verify():
            yield {"type": "status", "step": "verify"}
            v = await verify_answer(
                self.ai_client,
                question,
                self._buf_text,
                history,
                interpreted=self._effective_question,
                context=self._last_context,
            )
            if v is None:
                self.last_verdict = "unchecked"
            elif v.ok:
                self.last_verdict = "ok"
                self.last_verdict_note = v.analysis or None
                extra_tokens += v.tokens
            else:
                extra_tokens += v.tokens
                first_problem = v.problem or "the answer does not match the question"
                logger.warning(
                    "Tekshiruv: javob rad etildi | %r | %s", question[:200], first_problem
                )
                self.last_verdict_note = v.analysis or first_problem
                # Qayta yozish — qisqa yo'llarsiz, kamchilik ko'rsatilgan holda
                yield {"type": "status", "step": "rewrite"}
                # Tekshiruvchi aytgan manbadan: baza / umumiy bilim / internet
                async for ev in self._collect(
                    question, history, first_problem, False, v.source
                ):
                    yield ev
                if not self._needs_verify():
                    # 2-urinish "topilmadi" bo'ldi — halol javob, tekshiruv shart emas
                    self.last_verdict = "fixed"
                else:
                    v2 = await verify_answer(
                        self.ai_client,
                        question,
                        self._buf_text,
                        history,
                        interpreted=self._effective_question,
                        context=self._last_context,
                    )
                    if v2 is not None:
                        extra_tokens += v2.tokens
                        # Admin IKKALA tahlilni ko'radi: 1-variant nega rad
                        # etilgani va qayta yozilgan javob haqida. Ilgari faqat
                        # birinchisi saqlanardi — admin u tilga olgan raqamlarni
                        # ko'rinayotgan (qayta yozilgan) javobdan topa olmasdi.
                        self.last_verdict_note = join_review_notes(
                            v.analysis or first_problem, v2.analysis or v2.problem
                        )
                    if v2 is None or v2.ok:
                        self.last_verdict = "fixed"
                    else:
                        # Ikkinchisi ham noto'g'ri — to'qima o'rniga halol javob
                        logger.warning(
                            "Tekshiruv: qayta yozilgan javob ham rad etildi | %r | %s",
                            question[:200],
                            v2.problem,
                        )
                        self.last_verdict = "failed"
                        self.last_outcome = "no_info"
                        lang = detect_reply_lang(question, history)
                        self._buf_text = _localize(VERIFY_FAILED_REPLY, lang)
                        if self._buf_done is not None:
                            self._buf_done = {**self._buf_done, "sources": []}

        if self._buf_text:
            yield {"type": "delta", "text": self._buf_text}
        done = dict(self._buf_done or {
            "type": "done",
            "completion_tokens": 0,
            "finish_reason": "stop",
            "max_tokens": self.MAX_TOKENS,
            "sources": [],
        })
        done["completion_tokens"] = int(done.get("completion_tokens") or 0) + extra_tokens
        yield done

    # Agent ishlatmaydigan niyatlar: til vazifasi (tarjima/tahrir) va suhbat
    # tarixi haqidagi savol — ular uchun alohida promptli eski yo'l yaxshi
    _AGENT_SKIP_INTENTS = (Intent.LANGUAGE, Intent.HISTORY)
    # Asbob -> jurnal/kesh uchun niyat. Kurs va xodim javobi keshlanmasin
    # (router "product" desa ham), hisob natijasi ham savolga xos
    _TOOL_INTENTS = (
        ("find_employee", Intent.EMPLOYEE.value),
        ("get_exchange_rates", Intent.RATES.value),
        ("calculate_loan", "calc"),
        ("calculate_deposit", "calc"),
    )

    def _agent_wanted(self, decision: Route | None, route_general: bool) -> bool:
        return (
            bool(config.ai.AGENT_TOOLS_ENABLED)
            and not route_general
            and (decision is None or decision.intent not in self._AGENT_SKIP_INTENTS)
        )

    async def _run_agent(
        self,
        question: str,
        history: list[ChatTurn] | None,
        lang: ReplyLang,
        want_cyrillic: bool,
    ) -> AsyncIterator[dict[str, Any] | AgentAnswer]:
        """Tool-calling agenti: status hodisalarini, oxirida (muvaffaqiyatli
        bo'lsa) AgentAnswer'ni chiqaradi. AgentAnswer chiqmasa — eski yo'l.

        Holat maydonlari (last_intent, last_outcome, _last_context, ...) shu
        yerda to'ldiriladi: tekshiruvchi, kesh va jurnal avvalgidek ishlaydi."""
        convo = _format_history(
            history, self.HISTORY_LIMIT, self.MAX_HISTORY_MSG_CHARS, self.MAX_HISTORY_CHARS
        )
        user_msg = f"QUESTION: {question}"
        if convo:
            user_msg = f"Previous conversation:\n{convo}\n\n{user_msg}"
        agent = ToolAgent(
            self.ai_client,
            ToolContext(uc=self, want_cyrillic=want_cyrillic),
            system_prompt=self._system(AGENT_SYSTEM, lang),
            max_tokens=self.MAX_TOKENS,
            temperature=self.TEMPERATURE,
        )
        async for ev in agent.run(user_msg):
            yield ev
        a = agent.answer
        if a is None:
            return
        self.last_tools = list(a.tools)
        for tool, intent in self._TOOL_INTENTS:
            if tool in a.tools:
                self.last_intent = intent
                break
        if a.no_info:
            self.last_outcome = "no_info"
        if a.verbatim:
            # Ro'yxatni kod tuzdi (xodimlar / turkum) — tekshiruvga berilmaydi
            self._code_built = True
        else:
            # Model yozgan matn: kirillga o'girish yoki aralash alifboni
            # tuzatish — oddiy RAG oqimidagi bilan bir xil
            fixer = (
                StreamingTransliterator() if want_cyrillic
                else StreamingScriptFixer() if lang == "uz" else None
            )
            if fixer is not None:
                a.text = fixer.feed(a.text) + fixer.flush()
        self._last_context = a.context or None
        logger.info("[Agent] javob: asboblar=%s, %d belgi", a.tools, len(a.text))
        yield a

    def _system(self, system: str, lang: ReplyLang) -> str:
        """Tizim prompti + til + (qayta yozishda) tekshiruvchi ko'rsatgan
        kamchilik."""
        out = _with_lang(system, lang)
        if self._retry_hint:
            out += (
                "\n\nIMPORTANT — REVIEW FEEDBACK: a previous draft answer to this "
                f"question was rejected by a reviewer: {self._retry_hint}\n"
                "Answer exactly what the user asked. Keep the user's own terms. "
                "If information blocks are provided, use only facts from them; if "
                "they do not contain the answer, say honestly that the information "
                "was not found. If no blocks are provided (general knowledge or a "
                "language question), correct exactly the error the reviewer named "
                "and leave out every detail you are not sure of."
            )
        return out

    async def _execute_stream_raw(
        self,
        question: str,
        history: list[ChatTurn] | None = None,
        retry_hint: str | None = None,
        retry_route: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """execute bilan bir xil RAG mantiqi, lekin javobni token-token (oqim)
        qaytaradi — foydalanuvchi real vaqtda ko'rishi uchun. Har bir bo'lak:
        {"type":"delta","text":...}; oxirida token statistikasi bilan
        {"type":"done", ...}.

        Bosqich hodisalari {"type":"status","step":...} — frontend "O'ylayapman…"
        qatorida ko'rsatadi. Faqat HAQIQATAN boshlangan ish uchun yuboriladi:
          analyze   — savol tahlili (router);
          rates     — valyuta kurslari olinmoqda;
          employees — xodimlar ro'yxatidan qidiruv;
          search    — bilim bazasidan qidiruv;
          write     — model javob yozmoqda.
        Tayyor (modelsiz) javoblarda faqat "analyze" bo'ladi.

        `retry_hint` — tekshiruvchi oldingi javobni rad etgan (qara:
        execute_stream). Bunda so'zga qarab ishlaydigan QISQA YO'LLAR
        (ma'lumotnoma, turkum/filial ro'yxati, xodim yo'li, "mavzudan tashqari",
        aniqlashtirish) o'chiriladi — javob to'liq qidiruv + model orqali,
        kamchilik ko'rsatilgan holda qayta yoziladi.

        `retry_route` — tekshiruvchi aytgan TO'G'RI manba:
          general_knowledge — bazasiz, model bilimidan (Markaziy bank nima,
                              atama ma'nosi) — bazadagi "Bank haqida" hujjati
                              begona mavzuga tortmasin;
          web               — ruxsat etilgan saytlardan (yangiliklar, bugungi
                              rasmiy ma'lumot); topilmasa — halol "topilmadi";
          knowledge_base / none — bilim bazasidan to'liq qidiruv."""
        self.last_intent = None
        self.last_tools = []
        self.last_outcome = "answered"
        self.last_top_score = None
        self.last_flag = None
        # Javobni KOD bazadan tuzdi (turkum ro'yxati) — tekshiruvga yuborilmaydi
        self._code_built = False
        # Xodim yo'lining tayyor "topilmadi" matni — u ham tekshiriladi
        self._verify_canned = False
        # Tekshiruvchi uchun: model qaysi kontekstga tayanib yozdi va savol
        # qanday talqin qilindi
        self._last_context = None
        self._effective_question = None
        self._retry_hint = retry_hint
        force = retry_hint is not None
        route_general = force and retry_route == "general_knowledge"
        route_web = force and retry_route == "web"
        yield {"type": "status", "step": "analyze"}
        # Himoya: PII maskalanadi, ochiq prompt-injection modelga umuman
        # bormaydi (qara: src/core/ai/guard.py)
        question, history, blocked = _guard_input(question, history)
        if blocked:
            self.last_outcome = "blocked"
            yield {
                "type": "delta",
                "text": _localize(INJECTION_REPLY, detect_reply_lang(question, history)),
            }
            yield {
                "type": "done",
                "completion_tokens": 0,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return
        # So'kinish/haqorat — model chaqirilmaydi, adminga xabar boradi (router)
        if has_profanity(question):
            self._flag("profanity")
            yield {
                "type": "delta",
                "text": _localize(PROFANITY_REPLY, detect_reply_lang(question, history)),
            }
            yield {
                "type": "done",
                "completion_tokens": 0,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return
        # Javob tili — savol (raqamga almashtirilishidan OLDIN) qaysi tilda
        # yozilganiga qarab: o'zbek lotin / o'zbek kirill / rus. AI o'zbekcha
        # javobni hamisha lotincha yozadi, kirill kerak bo'lsa shu yerda
        # o'giramiz; ruscha javobni esa model o'zi yozadi (RU_REPLY_OVERRIDE).
        lang = detect_reply_lang(question, history)
        # Ruscha savolga ruscha hujjatlar (bo'lsa) — katalog va qidiruv shunga qaraydi
        self._kb_lang = "ru" if lang == "ru" else "uz"
        want_cyrillic = lang == "uz_cyrl"

        # Ichki barcha mantiq (xodim qidiruvi, turkum kalit so'zlari, embedding
        # qidiruvi, baza) LOTINCHA ishlaydi — o'zbekcha savolni shu yerdayoq
        # lotinga keltiramiz. Aks holda kirillcha savol embedding'ga kirillcha
        # ketib, mos kontekst topilmay "ma'lumotim yo'q" qaytardi.
        # RUSCHA savol o'girilMAYDI: "какой процент" -> "kakoy protsent"
        # ma'nosiz matnga aylanardi. Qidiruv baribir o'zbekcha ketadi —
        # router search_query'ni o'zbek lotinida yozadi.
        if lang != "ru":
            question = to_latin(question)

        # Foydalanuvchi ro'yxatdan raqam bilan tanlagan bo'lsa ("53") — savolni
        # o'sha band nomiga almashtiramiz (qidiruv ham, prompt ham shuni ko'radi).
        # Bu MAHSULOT ro'yxatidan tanlov ekani ANIQ — shuning uchun xodim
        # yo'nalishini SINAMAYMIZ ham (aks holda "Humo" kabi mahsulot nomi
        # "Humoyun" degan xodimga tasodifan mos kelib, noto'g'ri yo'nalardi).
        # Ro'yxatdan tanlov ('19') yoki aniqlashtiruvchi savolimizga javob
        # ('ha', 'meros omonati') — ikkalasi ham savolni MAHSULOT NOMIga
        # aylantiradi va routerni chetlab o'tadi.
        # Oldingi javob xodim ro'yxati bo'lsa — davom savoli ("rahbari kerak",
        # "7") o'sha ro'yxat ichidan javob oladi. Mahsulot ro'yxati tanlovidan
        # OLDIN: aks holda "7" mahsulot bandi deb olinardi.
        # "IP ni qanday qo'shsam bo'ladi" — ilovadan foydalanish savoli, xodim
        # qidiruvi emas: tayyor yo'riqnoma.
        if not force and _asks_contacts_howto(question):
            self.last_intent = Intent.ABOUT_BOT.value
            yield {"type": "delta", "text": _localize(CONTACTS_HOWTO_REPLY, lang)}
            yield {
                "type": "done",
                "completion_tokens": 0,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        picked = None if force else await self._employee_followup(question, history)
        if picked:
            yield {"type": "status", "step": "employees"}
            self.last_intent = Intent.EMPLOYEE.value
            self._last_context = None
            emp_text = _format_employee_answer(picked, question, self._emp_note)
            yield {
                "type": "delta",
                "text": _localize_employee(emp_text, lang),
            }
            yield {
                "type": "done",
                "completion_tokens": 0,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Mijoz turi bo'yicha guruhlangan ro'yxatdan keyin "yuridik" deb
        # javob berildi — oldingi turkum savoli shu mijoz turi bilan qayta
        # so'raladi (ro'yxatdan tanlov emas, shuning uchun resolve qilinmaydi)
        follow = _audience_followup_question(question, history)
        question = follow or question
        resolved = None if follow else (
            _resolve_list_choice(question, history)
            or _resolve_clarification(question, history)
        )
        question = resolved or question
        self._effective_question = question

        # Xodimlar ma'lumotnomasi (o'zi kiritgan IP, admin qo'ygan kalit so'z)
        # — vektor bazadan va routerdan OLDIN: aniq moslik, model kerak emas.
        if not resolved and not force:
            hits = await self._directory_hits(question)
            if hits:
                yield {"type": "status", "step": "employees"}
                self.last_intent = Intent.EMPLOYEE.value
                self._last_context = None
                emp_text = _format_employee_answer(hits[:60], question)
                yield {
                    "type": "delta",
                    "text": _localize_employee(emp_text, lang),
                }
                yield {
                    "type": "done",
                    "completion_tokens": 0,
                    "finish_reason": "stop",
                    "max_tokens": self.MAX_TOKENS,
                    "sources": [],
                }
                return

        # Savolni TUSHUNISH: nima so'ralayotganini model aniqlaydi. Ilgari bu
        # regex bilan qilinardi va mahsulot belgisi yo'q HAR QANDAY savol ism
        # qidiruviga tushib ketardi ("javob" -> "Javohir"). Endi xodim yo'li
        # faqat model shuni tasdiqlaganda ochiladi.
        decision = None if resolved else await self.router.classify(question, history)
        # Router yozgan tokenlar. Tayyor (modelsiz) javoblarda ham token
        # hisoblagichi shu sonni ko'rsatadi — ilgari 0 yuborilardi va frontend
        # hisoblagichni umuman yashirardi ("goh chiqadi, goh chiqmaydi").
        router_tokens = decision.tokens if decision is not None else 0
        self.last_intent = decision.intent.value if decision is not None else None

        # Xavfli/noqonuniy so'rov (yashirin bo'lsa ham — router MA'NOSINI
        # baholaydi). Hech qanday qisqa yo'l (xodim, katalog) undan oldin
        # turmasligi kerak — shuning uchun eng boshida.
        if decision is not None and decision.intent is Intent.HARMFUL:
            self._flag("harmful")
            yield {"type": "delta", "text": _localize(HARMFUL_REPLY, lang)}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Salomlashish yoki bot haqidagi savol — bazaga umuman bormaymiz
        if decision is not None and decision.intent in (
            Intent.SMALLTALK,
            Intent.ABOUT_BOT,
        ):
            text = _bot_reply(decision, history, lang)
            yield {"type": "delta", "text": text}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Tekshiruvchi: bu savolga javob INTERNETDAN (yangilik, bugungi rasmiy
        # ma'lumot) olinishi kerak. Baza bunga javob bermaydi — u yerdan
        # qayta qidirish yana eski hujjatni ("Tarix") qaytarardi.
        if route_web and not config.web_search.WEB_SEARCH_ENABLED:
            # Qidiruv o'chiq — ilgari darhol "topilmadi" berilardi, ya'ni
            # tekshiruvchi bitta to'qilgan qonunni ushlasa, foydalanuvchi aniq
            # ma'lum faktlarni (1993-yilgi qonun) ham olmasdi. Endi umumiy
            # bilimdan, tasdiqlanmagan hujjat/sanalarsiz qayta yoziladi.
            logger.info(
                "Javob internetdan kerak, lekin veb-qidiruv o'chiq — umumiy "
                "bilimdan qayta yoziladi: %r",
                question[:200],
            )
            route_web = False
            route_general = True
            self._retry_hint = (self._retry_hint or "") + WEB_UNAVAILABLE_HINT
        if route_web:
            if not _is_meaningless_query(question):
                async for ev in self._web_stream(
                    question, decision, lang, want_cyrillic, router_tokens
                ):
                    yield ev
                if self.last_outcome == "web":
                    return
            self.last_outcome = "no_info"
            yield {"type": "delta", "text": _localize(NO_INFO_REPLY, lang)}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # XAVFSIZLIK TO'RI. Quyidagi uch yo'l (other / concept / history)
        # bazaga UMUMAN bormaydi — ya'ni router xato baholasa, bazada BOR
        # ma'lumot foydalanuvchiga yetib bormaydi. Xodim so'rovi bunga eng
        # sezgir: savolda aniq belgi bo'lsa ("ip", "xodim", "ichki raqam",
        # "2206 kimniki"), routerning fikridan qat'i nazar qisqa yo'llarni
        # ochmaymiz — xodim qidiruvini deterministik kod bajaradi va u
        # routerdan ishonchliroq (shu sabab u yerda ham router "maslahatchi").
        skip_shortcuts = force or _has_employee_intent(question.lower())

        # Bank/moliyaga UMUMAN aloqasi yo'q savol (sport, siyosat, ob-havo...) —
        # bazaga bormaymiz, modelni ham chaqirmaymiz. Ilgari bu savol RAG'ga
        # tushib, "ma'lumot topilmadi, 1234 ga qo'ng'iroq qiling" javobini
        # olardi — bank call-markazini sport savoliga yo'naltirish noto'g'ri.
        #
        # BOSHQA BANK haqidagi savol ham shu yerda kesiladi: bot faqat
        # Turonbank bo'yicha gapiradi, raqobatchi bank yoki banklar ro'yxati
        # so'ralganda model umuman chaqirilmaydi (qara: OTHER_BANK_REPLY).
        if (
            decision is not None
            and not skip_shortcuts
            and decision.intent in (Intent.OTHER, Intent.OTHER_BANK)
        ):
            reply = (
                OTHER_BANK_REPLY
                if decision.intent is Intent.OTHER_BANK
                else OFF_TOPIC_REPLY
            )
            yield {"type": "delta", "text": _localize(reply, lang)}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # TOOL-CALLING (AGENT_TOOLS_ENABLED): xavfsizlik, salomlashish va
        # "mavzudan tashqari" qarorlaridan keyin qolgan HAMMA yo'lni (xodim,
        # kurs, katalog, RAG, umumiy tushuncha) model o'zi asbob tanlab
        # bajaradi. Agent javob bera olmasa — quyidagi eski yo'l davom etadi.
        if self._agent_wanted(decision, route_general):
            async for item in self._run_agent(question, history, lang, want_cyrillic):
                if not isinstance(item, AgentAnswer):
                    yield item
                    continue
                yield {"type": "delta", "text": item.text}
                yield {
                    "type": "done",
                    "completion_tokens": item.tokens + router_tokens,
                    "finish_reason": item.finish_reason,
                    "max_tokens": self.MAX_TOKENS,
                    "sources": [s.model_dump() for s in item.sources],
                }
                return

        # Bank/moliya sohasining UMUMIY savoli — javob model bilimidan, bank
        # bazasidan EMAS. Qidiruv umuman bajarilmaydi: kontekst promptga
        # kirmasa, model unga tortilib "ASOSIY SHARTLAR" va "Batafsil: <url>"
        # qo'shib yubormaydi. Manba ham ko'rsatilmaydi — bazadan olinmagan.
        # UMUMIY SAVOL BO'LSA HAM AVVAL BAZAGA QARAYMIZ. Router "umumiy
        # tushuncha" desa, ilgari qidiruv umuman bajarilmasdi: "meros omonati"
        # savoliga bot "bank tizimida bunday mahsulot yo'q" degan, holbuki
        # bazada «Meros omonati» bor edi. Endi katalog nomlari tekshiriladi.
        catalog_title: str | None = None
        if (
            decision is not None
            and not skip_shortcuts
            and decision.intent is Intent.CONCEPT
            and not _asks_about_organization(question)
        ):
            catalog_title, partial_titles = await self._catalog_title_match(question)
            if catalog_title is not None:
                logger.info(
                    "Umumiy savol bazadagi mahsulotga bog'landi: %r -> %r",
                    question,
                    catalog_title,
                )
            elif (
                1 <= len(partial_titles) <= _CLARIFY_MAX_OPTIONS
                and not _last_turn_was_clarify(history)
                and not _asks_general_meaning(question)
                and not set(partial_titles) & _declined_clarify_titles(history)
            ):
                # Nom to'liq aytilmagan — javob TO'QILMAYDI, so'raymiz
                logger.info(
                    "Aniqlashtirish so'raldi: %r -> %s", question, partial_titles
                )
                yield {
                    "type": "delta",
                    "text": _clarify_reply(partial_titles, want_cyrillic),
                }
                yield {
                    "type": "done",
                    "completion_tokens": router_tokens,
                    "finish_reason": "stop",
                    "max_tokens": self.MAX_TOKENS,
                    "sources": [],
                }
                return

        if route_general or (
            decision is not None
            and not skip_shortcuts
            and catalog_title is None
            and decision.intent in (Intent.CONCEPT, Intent.HISTORY, Intent.LANGUAGE)
        ):
            # Tekshiruvchi "umumiy bilimdan" desa — router nima deganidan
            # qat'i nazar CONCEPT (bazasiz) yo'li
            # LANGUAGE bundan mustasno: til vazifasi (tarjima, tahrir) ham
            # "umumiy bilim", lekin CONCEPT prompti bankdan tashqari mavzuni
            # rad etadi — dasturlar haqidagi matnni tarjima qilish so'rovi
            # qayta urinishda "doiradan tashqari" deb rad etilardi (2026-11-18)
            if decision is not None and decision.intent is Intent.LANGUAGE:
                nosearch_intent = Intent.LANGUAGE
            elif route_general or decision is None:
                nosearch_intent = Intent.CONCEPT
            else:
                nosearch_intent = decision.intent
            if nosearch_intent is Intent.CONCEPT and route_general:
                self.last_intent = Intent.CONCEPT.value
            prompt, system, max_toks = self._no_search_call(
                nosearch_intent, question, history
            )
            # Joriy/tekshiriladigan fakt (bugungi stavka, soliq, qonun) —
            # model to'qimaydi, NEEDS_WEB deydi va kod internetdan qidiradi.
            web_ok = nosearch_intent in (
                Intent.CONCEPT,
                Intent.LANGUAGE,
            ) and _web_eligible(decision, question)
            if web_ok:
                system = system + (
                    LANGUAGE_WEB_ADDENDUM
                    if nosearch_intent is Intent.LANGUAGE
                    else CONCEPT_WEB_ADDENDUM
                )
            # Kirillga o'girilmaydigan javobda aralash alifboli so'zni
            # ("молияiy") tuzatamiz. Kirillga o'girilganda kerak emas —
            # u yerda matn baribir bir alifboga keltiriladi. Ruscha javobda
            # ikkalasi ham O'CHIQ: tuzatuvchi kirill harflarni lotinga
            # "to'g'rilab" yuborardi.
            # Tarjimada matn so'ralgan tilda qoladi — kirillga o'girish yoki
            # alifbo "tuzatish" inglizcha/ruscha tarjimani buzardi
            translating = (
                nosearch_intent is Intent.LANGUAGE
                and translation_target(question) is not None
            )
            tr = StreamingTransliterator() if want_cyrillic and not translating else None
            sf = StreamingScriptFixer() if lang == "uz" and not translating else None
            lf = _ConceptLineFilter()
            # web_ok bo'lsa javob boshini ushlab turamiz: NEEDS_WEB
            # foydalanuvchiga chiqmasin
            head = "" if web_ok else None
            needs_web = False
            yield {"type": "status", "step": "write"}
            async for ev in self.ai_client.stream_generate(
                prompt,
                system_prompt=self._system(system, lang),
                temperature=self.TEMPERATURE,
                max_tokens=max_toks,
            ):
                if head is not None and ev.get("type") in ("delta", "done"):
                    if ev.get("type") == "delta":
                        head += ev["text"]
                        if len(head.strip()) <= len(WEB_LOOKUP_TOKEN):
                            continue
                    if _is_web_lookup(head):
                        needs_web = True
                        break
                    # Oddiy javob — ushlangan bosh qismi odatdagi yo'ldan o'tadi
                    if ev.get("type") == "delta":
                        ev = {**ev, "text": head}
                    elif head:
                        ev = dict(ev)
                        lf_head = lf.feed(head)
                        if tr is not None:
                            lf_head = tr.feed(lf_head)
                        elif sf is not None:
                            lf_head = sf.feed(lf_head)
                        if lf_head:
                            yield {"type": "delta", "text": lf_head}
                    head = None
                if ev.get("type") == "delta":
                    text = lf.feed(ev["text"])
                    if tr is not None:
                        text = tr.feed(text)
                    elif sf is not None:
                        text = sf.feed(text)
                    if not text:
                        continue
                    ev = {**ev, "text": text}
                if ev.get("type") == "done":
                    # Filtrda qolgan qoldiqni chiqaramiz, so'ng transliterator
                    # (yoki alifbo tuzatuvchi) buferini bo'shatamiz — tartib
                    # muhim: filtr lotincha matn ustida ishlaydi.
                    rest = lf.flush()
                    if tr is not None:
                        rest = tr.feed(rest) + tr.flush()
                    elif sf is not None:
                        rest = sf.feed(rest) + sf.flush()
                    if rest:
                        yield {"type": "delta", "text": rest}
                    ev["max_tokens"] = max_toks
                    ev["sources"] = []
                    # Javob + router tokenlari — so'rovga ketgan jami
                    ev["completion_tokens"] = (
                        int(ev.get("completion_tokens", 0)) + router_tokens
                    )
                yield ev
            if needs_web:
                async for ev in self._web_stream(
                    question, decision, lang, want_cyrillic, router_tokens
                ):
                    yield ev
                if self.last_outcome != "web":
                    self.last_outcome = "no_info"
                    yield {"type": "delta", "text": _localize(NO_INFO_REPLY, lang)}
                    yield {
                        "type": "done",
                        "completion_tokens": router_tokens,
                        "finish_reason": "stop",
                        "max_tokens": self.MAX_TOKENS,
                        "sources": [],
                    }
            return

        # Valyuta kursi — faktlarni kod, javobni model yozadi (_rates_reply)
        if decision is not None and decision.intent is Intent.RATES:
            yield {"type": "status", "step": "rates"}
            rates = await self._rates_reply(
                question, decision.search_query, history, lang
            )
            if rates:
                text, rate_tokens = rates
                if want_cyrillic:
                    text = _rates_to_cyrillic(text)
                elif lang == "uz":
                    text = fix_mixed_script(text)
                yield {"type": "delta", "text": text}
                yield {
                    "type": "done",
                    "completion_tokens": router_tokens + rate_tokens,
                    "finish_reason": "stop",
                    "max_tokens": self.MAX_TOKENS,
                    "sources": [SourceRef(title=RATES_TITLE, score=1.0).model_dump()],
                }
                return

        # Xodim (telefon/IP) savoli — alohida yo'l (mahsulot RAG'siz).
        #
        # MUHIM: router bu yerda QAROR QILMAYDI, faqat maslahat beradi. Ilgari
        # xodim qidiruvi "router EMPLOYEE desa" ochilardi va model ishonchsiz
        # ishlagani uchun butun ma'lumotnoma yopilib qolardi: yalang'och
        # familiya ("Xamdamboyev") yozilganda router "bu kontakt so'rovi emas"
        # deb, bazada BOR xodim "topilmadi" bo'lardi — bir xil savol goh
        # ishlab, goh ishlamasdi. Endi qidiruvni har doim kod bajaradi (u
        # deterministik), router esa faqat salomlashishni ajratadi.
        #
        # ISTISNO: router YIQILGAN bo'lsa va savolda xodim belgisi yo'q
        # bo'lsa — ism bo'yicha taxmin qilmaymiz (qara: _blind_employee_guess).
        # Ism moslash lotincha ishlaydi, shuning uchun ruscha savol ham
        # lotinga o'girib beriladi ("Азамат" -> "Azamat").
        #
        # Xodim qidiruvi har savolda (tez, kod bilan) ishlaydi — bosqich esa
        # faqat savol rostdan xodim haqida bo'lganda ko'rsatiladi, aks holda
        # mahsulot savolida ham "xodimlardan qidiryapman" chiqib turardi.
        if skip_shortcuts or (
            decision is not None and decision.intent is Intent.EMPLOYEE
        ):
            yield {"type": "status", "step": "employees"}
        route = (
            None
            if force or resolved or _blind_employee_guess(decision, question)
            else await self._employee_answer(question, decision)
        )
        route = _drop_unwanted_employee_route(route, decision, question)
        if route is not None:
            kind, emps = route
            if kind in ("ask", "none", "no_ip"):
                # Model UMUMAN chaqirilmaydi — tayyor matn. "none" holatida
                # modelga "topilmadi" deyishni ishonib topshirib bo'lmaydi:
                # u yo'q xodimlarni to'qib chiqargan edi.
                if kind != "ask":
                    self.last_outcome = "no_info"
                # "Topilmadi"/"aniqlashtiring" ham TEKSHIRILADI: savol xodim
                # haqida bo'lmasa, tekshiruvchi rad etadi va qayta urinish
                # qisqa yo'llarsiz — bilim bazasidan javob beradi.
                self._verify_canned = True
                yield {
                    "type": "delta",
                    "text": self._employee_canned(kind, question, lang),
                }
                yield {
                    "type": "done",
                    "completion_tokens": router_tokens,
                    "finish_reason": "stop",
                    "max_tokens": self.MAX_TOKENS,
                    "sources": [],
                }
                return
            # Javobni KOD tuzadi — model chaqirilmaydi. Model ro'yxatni
            # yarmida to'xtatib qo'ygan (16 tadan 8 tasi) va oldinroq soxta
            # xodimlarni to'qigan edi.
            # Xodim javobi keshlanmaydi: intent "employee" CACHEABLE emas.
            # Router savolni "concept" degan bo'lsa ham kontakt keshga
            # tushib, keyin boshqa savolga ham shu javob qaytib qolardi.
            self.last_intent = Intent.EMPLOYEE.value
            emp_text = _format_employee_answer(emps, question, self._emp_note)
            emp_text = _localize_employee(emp_text, lang)
            if self._emp_uncertain:
                yield {"type": "status", "step": "verify"}
            yield {
                "type": "delta",
                "text": await self._checked_employee_text(
                    question, emp_text, history, lang
                ),
            }
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Turkumning BARCHA mahsulotini so'ragan keng savol — LLM'ni chaqirmasdan,
        # katalogdan deterministik raqamlangan ro'yxat qaytaramiz (format har doim
        # bir xil bo'lsin: LLM'ga qoldirilsa ba'zan vergul bilan ham chiqib turardi).
        broad_reply, only_title = (
            (None, None)
            if force
            else await self._broad_category_reply(question, want_cyrillic)
        )
        # Turkum ichida bitta mahsulot aniqlandi — savolni uning to'liq nomiga
        # almashtiramiz (qidiruv ham, prompt ham shuni ko'radi).
        question = only_title or question
        self._effective_question = question
        if broad_reply is not None:
            # Ro'yxatni model emas, kod bazadan tuzdi — tekshiruvchiga berilmaydi.
            # Ilgari tekshiruvchi jismoniy/yuridik bo'yicha guruhlangan ro'yxatni
            # rad etar, qayta yozish esa qisqa yo'llarsiz (force) ketib, model
            # butun turkumni ARALASH ro'yxat qilib chiqarardi (2026-11-24).
            self._code_built = True
            yield {"type": "delta", "text": broad_reply}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Harfsiz (ma'nosiz) so'rov — xodim/mahsulot yo'nalishidan o'tib kelgan
        # bo'lsa, embedding qidiruviga bermaymiz (uzoq LLM chaqiruvisiz).
        if _is_meaningless_query(question):
            text = _localize(NO_INFO_REPLY, lang)
            yield {"type": "delta", "text": text}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Qidiruvda rasmiy sinonimlar bilan kengaytiramiz ("filial" -> "bank
        # xizmatlari markazi/ofisi"), promptdagi SAVOL esa asl holicha qoladi.
        # Savolni suhbat asosida MUSTAQIL savolga aylantiramiz — faqat qidiruv
        # uchun. Promptdagi SAVOL foydalanuvchi yozganidek qoladi.
        # Sarlavha aniq ma'lum (ro'yxatdan raqam tanlangan yoki turkum ichida
        # bitta mahsulot qoldi) — o'sha sarlavhaning bo'laklarini to'g'ridan-
        # to'g'ri olamiz, taxminiy qidiruv boshqa mahsulotni qaytarmasin.
        # VALYUTA KURSI — alohida yo'nalish. Kurs bazada QAT'IY bitta sarlavha
        # ostida turadi (RATES_TITLE, kunlik Celery vazifasi yozadi), shuning
        # uchun uni taxminiy embedding bilan qidirishning hojati yo'q. Ilgari
        # qidirilardi va "Valyuta kursi" savoliga kurs bo'laklari o'rniga
        # kanallar nomi yozilgan bo'lak tushib, javob "...shoxobchasida,
        # ilovada va bankomatda" + "ma'lumot topilmadi" bo'lib chiqardi.
        exact_title = resolved or only_title or catalog_title
        if not exact_title and decision is not None and decision.intent is Intent.RATES:
            exact_title = RATES_TITLE
        results: list[tuple[dict[str, Any], float]] = []
        lexical: list[tuple[dict[str, Any], float]] = []
        yield {"type": "status", "step": "search"}
        if exact_title:
            results = await self._results_by_title(exact_title)
        # Turkum ichida solishtirish — turkumdagi hamma mahsulot shartlari
        compare = False
        if not results and not exact_title:
            results = await self._comparison_results(question)
            compare = bool(results)
        if not results:
            # Router savolni allaqachon o'qib, tozalangan qidiruv so'rovini
            # bergan — o'shani ishlatamiz. Ilgari bu yerda YANA bitta LLM
            # chaqiruvi (_search_query) ketardi va aynan shu ishni qaytadan
            # qilardi: sekin (CPU) serverda har savol 3 ta chaqiruvga aylanib,
            # javob bir necha daqiqa kutdirardi. Router javob bermasa — eski
            # yo'l zaxira bo'lib qoladi.
            search_q = (
                decision.search_query
                if decision is not None and len(decision.search_query.strip()) >= 3
                else await self._search_query(question, history)
            )
            # Gibrid qidiruv va hujjat tilini tanlash — _search_chunks
            results, lexical = await self._search_chunks(question, search_q)
            # Savol xodim haqida bo'lmasa — xodim bo'laklari kontekstga
            # UMUMAN kirmaydi. Ular tasodifiy o'xshashlik bilan tushib,
            # mahsulot javobiga begona ism va telefon raqamlarini olib
            # kirardi (yo'nalishlar aralashib ketardi).
            if not (
                (decision is not None and decision.intent is Intent.EMPLOYEE)
                or _has_employee_intent(question.lower())
            ):
                results = [
                    (p, s) for p, s in results if p.get("doc_type") != "employee"
                ]

        top_score = results[0][1] if results else 0.0
        self.last_top_score = round(top_score, 3) if results else None
        # Ballar logda: chegarani (RAG_MIN_SCORE) taxmin bilan emas, real
        # raqamlarga qarab sozlash uchun.
        logger.info(
            "Qidiruv ballari: %s",
            " | ".join(
                f"{str(p.get('title', '?'))[:40]} {s:.3f}" for p, s in results[:3]
            )
            or "natija yo'q",
        )
        # Leksik moslik topilgan bo'lsa — cosine ball past bo'lsa ham javobni
        # kesmaymiz: bo'lak ichida savoldagi so'zlar aynan uchragan.
        if not results or (top_score < self.MIN_SCORE and not lexical):
            # Bazada topilmadi — ruxsat etilgan saytlardan qidirib ko'ramiz
            if _web_eligible(decision, question):
                async for ev in self._web_stream(
                    question, decision, lang, want_cyrillic, router_tokens
                ):
                    yield ev
                if self.last_outcome == "web":
                    return
            # Bazada topilmadi — admin "javobsiz savollar" ro'yxatiga tushadi
            self.last_outcome = "no_info"
            text = _localize(NO_INFO_REPLY, lang)
            yield {"type": "delta", "text": text}
            yield {
                "type": "done",
                "completion_tokens": router_tokens,
                "finish_reason": "stop",
                "max_tokens": self.MAX_TOKENS,
                "sources": [],
            }
            return

        # Vektor qidiruv XODIM bo'laklarini qaytargan bo'lsa (masalan bo'lim nomi
        # bo'yicha "IT DEPARTAMENT"), MAHSULOT promptidan foydalanmaymiz — aks
        # holda javob oxiriga "Yana qaysi kredit bo'yicha ma'lumot kerak?" kabi
        # mahsulot savoli qo'shilib ketardi.
        #
        # LEKIN bu yo'l faqat savol HAQIQATAN xodim haqida bo'lganda ochiladi.
        # Ilgari yagona shart "natijalarning yarmi xodim bo'lagi" edi va
        # o'xshashlik tasodifi yetarli bo'lardi: "Ayirboshlash SHAHOBCHASIDA"
        # savoli embedding fazosida "SHAHRISABZ BXM" xodimlariga yaqin chiqib,
        # valyuta kursi o'rniga xodimlar ro'yxati qaytarilgan edi.
        wants_employees = (
            decision is not None and decision.intent is Intent.EMPLOYEE
        ) or _has_employee_intent(question.lower())
        emp_hits = [p for p, _ in results if p.get("doc_type") == "employee"]
        if wants_employees and emp_hits and len(emp_hits) * 2 >= len(results):
            prompt = self._employee_prompt(question, history, emp_hits)
            system = EMPLOYEE_SYSTEM
            max_toks = self.EMPLOYEE_MAX_TOKENS
            sources = []
        else:
            # Sarlavha aniq ma'lum (foydalanuvchi ro'yxatdan tanlagan yoki
            # turkumda bitta mahsulot qoldi) — bu ANIQ mahsulot javobi va
            # katalog kerak emas. Katalog ~2000 token joy egallab, javobning
            # o'zi uchun joy qoldirmasdi.
            prompt, sources = await self._assemble(
                question,
                history,
                results,
                include_catalog=not exact_title and not compare,
                compare=compare,
            )
            system = STRICT_RAG_SYSTEM
            max_toks = self.MAX_TOKENS
        # Tekshiruvchi javobni shu kontekstga solishtiradi (to'qilgan raqam)
        self._last_context = prompt
        # Bazadan bo'laklar topildi, lekin ular savolga umuman javob bermasa
        # (masalan bazada yo'q mahsulot) — model NEEDS_WEB deydi va javob
        # ruxsat etilgan saytlardan (turonbank.uz ham) olinadi.
        web_ok = system is STRICT_RAG_SYSTEM and _web_eligible(decision, question)
        if web_ok:
            system = system + RAG_WEB_ADDENDUM
        head: str | None = "" if web_ok else None
        needs_web = False
        src_dump = [{"title": s.title, "score": s.score} for s in sources]
        # Aralash alifboli so'zni tuzatish — concept yo'lidagi bilan bir xil
        # sabab: model bitta so'z ichida kirill va lotinni aralashtirib
        # yuboradi va promptdagi taqiq buni to'xtata olmaydi.
        # Ruscha javobda ikkalasi ham o'chiq (concept yo'lidagi izohga qara).
        tr = StreamingTransliterator() if want_cyrillic else None
        sf = StreamingScriptFixer() if lang == "uz" else None
        yield {"type": "status", "step": "write"}
        async for ev in self.ai_client.stream_generate(
            prompt,
            system_prompt=self._system(system, lang),
            temperature=self.TEMPERATURE,
            max_tokens=max_toks,
        ):
            # Javob boshini ushlab turamiz: NEEDS_WEB foydalanuvchiga chiqmasin
            if head is not None and ev.get("type") in ("delta", "done"):
                if ev.get("type") == "delta":
                    head += ev["text"]
                    if len(head.strip()) <= len(WEB_LOOKUP_TOKEN):
                        continue
                if _is_web_lookup(head):
                    needs_web = True
                    break
                if ev.get("type") == "delta":
                    ev = {**ev, "text": head}
                elif head:
                    yield {
                        "type": "delta",
                        "text": tr.feed(head) if tr is not None else sf.feed(head) if sf is not None else head,
                    }
                head = None
            if ev.get("type") == "delta":
                if tr is not None:
                    ev = {**ev, "text": tr.feed(ev["text"])}
                elif sf is not None:
                    ev = {**ev, "text": sf.feed(ev["text"])}
            if ev.get("type") == "done":
                if tr is not None:
                    rest = tr.flush()
                elif sf is not None:
                    rest = sf.flush()
                else:
                    rest = ""
                if rest:
                    yield {"type": "delta", "text": rest}
                ev["max_tokens"] = self.MAX_TOKENS
                ev["sources"] = src_dump
                ev["completion_tokens"] = (
                    int(ev.get("completion_tokens", 0)) + router_tokens
                )
            yield ev
        if needs_web:
            async for ev in self._web_stream(
                question, decision, lang, want_cyrillic, router_tokens
            ):
                yield ev
            if self.last_outcome != "web":
                self.last_outcome = "no_info"
                yield {"type": "delta", "text": _localize(NO_INFO_REPLY, lang)}
                yield {
                    "type": "done",
                    "completion_tokens": router_tokens,
                    "finish_reason": "stop",
                    "max_tokens": self.MAX_TOKENS,
                    "sources": [],
                }

    async def execute(
        self, question: str, history: list[ChatTurn] | None = None
    ) -> AnswerResult:
        # Himoya — stream yo'li bilan bir xil (qara: _guard_input)
        self.last_outcome = "answered"
        self.last_flag = None
        self.last_tools = []
        question, history, blocked = _guard_input(question, history)
        if blocked:
            self.last_outcome = "blocked"
            return AnswerResult(
                answer=_localize(INJECTION_REPLY, detect_reply_lang(question, history)),
                sources=[],
                finish_reason="stop",
            )
        if has_profanity(question):
            self._flag("profanity")
            return AnswerResult(
                answer=_localize(PROFANITY_REPLY, detect_reply_lang(question, history)),
                sources=[],
                finish_reason="stop",
            )
        # Javob tili — stream yo'li bilan bir xil (o'zbek lotin/kirill, rus)
        lang = detect_reply_lang(question, history)
        # Ruscha savolga ruscha hujjatlar (bo'lsa) — katalog va qidiruv shunga qaraydi
        self._kb_lang = "ru" if lang == "ru" else "uz"
        want_cyrillic = lang == "uz_cyrl"

        # Ichki barcha mantiq (xodim qidiruvi, turkum kalit so'zlari, embedding
        # qidiruvi, baza) LOTINCHA ishlaydi — o'zbekcha savolni shu yerdayoq
        # lotinga keltiramiz. Ruscha savol o'girilmaydi (stream yo'liga qara).
        if lang != "ru":
            question = to_latin(question)

        # Foydalanuvchi ro'yxatdan raqam bilan tanlagan bo'lsa ("53") — savolni
        # o'sha band nomiga almashtiramiz (qidiruv ham, prompt ham shuni ko'radi).
        # Bu MAHSULOT ro'yxatidan tanlov ekani ANIQ bo'lsa, xodim yo'nalishini
        # sinamaymiz ham (aks holda "Humo" kabi mahsulot nomi "Humoyun" degan
        # xodimga tasodifan mos kelib, noto'g'ri yo'nalardi).
        # Ro'yxatdan tanlov ('19') yoki aniqlashtiruvchi savolimizga javob
        # ('ha', 'meros omonati') — ikkalasi ham savolni MAHSULOT NOMIga
        # aylantiradi va routerni chetlab o'tadi.
        # "IP ni qanday qo'shsam bo'ladi" — stream yo'li bilan bir xil
        if _asks_contacts_howto(question):
            self.last_intent = Intent.ABOUT_BOT.value
            return AnswerResult(
                answer=_localize(CONTACTS_HOWTO_REPLY, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=0,
                max_tokens=self.MAX_TOKENS,
            )

        # Xodim ro'yxatidan davom savoli — stream yo'li bilan bir xil
        picked = await self._employee_followup(question, history)
        if picked:
            emp_text = _format_employee_answer(picked, question, self._emp_note)
            return AnswerResult(
                answer=_localize_employee(emp_text, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=0,
                max_tokens=self.MAX_TOKENS,
            )

        # Mijoz turi bo'yicha guruhlangan ro'yxatdan keyin "yuridik" deb
        # javob berildi — oldingi turkum savoli shu mijoz turi bilan qayta
        # so'raladi (ro'yxatdan tanlov emas, shuning uchun resolve qilinmaydi)
        follow = _audience_followup_question(question, history)
        question = follow or question
        resolved = None if follow else (
            _resolve_list_choice(question, history)
            or _resolve_clarification(question, history)
        )
        question = resolved or question

        # Xodimlar ma'lumotnomasi — stream yo'li bilan bir xil
        if not resolved:
            hits = await self._directory_hits(question)
            if hits:
                emp_text = _format_employee_answer(hits[:60], question)
                return AnswerResult(
                    answer=_localize_employee(emp_text, lang),
                    sources=[],
                    finish_reason="stop",
                    completion_tokens=0,
                    max_tokens=self.MAX_TOKENS,
                )

        # Savolni TUSHUNISH — stream yo'li bilan bir xil mantiq
        decision = None if resolved else await self.router.classify(question, history)
        router_tokens = decision.tokens if decision is not None else 0
        self.last_intent = decision.intent.value if decision is not None else None
        if decision is not None and decision.intent is Intent.HARMFUL:
            self._flag("harmful")
            return AnswerResult(
                answer=_localize(HARMFUL_REPLY, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        if decision is not None and decision.intent in (
            Intent.SMALLTALK,
            Intent.ABOUT_BOT,
        ):
            text = _bot_reply(decision, history, lang)
            return AnswerResult(
                answer=text,
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        # Xavfsizlik to'ri — stream yo'li bilan bir xil: savolda aniq xodim
        # belgisi bo'lsa, bazaga bormaydigan qisqa yo'llar ochilmaydi.
        skip_shortcuts = _has_employee_intent(question.lower())

        # Soha tashqarisidagi va BOSHQA BANK haqidagi savol — stream yo'li
        # bilan bir xil: tayyor matn, model chaqirilmaydi.
        if (
            decision is not None
            and not skip_shortcuts
            and decision.intent in (Intent.OTHER, Intent.OTHER_BANK)
        ):
            reply = (
                OTHER_BANK_REPLY
                if decision.intent is Intent.OTHER_BANK
                else OFF_TOPIC_REPLY
            )
            return AnswerResult(
                answer=_localize(reply, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        # Tool-calling — stream yo'li bilan bir xil (status hodisalari keraksiz)
        if self._agent_wanted(decision, False):
            async for item in self._run_agent(question, history, lang, want_cyrillic):
                if isinstance(item, AgentAnswer):
                    return AnswerResult(
                        answer=item.text,
                        sources=item.sources,
                        finish_reason=item.finish_reason,
                        completion_tokens=item.tokens + router_tokens,
                        max_tokens=self.MAX_TOKENS,
                    )

        # Qidiruvsiz javob beriladigan niyatlar: soha umumiy savoli (model
        # bilimidan) va suhbatning o'zi haqidagi savol (javob tarixda).
        # Stream yo'lidagi bilan bir xil: umumiy savol bo'lsa ham avval
        # katalog nomlari tekshiriladi (mobil aynan shu yo'ldan keladi).
        catalog_title: str | None = None
        if (
            decision is not None
            and not skip_shortcuts
            and decision.intent is Intent.CONCEPT
            and not _asks_about_organization(question)
        ):
            catalog_title, partial_titles = await self._catalog_title_match(question)
            if catalog_title is not None:
                logger.info(
                    "Umumiy savol bazadagi mahsulotga bog'landi: %r -> %r",
                    question,
                    catalog_title,
                )
            elif (
                1 <= len(partial_titles) <= _CLARIFY_MAX_OPTIONS
                and not _last_turn_was_clarify(history)
                and not _asks_general_meaning(question)
                and not set(partial_titles) & _declined_clarify_titles(history)
            ):
                logger.info(
                    "Aniqlashtirish so'raldi: %r -> %s", question, partial_titles
                )
                return AnswerResult(
                    answer=_clarify_reply(partial_titles, want_cyrillic),
                    sources=[],
                    finish_reason="stop",
                    completion_tokens=router_tokens,
                    max_tokens=self.MAX_TOKENS,
                )

        if (
            decision is not None
            and not skip_shortcuts
            and catalog_title is None
            and decision.intent in (Intent.CONCEPT, Intent.HISTORY, Intent.LANGUAGE)
        ):
            prompt, system, max_toks = self._no_search_call(
                decision.intent, question, history
            )
            web_ok = decision.intent is Intent.CONCEPT and _web_eligible(
                decision, question
            )
            if web_ok:
                system = system + CONCEPT_WEB_ADDENDUM
            gen = await self.ai_client.generate_text_with_usage(
                prompt,
                system_prompt=_with_lang(system, lang),
                temperature=self.TEMPERATURE,
                max_tokens=max_toks,
            )
            if web_ok and _is_web_lookup(gen.text):
                web = await self._web_answer(
                    question, decision, lang, want_cyrillic, router_tokens
                )
                if web is not None:
                    return web
                self.last_outcome = "no_info"
                return AnswerResult(
                    answer=_localize(NO_INFO_REPLY, lang),
                    sources=[],
                    finish_reason="stop",
                    completion_tokens=router_tokens,
                    max_tokens=self.MAX_TOKENS,
                )
            text = _clean_concept_answer(gen.text)
            # Tarjima — so'ralgan tilda qoladi (qara: oqimli yo'l)
            translating = (
                decision.intent is Intent.LANGUAGE
                and translation_target(question) is not None
            )
            if want_cyrillic and not translating:
                text = to_cyrillic(text)
            elif lang == "uz" and not translating:
                text = fix_mixed_script(text)
            return AnswerResult(
                answer=text,
                sources=[],
                finish_reason=gen.finish_reason,
                completion_tokens=gen.completion_tokens + router_tokens,
                max_tokens=gen.max_tokens,
            )

        # Valyuta kursi — faktlarni kod, javobni model yozadi (_rates_reply)
        if decision is not None and decision.intent is Intent.RATES:
            rates = await self._rates_reply(
                question, decision.search_query, history, lang
            )
            if rates:
                text, rate_tokens = rates
                if want_cyrillic:
                    text = _rates_to_cyrillic(text)
                elif lang == "uz":
                    text = fix_mixed_script(text)
                return AnswerResult(
                    answer=text,
                    sources=[SourceRef(title=RATES_TITLE, score=1.0)],
                    finish_reason="stop",
                    completion_tokens=router_tokens + rate_tokens,
                    max_tokens=self.MAX_TOKENS,
                )

        # Xodim (telefon/IP) savoli — alohida yo'l (mahsulot RAG'siz).
        #
        # MUHIM: router bu yerda QAROR QILMAYDI, faqat maslahat beradi. Ilgari
        # xodim qidiruvi "router EMPLOYEE desa" ochilardi va model ishonchsiz
        # ishlagani uchun butun ma'lumotnoma yopilib qolardi: yalang'och
        # familiya ("Xamdamboyev") yozilganda router "bu kontakt so'rovi emas"
        # deb, bazada BOR xodim "topilmadi" bo'lardi — bir xil savol goh
        # ishlab, goh ishlamasdi. Endi qidiruvni har doim kod bajaradi (u
        # deterministik), router esa faqat salomlashishni ajratadi.
        # Router yiqilganda ko'r-ko'rona ism taxmini yo'q — stream yo'li bilan
        # bir xil (qara: _blind_employee_guess).
        route = (
            None
            if resolved or _blind_employee_guess(decision, question)
            else await self._employee_answer(question, decision)
        )
        route = _drop_unwanted_employee_route(route, decision, question)
        if route is not None:
            kind, emps = route
            if kind in ("ask", "none", "no_ip"):
                # Stream yo'li bilan bir xil: model chaqirilmaydi (to'qib
                # chiqarishning oldini olish uchun), tayyor matn qaytadi.
                if kind != "ask":
                    self.last_outcome = "no_info"
                return AnswerResult(
                    answer=self._employee_canned(kind, question, lang),
                    sources=[],
                    finish_reason="stop",
                    completion_tokens=router_tokens,
                    max_tokens=self.MAX_TOKENS,
                )
            # Stream yo'li bilan bir xil: javobni kod tuzadi, model chaqirilmaydi.
            # Xodim javobi keshlanmaydi: intent "employee" CACHEABLE emas.
            # Router savolni "concept" degan bo'lsa ham kontakt keshga
            # tushib, keyin boshqa savolga ham shu javob qaytib qolardi.
            self.last_intent = Intent.EMPLOYEE.value
            emp_text = _format_employee_answer(emps, question, self._emp_note)
            emp_text = _localize_employee(emp_text, lang)
            return AnswerResult(
                answer=await self._checked_employee_text(
                    question, emp_text, history, lang
                ),
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        # Turkumning BARCHA mahsulotini so'ragan keng savol — LLM'ni chaqirmasdan,
        # katalogdan deterministik raqamlangan ro'yxat qaytaramiz (format har doim
        # bir xil bo'lsin: LLM'ga qoldirilsa ba'zan vergul bilan ham chiqib turardi).
        broad_reply, only_title = await self._broad_category_reply(
            question, want_cyrillic
        )
        # Turkum ichida bitta mahsulot aniqlandi — savolni uning to'liq nomiga
        # almashtiramiz (qidiruv ham, prompt ham shuni ko'radi).
        question = only_title or question
        if broad_reply is not None:
            return AnswerResult(
                answer=broad_reply,
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        # Harfsiz (ma'nosiz) so'rov — embedding qidiruviga bermaymiz, darrov
        # "ma'lumot yo'q" (uzoq LLM chaqiruvining oldini oladi).
        if _is_meaningless_query(question):
            return AnswerResult(
                answer=_localize(NO_INFO_REPLY, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        # Qidiruvda rasmiy sinonimlar bilan kengaytiramiz ("filial" -> "bank
        # xizmatlari markazi/ofisi"), promptdagi SAVOL esa asl holicha qoladi.
        # Savolni suhbat asosida MUSTAQIL savolga aylantiramiz — faqat qidiruv
        # uchun. Promptdagi SAVOL foydalanuvchi yozganidek qoladi.
        # Sarlavha aniq ma'lum (ro'yxatdan raqam tanlangan yoki turkum ichida
        # bitta mahsulot qoldi) — o'sha sarlavhaning bo'laklarini to'g'ridan-
        # to'g'ri olamiz, taxminiy qidiruv boshqa mahsulotni qaytarmasin.
        # VALYUTA KURSI — alohida yo'nalish. Kurs bazada QAT'IY bitta sarlavha
        # ostida turadi (RATES_TITLE, kunlik Celery vazifasi yozadi), shuning
        # uchun uni taxminiy embedding bilan qidirishning hojati yo'q. Ilgari
        # qidirilardi va "Valyuta kursi" savoliga kurs bo'laklari o'rniga
        # kanallar nomi yozilgan bo'lak tushib, javob "...shoxobchasida,
        # ilovada va bankomatda" + "ma'lumot topilmadi" bo'lib chiqardi.
        exact_title = resolved or only_title or catalog_title
        if not exact_title and decision is not None and decision.intent is Intent.RATES:
            exact_title = RATES_TITLE
        results: list[tuple[dict[str, Any], float]] = []
        lexical: list[tuple[dict[str, Any], float]] = []
        if exact_title:
            results = await self._results_by_title(exact_title)
        # Turkum ichida solishtirish — turkumdagi hamma mahsulot shartlari
        compare = False
        if not results and not exact_title:
            results = await self._comparison_results(question)
            compare = bool(results)
        if not results:
            # Router savolni allaqachon o'qib, tozalangan qidiruv so'rovini
            # bergan — o'shani ishlatamiz. Ilgari bu yerda YANA bitta LLM
            # chaqiruvi (_search_query) ketardi va aynan shu ishni qaytadan
            # qilardi: sekin (CPU) serverda har savol 3 ta chaqiruvga aylanib,
            # javob bir necha daqiqa kutdirardi. Router javob bermasa — eski
            # yo'l zaxira bo'lib qoladi.
            search_q = (
                decision.search_query
                if decision is not None and len(decision.search_query.strip()) >= 3
                else await self._search_query(question, history)
            )
            # Gibrid qidiruv va hujjat tilini tanlash — _search_chunks
            results, lexical = await self._search_chunks(question, search_q)

        # Mos kontekst yo'q (yoki eng yaqini ham juda uzoq) — LLM'ni chaqirmasdan
        # darrov "ma'lumotim yo'q" deb qaytaramiz. Bu bema'ni/aloqasiz savolga
        # modelning uzoq (bir necha daqiqa) "o'ylab" javob berishini oldini oladi.
        top_score = results[0][1] if results else 0.0
        # Ballar logda: chegarani (RAG_MIN_SCORE) taxmin bilan emas, real
        # raqamlarga qarab sozlash uchun.
        logger.info(
            "Qidiruv ballari: %s",
            " | ".join(
                f"{str(p.get('title', '?'))[:40]} {s:.3f}" for p, s in results[:3]
            )
            or "natija yo'q",
        )
        # Leksik moslik topilgan bo'lsa — cosine ball past bo'lsa ham javobni
        # kesmaymiz: bo'lak ichida savoldagi so'zlar aynan uchragan.
        if not results or (top_score < self.MIN_SCORE and not lexical):
            if _web_eligible(decision, question):
                web = await self._web_answer(
                    question, decision, lang, want_cyrillic, router_tokens
                )
                if web is not None:
                    return web
            self.last_outcome = "no_info"
            return AnswerResult(
                answer=_localize(NO_INFO_REPLY, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        # Xodim bo'laklari qaytgan bo'lsa — xodim prompti (stream tarafi bilan
        # bir xil mantiq): mahsulot formati/"Yana qaysi kredit" qo'shilmasin.
        emp_hits = [p for p, _ in results if p.get("doc_type") == "employee"]
        if emp_hits and len(emp_hits) * 2 >= len(results):
            prompt = self._employee_prompt(question, history, emp_hits)
            system = EMPLOYEE_SYSTEM
            max_toks = self.EMPLOYEE_MAX_TOKENS
            sources = []
        else:
            # Sarlavha aniq ma'lum (foydalanuvchi ro'yxatdan tanlagan yoki
            # turkumda bitta mahsulot qoldi) — bu ANIQ mahsulot javobi va
            # katalog kerak emas. Katalog ~2000 token joy egallab, javobning
            # o'zi uchun joy qoldirmasdi.
            prompt, sources = await self._assemble(
                question,
                history,
                results,
                include_catalog=not exact_title and not compare,
                compare=compare,
            )
            system = STRICT_RAG_SYSTEM
            max_toks = self.MAX_TOKENS
        web_ok = system is STRICT_RAG_SYSTEM and _web_eligible(decision, question)
        if web_ok:
            system = system + RAG_WEB_ADDENDUM

        gen = await self.ai_client.generate_text_with_usage(
            prompt,
            system_prompt=_with_lang(system, lang),
            temperature=self.TEMPERATURE,
            max_tokens=max_toks,
        )
        if web_ok and _is_web_lookup(gen.text):
            web = await self._web_answer(
                question, decision, lang, want_cyrillic, router_tokens
            )
            if web is not None:
                return web
            self.last_outcome = "no_info"
            return AnswerResult(
                answer=_localize(NO_INFO_REPLY, lang),
                sources=[],
                finish_reason="stop",
                completion_tokens=router_tokens,
                max_tokens=self.MAX_TOKENS,
            )

        answer = _dedupe_source_links(_strip_stray_followup(gen.text.strip()))
        if want_cyrillic:
            answer = _translit_preserving_titles(answer, [s.title for s in sources])
        elif lang == "uz":
            answer = fix_mixed_script(answer)
        return AnswerResult(
            answer=answer,
            sources=sources,
            finish_reason=gen.finish_reason,
            completion_tokens=gen.completion_tokens + router_tokens,
            max_tokens=gen.max_tokens,
        )
