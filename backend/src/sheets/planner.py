"""Excel hisobot: model jadvalni tushunadi va diagrammalarni TANLAYDI.

Modelga butun jadval emas, ustunlar profili va namuna qatorlar beriladi.
Javobi (reja) compute.py da tekshiriladi. Model yiqilsa yoki yaroqsiz reja
bersa — koddagi standart reja ishlaydi: sahifa baribir chiqadi.
"""

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any

from anyio import to_thread

from loggers import get_logger
from src.core.ai.interfaces import BaseAIClient
from src.core.utils.uzbek_script import to_cyrillic
from src.sheets.compute import (
    AGGS,
    CHART_TYPES,
    MIN_CHARTS,
    Chart,
    ChartSpec,
    Fact,
    Kpi,
    KpiSpec,
    build_charts,
    build_facts,
    build_kpis,
    default_kpis,
    default_specs,
    unit_of,
)
from src.sheets.profile import Column, Table, code_kind, is_measure_name, norm
from src.sheets.prompts import INSIGHT_SYSTEM, PLAN_SYSTEM, lang_rule

logger = get_logger(__name__)

# Modelga ko'rsatiladigan jadvallar (kattasidan boshlab)
MAX_TABLES = 3
SAMPLE_ROWS = 15
_CELL_CHARS = 40
_MIN_PROFILE_CHARS = 6_000
_MAX_PROFILE_CHARS = 24_000
_DEFAULT_CONTEXT = 32_768
_CHARS_PER_TOKEN = 2.5
_RESERVE_TOKENS = 4_000
PLAN_MAX_TOKENS = 4000
MAX_LABEL = 60
ROLES = ("amount", "count", "rate", "category", "date", "person", "code", "id", "other")
PLAN_TIMEOUT = 120.0
INSIGHT_MAX_TOKENS = 900
INSIGHT_TIMEOUT = 60.0
MAX_INSIGHTS = 5

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "table": {"type": "integer"},
        "title": {"type": "string"},
        "about": {"type": "string"},
        "columns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "role": {"type": "string", "enum": list(ROLES)},
                    "label": {"type": "string"},
                },
                "required": ["id", "role", "label"],
            },
        },
        "kpis": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "y": {"type": "string"},
                    "agg": {"type": "string", "enum": list(AGGS)},
                },
                "required": ["y", "agg"],
            },
        },
        "charts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": list(CHART_TYPES)},
                    "x": {"type": "string"},
                    "y": {"type": "array", "items": {"type": "string"}},
                    "agg": {"type": "string", "enum": list(AGGS)},
                    "top_n": {"type": "integer"},
                    "title": {"type": "string"},
                },
                "required": ["type", "x", "y", "agg", "title"],
            },
        },
    },
    "required": ["table", "title", "about", "columns", "kpis", "charts"],
}

INSIGHT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "insights": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"fact": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["fact", "text"],
            },
        }
    },
    "required": ["insights"],
}


@dataclass(slots=True)
class Plan:
    table: int = 0
    title: str = ""
    about: str = ""
    kpis: list[KpiSpec] = field(default_factory=list)
    charts: list[ChartSpec] = field(default_factory=list)
    roles: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Report:
    table: Table
    table_index: int
    title: str
    about: str
    kpis: list[Kpi]
    charts: list[Chart]
    facts: list[Fact]
    by_model: bool  # False — standart reja


# ---------------------------------------------------------------------------
# Profil (modelga beriladigan matn)
# ---------------------------------------------------------------------------
def rank_tables(tables: list[Table]) -> list[Table]:
    return sorted(tables, key=lambda tb: -(tb.n_rows * len(tb.columns)))[:MAX_TABLES]


def _short(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, date):
        return v.isoformat()[:10]
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"[|\n<>]", " ", str(v))[:_CELL_CHARS]


def _column_line(c: Column, table: Table) -> str:
    parts = [f"{c.id} | {_short(c.name)} | {c.kind}"]
    if c.kind == "number":
        parts.append("total of other columns" if c.is_total else "additive" if c.additive else "not additive")
    if unit := unit_of(c, table):
        parts.append(f"unit: {unit}")
    if c.unique == 1:
        parts.append("same value in every row")
    if c.kind != "id":
        vals = [v for v in c.values if v is not None]
        parts.append(f"unique: {c.unique}")
        if c.kind in {"number", "percent", "date", "month", "year"}:
            parts.append(f"min: {_short(min(vals))}, max: {_short(max(vals))}")
        else:
            parts.append("examples: " + "; ".join(_short(v) for v in list(dict.fromkeys(vals))[:6]))
    return " | ".join(parts)


def profile_text(tables: list[Table], filename: str, budget: int) -> str:
    out = [f"FILE: {_short(filename)}"]
    share = budget // max(len(tables), 1)
    for n, tb in enumerate(tables, 1):
        head = (
            f"\nTABLE {n}: sheet \"{_short(tb.sheet)}\", caption \"{tb.title[:200]}\", "
            f"{tb.n_rows} rows\nCOLUMNS:\n"
            + "\n".join(_column_line(c, tb) for c in tb.columns)
        )
        rows: list[str] = []
        left = share - len(head)
        for i in range(min(SAMPLE_ROWS, tb.n_rows)):
            line = " | ".join("***" if c.kind == "id" else _short(c.values[i]) for c in tb.columns)
            left -= len(line) + 1
            if left < 0:
                break
            rows.append(line)
        out.append(head[:share] + ("\nSAMPLE ROWS:\n" + "\n".join(rows) if rows else ""))
    return "\n".join(out)


async def _budget(ai: BaseAIClient) -> int:
    try:
        ctx = await ai.context_window()
    except Exception:  # noqa: BLE001 - oyna noma'lum bo'lsa, zaxira qiymat
        ctx = None
    chars = int(((ctx or _DEFAULT_CONTEXT) - _RESERVE_TOKENS) * _CHARS_PER_TOKEN)
    return min(max(chars, _MIN_PROFILE_CHARS), _MAX_PROFILE_CHARS)


# ---------------------------------------------------------------------------
# Model javobini o'qish
# ---------------------------------------------------------------------------
def _str(v: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def parse_plan(data: Any) -> Plan | None:
    if not isinstance(data, dict) or not isinstance(data.get("charts"), list):
        return None
    plan = Plan(title=_str(data.get("title"), 120), about=_str(data.get("about"), 500))
    if isinstance(data.get("table"), int):
        plan.table = data["table"] - 1
    for c in data["charts"][:10]:
        if not isinstance(c, dict):
            continue
        y = c.get("y")
        top = c.get("top_n")
        plan.charts.append(
            ChartSpec(
                type=str(c.get("type") or ""),
                x=str(c.get("x") or ""),
                y=[str(v) for v in y] if isinstance(y, list) else [str(y)] if y else [],
                agg=str(c.get("agg") or "sum"),
                top_n=top if isinstance(top, int) and top > 0 else 10,
                title=_str(c.get("title"), 90),
            )
        )
    cols = data.get("columns")
    for c in cols if isinstance(cols, list) else []:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            plan.roles[c["id"]] = str(c.get("role") or "")
            plan.labels[c["id"]] = _str(c.get("label"), MAX_LABEL)
    for k in data.get("kpis") or []:
        if isinstance(k, dict):
            plan.kpis.append(KpiSpec(str(k.get("y") or ""), str(k.get("agg") or "sum")))
    return plan


_NUM_TOKEN_RE = re.compile(r"\d+(?:[  ]\d{3})*(?:[.,]\d+)?")


def numbers_in(text: str) -> set[str]:
    return {re.sub(r"[  ]", "", m).replace(",", ".") for m in _NUM_TOKEN_RE.findall(text)}


def _clean_text(text: str, allowed: str) -> str:
    """Model matnidan fayl nomi/sarlavha/ustunlarda yo'q sonli gaplarni olib
    tashlaydi (sarlavha va tavsifda hisoblangan son bo'lishi mumkin emas)."""
    ok = numbers_in(allowed)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(s for s in sentences if numbers_in(s) <= ok)


def _allowed_text(table: Table, filename: str) -> str:
    parts = [filename, table.sheet, table.title, str(table.n_rows), *(c.raw for c in table.columns)]
    for c in table.columns:
        if c.kind == "year":
            parts += [str(v) for v in set(c.values) if v is not None]
        elif c.kind == "date":
            parts += [str(d.year) for d in {v for v in c.values if v}]
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Hisobot
# ---------------------------------------------------------------------------
async def _ask_plan(ai: BaseAIClient, tables: list[Table], filename: str, lang: str) -> Plan | None:
    profile = profile_text(tables, filename, await _budget(ai))
    try:
        res = await ai.generate_json(
            f"<data>\n{profile}\n</data>",
            schema=PLAN_SCHEMA,
            temperature=0.2,
            max_tokens=PLAN_MAX_TOKENS,
            system_prompt=PLAN_SYSTEM.replace("{lang_rule}", lang_rule(lang)),
            timeout=PLAN_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001 - model ishlamasa, standart reja
        logger.warning("[Sheets] reja olinmadi: %r", exc)
        return None
    return parse_plan(res.data)


async def make_report(
    ai: BaseAIClient,
    tables: list[Table],
    *,
    filename: str,
    lang: str,
    table_index: int | None = None,
) -> Report | None:
    """`tables` — rank_tables() tartibida. `table_index` — xodim o'zi tanlagan
    jadval. Diagramma chizib bo'lmaydigan fayl — None."""
    shown = [tables[table_index]] if table_index is not None else tables
    plan = await _ask_plan(ai, shown, filename, lang)
    idx = plan.table if plan is not None and 0 <= plan.table < len(shown) else 0
    order = [idx, *(i for i in range(len(shown)) if i != idx)]
    for n, i in enumerate(order):
        table = shown[i]
        use_plan = plan if n == 0 else None  # reja boshqa jadval ustunlariga tegishli
        # 50 ming qatorli jadval hisobi event loop'ni to'xtatib qo'ymasin
        report = await to_thread.run_sync(_assemble, table, use_plan, filename, lang)
        if report is not None:
            report.table_index = table_index if table_index is not None else i
            return report
    return None


def apply_meaning(table: Table, plan: Plan, lang: str) -> None:
    """Model aytgan ustun ma'nosi va tushunarli nomi.

    Ma'no faqat CHEKLAYDI: kod/identifikator hisobdan chiqadi, stavka
    qo'shilmaydi. Kod topgan cheklovni (INN, foiz) model bekor qila olmaydi."""
    for c in table.columns:
        role = plan.roles.get(c.id, "")
        # "CREDIT_AMOUNT" ni model adashib kod desa ham, summa hisobdan chiqmaydi
        if c.kind == "number" and role in {"code", "id", "person"} and is_measure_name(c.key):
            continue
        if c.kind in {"number", "percent", "year"} and role in {"code", "id", "person"}:
            c.values = [None if v is None else _short(v) for v in c.values]
            c.kind = code_kind(c.values) if role == "code" else "id"
            c.additive = False
            c.ratio = None
        elif c.kind == "text" and role == "id":
            c.kind = "id"
        elif c.kind == "number" and role == "rate":
            c.additive = False
    gone = {c.id for c in table.columns if c.kind not in {"number"}}
    for c in table.columns:
        if c.ratio and gone & set(c.ratio):
            c.ratio = None

    taken = {c.name.casefold() for c in table.columns}
    for c in table.columns:
        label = plan.labels.get(c.id, "")
        # Yangi son yoki takror nom — asl nomda qoladi
        if not label or numbers_in(label) != numbers_in(c.name):
            continue
        if lang == "uz_cyrl":
            label = to_cyrillic(label)
        if norm(label) == norm(c.name) or label.casefold() in taken:
            continue
        taken.add(label.casefold())
        c.source, c.name = c.name, label


def _assemble(table: Table, plan: Plan | None, filename: str, lang: str) -> Report | None:
    if plan is not None:
        apply_meaning(table, plan, lang)
    allowed = _allowed_text(table, filename)
    cyr = lang == "uz_cyrl"

    def finish(text: str) -> str:
        return to_cyrillic(text) if cyr else text

    charts: list[Chart] = []
    specs: list[ChartSpec] = []
    if plan is not None:
        for s in plan.charts:
            s.title = finish(_clean_text(s.title, allowed))
        specs = plan.charts
        charts = build_charts(table, specs, lang)
    by_model = bool(charts)
    # Model tanlagani yetarli: standart reja faqat hech narsa qolmasa yoki
    # taqqoslashga arziydigan summa bo'lsa qo'shiladi (aks holda sahifa
    # ma'nosiz diagrammalar bilan to'lardi)
    has_amounts = any(c.kind == "number" and c.additive for c in table.columns)
    if not charts or (len(charts) < MIN_CHARTS and has_amounts):
        charts = build_charts(table, [*specs, *default_specs(table)], lang)
    if not charts:
        return None
    kpis = build_kpis(table, plan.kpis, lang) if plan is not None else []
    if len(kpis) < 2:
        kpis = build_kpis(table, [*(plan.kpis if plan else []), *default_kpis(table)], lang)
    title = finish(_clean_text(plan.title, allowed)) if plan is not None else ""
    about = finish(_clean_text(plan.about, allowed)) if plan is not None else ""
    return Report(
        table=table,
        table_index=0,
        title=title or table.title[:120] or filename.rsplit(".", 1)[0],
        about=about,
        kpis=kpis,
        charts=charts,
        facts=build_facts(table, charts, lang),
        by_model=by_model,
    )


# ---------------------------------------------------------------------------
# Xulosalar
# ---------------------------------------------------------------------------
_OPPOSITE = {
    "up": re.compile(r"\bkamay|\bpasay|\btush(?:di|gan|ib)|\bsnizh|\bsnizil|\bupal|\bsokrat|\bumensh"),
    "down": re.compile(r"\bosh(?:di|gan|ib)|\bo's(?:di|gan|ib)|\bko'pay|\bko'taril|\bvoz?ros|\bviros|\brost\b|\buvelich|\bpovis"),
    "max": re.compile(r"\beng (?:kichik|past|kam|oz)\b|\bnaimen|\bminim|\bsam\w+ nizk"),
    "min": re.compile(r"\beng (?:katta|yuqori|ko'p|baland)\b|\bnaibol|\bmaksim|\bsam\w+ (?:visok|krupn|bolsh)"),
}


def insight_ok(text: str, fact: Fact) -> bool:
    """Model gapi faktga mosmi: sonlari AYNAN o'sha, nomlari joyida, yo'nalishi
    teskari emas. Son tushib qolgani — xato emas, yangi son — xato."""
    if not text or len(text) > 400 or not numbers_in(text) <= numbers_in(fact.text):
        return False
    low = norm(text)
    if any(norm(n) not in low for n in fact.names):
        return False
    return not (fact.direction and _OPPOSITE[fact.direction].search(low))


async def write_insights(ai: BaseAIClient, facts: list[Fact], lang: str) -> list[str]:
    """3-5 ta xulosa gapi. Yaroqsiz gap o'rniga kod yozgan gap qo'yiladi."""
    if not facts:
        return []
    fallback = [f.text for f in facts[:MAX_INSIGHTS]]
    # Kirillchada kod gaplari o'zi yetarli: model lotinda yozsa, fakt bilan
    # (kirill nomlar aralash) solishtirib bo'lmaydi
    if lang == "uz_cyrl":
        return fallback
    listing = "\n".join(f"{i}. {f.text}" for i, f in enumerate(facts, 1))
    try:
        res = await ai.generate_json(
            f"FACTS:\n{listing}",
            schema=INSIGHT_SCHEMA,
            temperature=0.2,
            max_tokens=INSIGHT_MAX_TOKENS,
            system_prompt=INSIGHT_SYSTEM.replace("{lang_rule}", lang_rule(lang)),
            timeout=INSIGHT_TIMEOUT,
        )
        items = res.data.get("insights") if isinstance(res.data, dict) else None
    except Exception as exc:  # noqa: BLE001 - xulosasiz qolmasin
        logger.warning("[Sheets] xulosa olinmadi: %r", exc)
        return fallback
    out: list[str] = []
    used: set[int] = set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not isinstance(it.get("fact"), int):
            continue
        i = it["fact"] - 1
        if not 0 <= i < len(facts) or i in used or len(out) >= MAX_INSIGHTS:
            continue
        used.add(i)
        text = _str(it.get("text"), 401)
        out.append(text if insight_ok(text, facts[i]) else facts[i].text)
    # Model kam tanlagan bo'lsa — eng muhimlari qo'shiladi
    for i, f in enumerate(facts):
        if len(out) >= min(3, len(facts)):
            break
        if i not in used:
            out.append(f.text)
    return out or fallback
