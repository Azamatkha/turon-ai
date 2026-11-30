"""Excel hisobot: diagramma rejasini tekshirish va HISOBLASH.

Reja (qaysi ustun, qanday diagramma) modeldan keladi va unga ishonilmaydi:
noma'lum ustun, INN yig'indisi, foizlar yig'indisi, 40 bo'lakli halqa bu yerda
tuzatiladi yoki rad etiladi. Barcha son — faqat shu modulda, butun jadval
bo'yicha hisoblanadi.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any, Literal

from src.sheets.profile import Column, Table, norm, parse_date, parse_month
from src.sheets.strings import fmt_number, month_name, t

ChartType = Literal["bar", "hbar", "line", "donut"]
Agg = Literal["sum", "avg", "count", "max", "min"]
CHART_TYPES: tuple[str, ...] = ("bar", "hbar", "line", "donut")
AGGS: tuple[str, ...] = ("sum", "avg", "count", "max", "min")
# x o'rnida ustunlar (oylar ustun bo'lib yozilgan keng jadval)
COLUMNS_X = "columns"

MAX_CHARTS = 5
MIN_CHARTS = 2
MAX_KPIS = 5
MAX_SERIES = 4
MAX_CATEGORIES = 15
DEFAULT_TOP = 10
MAX_POINTS = 60
MAX_SLICES = 6
MIN_TREND = 3
# Bitta diagrammadagi qatorlar kattaligi shundan ko'p farq qilsa — kichigi
# chiziqqa yopishib, ko'rinmaydi
_MAX_SCALE_RATIO = 50
_LONG_LABEL = 14
_TIME_KINDS = {"date", "month", "year"}


@dataclass(slots=True)
class ChartSpec:
    type: str
    x: str
    y: list[str]
    agg: str = "sum"
    top_n: int = DEFAULT_TOP
    title: str = ""


@dataclass(slots=True)
class KpiSpec:
    y: str  # bo'sh — qatorlar soni
    agg: str = "sum"


@dataclass(slots=True)
class Series:
    name: str
    values: list[float | None]


@dataclass(slots=True)
class Chart:
    type: str
    title: str
    subtitle: str  # kod yozadi: nima hisoblangani
    labels: list[str]
    series: list[Series]
    unit: str = ""
    compact: bool = True
    rest: bool = False  # halqaning oxirgi bo'lagi — "Boshqalar"
    # Faktlar uchun (javobga kirmaydi)
    x_kind: str = field(default="text", repr=False)
    agg: str = field(default="sum", repr=False)
    grand: float | None = field(default=None, repr=False)
    n_groups: int = field(default=0, repr=False)


@dataclass(slots=True)
class Kpi:
    label: str
    value: str
    note: str = ""


# ---------------------------------------------------------------------------
# O'lchov birligi
# ---------------------------------------------------------------------------
_UNIT_RE = re.compile(
    r"\b((?:ming|mln|mlrd|trln|tis|million|milliard)\.?\s*)?"
    r"(so'm|sum|som|uzs|usd|aqsh dollari|dollar|evro|eur|rub)\b"
    r"|\b(ming|mln|mlrd|trln|million|milliard)\b"
)
_COUNT_RE = re.compile(r"\bcount\b|\bqty\b|\bquantity\b|\bsoni\b|\bkolichestvo\b|\bkol-vo\b|\bdona\b|\bnafar\b|\bsht\b|\bxodim")
_SCALE_WORD_RE = re.compile(r"\b(?:ming|tis|mln|mlrd|trln|million|milliard)\b")


def unit_of(col: Column, table: Table) -> str:
    if col.kind == "percent":
        return "%"
    if col.kind != "number":
        return ""
    m = _UNIT_RE.search(col.key)
    if m:
        return m[0].strip()
    # Jadval ustidagi "mln so'm" faqat summalarga tegishli, soniga emas
    if col.additive and not _COUNT_RE.search(col.key):
        m = _UNIT_RE.search(norm(table.title))
        if m:
            return m[0].strip()
    return ""


def _compact(unit: str) -> bool:
    return unit != "%" and not _SCALE_WORD_RE.search(unit)


# ---------------------------------------------------------------------------
# Guruhlash
# ---------------------------------------------------------------------------
def _aggregate(values: list[float], agg: str) -> float | None:
    if agg == "count":
        return float(len(values))
    if not values:
        return None
    match agg:
        case "sum":
            out = sum(values)
        case "avg":
            out = sum(values) / len(values)
        case "max":
            out = max(values)
        case _:
            out = min(values)
    return round(out, 6)


def safe_agg(col: Column, agg: str) -> str:
    """Foiz, kurs va boshqalarning yig'indisi ma'nosiz — o'rtachasi olinadi."""
    if agg not in AGGS:
        agg = "sum"
    return "avg" if agg == "sum" and not col.additive else agg


def _agg_label(col: Column | None, agg: str) -> str:
    """Nima hisoblanganining kaliti. Vaznsiz foiz o'rtachasi — ochiq aytiladi."""
    if col is not None and col.kind == "percent" and agg == "avg":
        return "ratio" if col.ratio else "avg_simple"
    return agg


def _value(table: Table, col: Column, rows: list[int], agg: str) -> float | None:
    """Bir guruh qiymati. Nisbat ustuni (fakt/reja) — yig'indilar nisbati."""
    agg = safe_agg(col, agg)
    if agg == "avg" and col.ratio:
        num, den = table.column(col.ratio[0]), table.column(col.ratio[1])
        if num is not None and den is not None:
            pairs = [
                (a, b) for i in rows
                if (a := num.values[i]) is not None and (b := den.values[i])
            ]
            total = sum(b for _, b in pairs)
            return round(sum(a for a, _ in pairs) / total * 100, 6) if total else None
    return _aggregate([v for i in rows if (v := col.values[i]) is not None], agg)


def _time_keys(col: Column) -> tuple[list[Any], Callable[[Any, str], str]]:
    """Vaqt kaliti va yorlig'i. Kunlar ko'p bo'lsa — oy, oylar ko'p bo'lsa — yil."""
    if col.kind == "month":
        return col.values, lambda k, lang: month_name(lang, k)
    if col.kind == "year":
        return col.values, lambda k, lang: str(k)
    days: list[date | None] = col.values
    uniq = {d for d in days if d}
    months = {(d.year, d.month) for d in uniq}
    if len(months) > 36:
        return [d.year if d else None for d in days], lambda k, lang: str(k)
    if len(uniq) > 31 or all(d.day == 1 for d in uniq):
        return (
            [(d.year, d.month) if d else None for d in days],
            lambda k, lang: f"{k[1]:02d}.{k[0]}",
        )
    return days, lambda k, lang: k.strftime("%d.%m.%Y")


def _group(
    table: Table, keys: list[Any], cols: list[Column], agg: str
) -> dict[Any, list[float | None]]:
    rows: dict[Any, list[int]] = {}
    for i, k in enumerate(keys):
        rows.setdefault(k, []).append(i)
    out: dict[Any, list[float | None]] = {}
    for k, idx in rows.items():
        if not cols:  # faqat qatorlar soni
            out[k] = [float(len(idx))]
            continue
        out[k] = [_value(table, c, idx, agg) for c in cols]
    return out


def _pick_series(table: Table, ids: list[str]) -> list[Column]:
    """Bitta diagrammaga sig'adigan ustunlar: bir xil birlik va o'xshash kattalik."""
    cols: list[Column] = []
    for cid in dict.fromkeys(ids):
        c = table.column(cid)
        if c is not None and c.kind in {"number", "percent"}:
            cols.append(c)
    # Jadvaldagi tartibda: "Reja" hamma diagrammada bir xil rangda bo'lsin
    position = {c.id: i for i, c in enumerate(table.columns)}
    cols.sort(key=lambda c: position[c.id])
    if len(cols) > 1:
        cols = [c for c in cols if not c.is_total] or cols[:1]
    if not cols:
        return []
    first = cols[0]

    def size(c: Column) -> float:
        return max((abs(v) for v in c.values if v is not None), default=0.0)

    base = size(first)
    out = [first]
    for c in cols[1:]:
        same = c.kind == first.kind and c.additive == first.additive
        same = same and unit_of(c, table) == unit_of(first, table)
        s = size(c)
        if same and s and base and max(s, base) / min(s, base) <= _MAX_SCALE_RATIO:
            out.append(c)
    return out[:MAX_SERIES]


# ---------------------------------------------------------------------------
# Diagramma
# ---------------------------------------------------------------------------
def _period_key(name: str) -> tuple[int, int] | None:
    """Ustun nomi davrmi: "Yanvar", "2025", "2026-01"."""
    last = name.split("—")[-1].strip()
    if d := parse_date(last):
        return d.year, d.month
    if m := re.fullmatch(r"(20\d\d)(?:-(\d\d))?(?:[\s-]*(?:yil|год|y|г)\.?)?", last):
        return int(m[1]), int(m[2] or 0)
    if pm := parse_month(last):
        return pm[0] or 0, pm[1]
    return None


def period_columns(table: Table) -> list[Column]:
    """Davr ustunlari (oylar/yillar ustun bo'lib yozilgan jadval)."""
    cols = [
        c for c in table.columns
        if c.kind in {"number", "percent"} and not c.is_total and _period_key(c.raw)
    ]
    return cols if len(cols) >= 3 else []


def _columns_chart(table: Table, spec: ChartSpec, lang: str) -> Chart | None:
    cols = [c for cid in dict.fromkeys(spec.y) if (c := table.column(cid)) is not None]
    cols = [c for c in cols if c.kind in {"number", "percent"} and not c.is_total][:MAX_POINTS]
    if len(cols) < 2 or len({(c.kind, unit_of(c, table)) for c in cols}) != 1:
        return None
    # Bir davr ikki marta kelsa ("2025 — Kredit", "2025 — Omonat") — bitta
    # chiziqqa qo'yib bo'lmaydi
    names = [c.name for c in cols]
    period = all(_period_key(c.raw) for c in cols)
    short = [n.split("—")[-1].strip() for n in names]
    if period and len(set(short)) < len(short):
        return None
    if not period and spec.type in {"line", "donut"}:
        return None
    agg = safe_agg(cols[0], spec.agg if spec.agg != "count" else "sum")
    everything = list(range(table.n_rows))
    values = [_value(table, c, everything, agg) for c in cols]
    agg_text = t(lang, _agg_label(cols[0], agg))
    unit = unit_of(cols[0], table)
    kind = "columns" if period else "text"
    chart_type = spec.type if spec.type != "donut" else "bar"
    if not period:
        chart_type = _bar_type(names)
    chart = Chart(
        type=chart_type,
        title=spec.title,
        subtitle=agg_text,
        labels=short if period else names,
        series=[Series(agg_text, values)],
        unit=unit,
        compact=_compact(unit),
        x_kind=kind,
        agg=agg,
        n_groups=len(cols),
    )
    if not chart.title:
        chart.title = table.title[:80] or t(lang, "periods" if period else "groups")
    return chart if _drawable(chart) else None


def _bar_type(labels: list[str]) -> str:
    return "hbar" if len(labels) > 6 or max(map(len, labels), default=0) > _LONG_LABEL else "bar"


def _drawable(chart: Chart) -> bool:
    values = [v for s in chart.series for v in s.values if v is not None]
    if len(chart.labels) < 2 or len(values) < 2 or not any(values):
        return False
    # Hamma ustun bir xil (har mijozda 1 ta) — diagramma hech narsa aytmaydi
    flat = len(chart.labels) >= 3 and len({round(v, 6) for v in values}) == 1
    return not flat or chart.x_kind != "text"


def build_chart(table: Table, spec: ChartSpec, lang: str) -> Chart | None:
    """Reja yaroqsiz bo'lsa — None (chaqiruvchi boshqasini oladi)."""
    if spec.type not in CHART_TYPES:
        return None
    if spec.x == COLUMNS_X:
        return _columns_chart(table, spec, lang)
    x = table.column(spec.x)
    if x is None or x.kind not in {"text", *_TIME_KINDS}:
        return None
    agg = spec.agg if spec.agg in AGGS else "sum"
    if agg == "count":
        cols: list[Column] = []
    else:
        cols = _pick_series(table, spec.y)
        if not cols:
            return None
        agg = safe_agg(cols[0], agg)

    is_time = x.kind in _TIME_KINDS
    if is_time:
        keys, label = _time_keys(x)
        groups = _group(table, keys, cols, agg)
        groups.pop(None, None)  # sanasiz qator vaqt o'qida turolmaydi
        order = sorted(groups)
    else:
        keys = [v if v is not None else "" for v in x.values]

        def label(k: Any, lang_: str) -> str:
            return k or t(lang_, "empty")

        groups = _group(table, keys, cols, agg)
        order = sorted(groups, key=lambda k: (groups[k][0] is None, -(groups[k][0] or 0.0)))
    total_groups = len(order)
    if total_groups < 2:
        return None
    # Har guruhda bitta qator — "o'rtacha/jami" degan gap ortiqcha
    single = total_groups == len(keys) and agg != "count"
    unit = unit_of(cols[0], table) if cols else ""
    additive = agg == "count" or (agg == "sum" and cols[0].additive)
    firsts = [groups[k][0] for k in order]
    grand = sum(v for v in firsts if v is not None) if additive else None

    chart_type = spec.type
    # Ikki nuqtadan chiziq "tendensiya" bo'lib ko'rinadi — bu hali tendensiya emas
    if chart_type == "line" and (not is_time or total_groups < MIN_TREND):
        chart_type = "bar"
    if chart_type == "donut" and (
        is_time or not additive or len(cols) > 1 or any((v or 0) < 0 for v in firsts) or not grand
    ):
        chart_type = "bar"

    note = ""
    others: float | None = None
    if chart_type == "donut":
        if total_groups > MAX_SLICES:
            others = sum(v for v in firsts[MAX_SLICES - 1:] if v is not None)
            order = order[: MAX_SLICES - 1]
    elif is_time:
        if total_groups > MAX_POINTS:
            order = order[-MAX_POINTS:]
            note = t(lang, "last", n=MAX_POINTS, total=total_groups)
    else:
        top = min(max(int(spec.top_n or DEFAULT_TOP), 3), MAX_CATEGORIES)
        if total_groups > top:
            order = order[:top]
            note = t(lang, "top", n=top, total=total_groups)

    labels = [label(k, lang) for k in order]
    n_series = max(len(cols), 1)
    series = [
        Series(cols[j].name if cols else t(lang, "count").capitalize(), [groups[k][j] for k in order])
        for j in range(n_series)
    ]
    if others is not None:
        labels.append(t(lang, "others"))
        series[0].values.append(round(others, 6))
    if chart_type in {"bar", "hbar"} and not is_time:
        chart_type = _bar_type(labels)
    elif chart_type == "hbar":
        chart_type = "bar"

    agg_text = t(lang, _agg_label(cols[0] if cols else None, agg))
    parts = ["" if single else agg_text, t(lang, "by", x=x.name), note]
    names = ", ".join(c.name for c in cols) or t(lang, "count").capitalize()
    chart = Chart(
        type=chart_type,
        title=spec.title or names,
        subtitle=" · ".join(p for p in parts if p),
        labels=labels,
        series=series,
        unit=unit,
        compact=_compact(unit),
        rest=others is not None,
        x_kind=x.kind,
        agg=agg,
        grand=grand,
        n_groups=total_groups,
    )
    return chart if _drawable(chart) else None


def _signature(spec: ChartSpec) -> tuple[Any, ...]:
    return spec.x, () if spec.agg == "count" else tuple(sorted(spec.y)), spec.agg


def build_charts(table: Table, specs: list[ChartSpec], lang: str) -> list[Chart]:
    seen: set[tuple[Any, ...]] = set()
    out: list[Chart] = []
    for spec in specs:
        sig = _signature(spec)
        if sig in seen or len(out) >= MAX_CHARTS:
            continue
        chart = build_chart(table, spec, lang)
        if chart is None:
            continue
        seen.add(sig)
        # Turli reja tuzatilgach bir xil bo'lib qolishi mumkin
        data = [(s.name, s.values) for s in chart.series]
        if any(c.labels == chart.labels and [(s.name, s.values) for s in c.series] == data for c in out):
            continue
        out.append(chart)
    return out


# ---------------------------------------------------------------------------
# Standart reja (model ishlamasa yoki yaroqsiz reja bersa)
# ---------------------------------------------------------------------------
def default_specs(table: Table) -> list[ChartSpec]:
    nums = [c for c in table.columns if c.kind == "number" and c.additive and not c.is_total]
    nums += [c for c in table.columns if c.kind == "number" and c.is_total]
    rates = [c for c in table.columns if c.kind == "percent" or (c.kind == "number" and not c.additive)]
    time = next((c for c in table.columns if c.kind in _TIME_KINDS and c.unique >= 2), None)
    cats = sorted(
        (c for c in table.columns if c.kind == "text" and c.unique >= 2),
        # Ikki qiymatli (bor/yo'q) toifadan diagramma kambag'al chiqadi
        key=lambda c: (c.unique > 60, c.unique < 3),
    )
    periods = period_columns(table)
    specs: list[ChartSpec] = []
    if periods:
        specs.append(ChartSpec("line", COLUMNS_X, [c.id for c in periods], "sum"))
    if time and nums:
        specs.append(ChartSpec("line", time.id, [c.id for c in nums[:3]]))
    # Reja va fakt bitta diagrammada yonma-yon
    pair = _plan_fact_columns(table)
    if pair and cats:
        specs.append(ChartSpec("bar", cats[0].id, [c.id for c in pair]))
    for i, cat in enumerate(cats[:2]):
        for num in nums[:2]:
            if pair and i == 0 and num in pair:
                continue
            kind = "donut" if cat.unique <= MAX_SLICES and i == 0 and num is nums[0] else "bar"
            specs.append(ChartSpec(kind, cat.id, [num.id]))
        if rates:
            specs.append(ChartSpec("bar", cat.id, [rates[0].id], "avg"))
        if cat.unique < table.n_rows:
            specs.append(ChartSpec("bar", cat.id, [], "count"))
    if time:
        specs.append(ChartSpec("bar", time.id, [], "count"))
    if not specs and len(nums) >= 2:
        specs.append(ChartSpec("bar", COLUMNS_X, [c.id for c in nums]))
    return specs


def default_kpis(table: Table) -> list[KpiSpec]:
    nums = [c for c in table.columns if c.kind == "number" and c.additive]
    rates = [c for c in table.columns if c.kind == "percent"]
    out = [KpiSpec(c.id, "sum") for c in nums[:3]]
    out += [KpiSpec(c.id, "avg") for c in rates[:1]]
    out.append(KpiSpec("", "count"))
    return out


# ---------------------------------------------------------------------------
# Ko'rsatkich kartalari
# ---------------------------------------------------------------------------
def _row_name(table: Table, row: int) -> str:
    for c in table.columns:
        if c.kind == "text" and c.values[row] is not None:
            return str(c.values[row])
    return ""


def _period_kpi(table: Table, lang: str) -> Kpi | None:
    """Ro'yxat qaysi kunlarni qamragani — birinchi sana ustuni bo'yicha."""
    col = next((c for c in table.columns if c.kind == "date"), None)
    days = sorted({d for d in col.values if d}) if col else []
    if col is None or len(days) < 2:
        return None
    return Kpi(t(lang, "period"), f"{days[0]:%d.%m.%Y} – {days[-1]:%d.%m.%Y}", col.name)


def build_kpis(table: Table, specs: list[KpiSpec], lang: str) -> list[Kpi]:
    out: list[Kpi] = []
    seen: set[tuple[str, str]] = set()
    for spec in specs:
        if len(out) >= MAX_KPIS:
            break
        if not spec.y or spec.agg == "count":
            key = ("", "count")
            if key not in seen:
                seen.add(key)
                out.append(Kpi(t(lang, "rows"), fmt_number(table.n_rows, lang, compact=False)))
            continue
        col = table.column(spec.y)
        if col is None or col.kind not in {"number", "percent"}:
            continue
        agg = safe_agg(col, spec.agg)
        if (col.id, agg) in seen:
            continue
        seen.add((col.id, agg))
        pairs = [(v, i) for i, v in enumerate(col.values) if v is not None]
        value = _value(table, col, list(range(table.n_rows)), agg)
        if value is None:
            continue
        note = ""
        if agg in {"max", "min"}:
            note = _row_name(table, next(i for v, i in pairs if round(v, 6) == value))
        unit = unit_of(col, table)
        out.append(
            Kpi(
                f"{col.name} — {t(lang, _agg_label(col, agg))}",
                fmt_number(value, lang, unit=unit, compact=_compact(unit)),
                note,
            )
        )
    # Summasi yo'q ro'yxat: faqat "Qatorlar soni" qolib ketmasin
    if out and len(out) < 3 and (period := _period_kpi(table, lang)):
        out.append(period)
    return out


# ---------------------------------------------------------------------------
# Faktlar (xulosalar uchun)
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class Fact:
    text: str  # kod yozgan to'g'ri gap — model gapi yaroqsiz bo'lsa, shu chiqadi
    names: list[str]  # gapda bo'lishi shart bo'lgan nomlar
    direction: Literal["up", "down", "max", "min", ""] = ""
    weight: float = 0.0


def _chart_facts(chart: Chart, lang: str) -> list[Fact]:
    def f(v: float) -> str:
        return fmt_number(v, lang, unit=chart.unit, compact=chart.compact)

    s = chart.series[0]
    name = s.name if chart.x_kind != "columns" else chart.title
    if chart.agg == "count":
        name = chart.title
    points = [(lb, v) for lb, v in zip(chart.labels, s.values) if v is not None]
    if chart.type == "donut" and chart.n_groups > MAX_SLICES:
        points = points[:-1]  # "Boshqalar" — toifa emas
    out: list[Fact] = []
    if len(points) < 2:
        return out
    if chart.x_kind in _TIME_KINDS or chart.x_kind == "columns":
        (l1, a), (l2, b) = points[0], points[-1]
        if len(points) >= MIN_TREND and a > 0 and b >= 0:
            if chart.unit == "%":
                diff, pct = b - a, fmt_number(abs(b - a), lang) + " p.p."
                if lang != "ru":
                    pct = fmt_number(abs(b - a), lang) + " f.b."
            else:
                diff = (b - a) / a * 100
                pct = fmt_number(abs(diff), lang, unit="%")
            kind = "fact_same" if abs(diff) < 1 else "fact_up" if diff > 0 else "fact_down"
            out.append(
                Fact(
                    t(lang, kind, y=name, first=l1, last=l2, pct=pct, a=f(a), b=f(b)),
                    [l1, l2],
                    "" if kind == "fact_same" else "up" if diff > 0 else "down",
                    3.0,
                )
            )
        if len(points) != MIN_TREND:
            lb, v = max(points, key=lambda p: p[1])
            if len(points) < MIN_TREND or lb not in (l1, l2):
                out.append(Fact(t(lang, "fact_peak", y=name, name=lb, value=f(v)), [lb], "max", 1.0))
        return out
    lb, v = max(points, key=lambda p: p[1])
    if chart.grand and all(x >= 0 for _, x in points):
        share = fmt_number(v / chart.grand * 100, lang, unit="%")
        text = t(lang, "fact_top_share", y=name, name=lb, value=f(v), share=share)
    else:
        text = t(lang, "fact_top", y=name, name=lb, value=f(v))
    out.append(Fact(text, [lb], "max", 2.5))
    if chart.grand and chart.n_groups >= 6 and len(points) >= 3 and all(x >= 0 for _, x in points):
        top3 = sorted(points, key=lambda p: -p[1])[:3]
        share = fmt_number(sum(x for _, x in top3) / chart.grand * 100, lang, unit="%")
        names = [n for n, _ in top3]
        out.append(Fact(t(lang, "fact_top3", y=name, names=", ".join(names), share=share), names, "", 2.0))
    # Eng kichigi — faqat hamma toifa ko'rsatilgan bo'lsa (aks holda u qolganlar ichida)
    if chart.n_groups == len(points) and len(points) >= 3:
        lb2, v2 = min(points, key=lambda p: p[1])
        if lb2 != lb:
            out.append(Fact(t(lang, "fact_bottom", y=name, name=lb2, value=f(v2)), [lb2], "min", 1.5))
    return out


_PLAN_RE = re.compile(r"\breja|\bplan|\bprognoz")
_FACT_RE = re.compile(r"\bfakt|\bamalda|\bbajarildi|\bhaqiqiy")


def _plan_fact_columns(table: Table) -> tuple[Column, Column] | None:
    nums = [c for c in table.columns if c.kind == "number" and c.additive and not c.is_total]
    plans = [c for c in nums if _PLAN_RE.search(c.key)]
    facts = [c for c in nums if _FACT_RE.search(c.key)]
    return (plans[0], facts[0]) if len(plans) == 1 and len(facts) == 1 else None


def _plan_fact(table: Table, lang: str) -> Fact | None:
    """Reja va fakt ustunlari — umumiy bajarilish foizi."""
    pair = _plan_fact_columns(table)
    if pair is None:
        return None
    p, d = pair
    plan = sum(v for v in p.values if v is not None)
    done = sum(v for v in d.values if v is not None)
    if plan <= 0:
        return None
    unit = unit_of(d, table)
    a, b = (fmt_number(v, lang, unit=unit, compact=_compact(unit)) for v in (done, plan))
    pct = fmt_number(done / plan * 100, lang, unit="%")
    return Fact(
        t(lang, "fact_plan", fact=d.name, plan=p.name, pct=pct, a=a, b=b),
        [pct], "", 4.0,
    )


def build_facts(table: Table, charts: list[Chart], lang: str, limit: int = 12) -> list[Fact]:
    facts: list[Fact] = []
    if (pf := _plan_fact(table, lang)) is not None:
        facts.append(pf)
    for c in charts:
        facts += _chart_facts(c, lang)
    uniq = {f.text: f for f in facts}
    return sorted(uniq.values(), key=lambda f: -f.weight)[:limit]
