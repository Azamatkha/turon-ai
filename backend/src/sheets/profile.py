"""Jadval ustunlarining turi va "Jami" qatorlari (Excel hisobot uchun).

Noto'g'ri yig'indi hisobotdagi eng xavfli xato: "Jami" qatori ma'lumot deb
olinsa, hamma son ikki barobar chiqadi; INN yoki kurs qo'shilsa — ma'nosiz.
Shuning uchun bu yerda hammasi KOD bilan hal qilinadi, modelga qoldirilmaydi.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
import re
from typing import Any, Literal

from src.core.utils.uzbek_script import from_new_alphabet, to_latin
from src.sheets.reader import Cell, Pct, RawTable, Row

# id — raqam ko'rinishidagi belgi (№, INN, hisob raqami): hech qachon hisoblanmaydi
Kind = Literal["number", "percent", "date", "month", "year", "text", "id", "empty"]

# Ustunning shuncha ulushi shu turda bo'lsa — ustun shu turda
_KIND_SHARE = 0.9
# "Jami" bilan solishtirishdagi yaxlitlash farqi
_SUM_TOLERANCE = 0.005


@dataclass(slots=True)
class Column:
    id: str
    name: str
    kind: Kind
    values: list[Any]
    additive: bool = False  # yig'indisi ma'noli (summa, soni)
    is_total: bool = False  # boshqa ustunlar yig'indisi ("Jami" ustuni)
    bad: int = 0  # turga mos kelmagan (o'qilmagan) kataklar
    # Foiz ustuni = surat / maxraj (masalan bajarilishi = fakt / reja): umumiy
    # qiymat foizlar o'rtachasi emas, yig'indilar nisbati bo'lishi kerak
    ratio: tuple[str, str] | None = None
    # Fayldagi asl nom, agar `name` tarjima qilingan bo'lsa (BNK_CODE -> Bank kodi)
    source: str = ""

    @property
    def raw(self) -> str:
        return self.source or self.name

    @property
    def key(self) -> str:
        """Nomni qoidalar bilan solishtirish uchun — doim fayldagi asl nom."""
        return name_key(self.raw)

    @property
    def unique(self) -> int:
        return len({v for v in self.values if v is not None})


@dataclass(slots=True)
class Table:
    sheet: str
    title: str
    columns: list[Column]
    n_rows: int
    totals: list[str] = field(default_factory=list)  # chiqarilgan jami qatorlar nomi
    sections: int = 0  # chiqarilgan bo'lim sarlavhalari
    # Fayldagi "Jami" bilan mos kelmagan ustunlar: (nom, fayldagi, hisoblangan)
    mismatches: list[tuple[str, float, float]] = field(default_factory=list)

    def column(self, cid: str) -> Column | None:
        return next((c for c in self.columns if c.id == cid), None)


# ---------------------------------------------------------------------------
# Qiymatlarni o'qish
# ---------------------------------------------------------------------------
_SCALE = {
    "ming": 1e3, "tis": 1e3, "mln": 1e6, "million": 1e6, "mlrd": 1e9, "milliard": 1e9,
    "trln": 1e12, "trillion": 1e12,
}
_CURRENCY = {"so'm", "som", "sum", "uzs", "usd", "eur", "rub", "$", "€", "₽", "ta", "dona", "sht"}
_NUM_RE = re.compile(
    r"(?P<open>\()?(?P<cur>[$€₽])?\s*(?P<sign>[-+−]?)\s*(?P<num>\d[\d ,.']*)(?P<rest>[^\d]*)"
)


def norm(text: str) -> str:
    """Solishtirish uchun: lotin, kichik harf, bitta apostrof."""
    text = to_latin(from_new_alphabet(text)).lower()
    return re.sub(r"[‘’ʻʼ`´]", "'", text).strip()


def name_key(name: str) -> str:
    """"BNK_CODE", "clientName" -> "bnk code", "client name": bazadan olingan
    fayllarda ustun nomlari shunday yoziladi va so'z chegarasi ko'rinmaydi."""
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])|_+", " ", name)
    return re.sub(r" +", " ", norm(spaced))


def _digits_to_float(raw: str, comma_decimal: bool | None) -> float | None:
    s = raw.strip().replace(" ", "").replace("'", "")
    s = s.rstrip(".,")
    if not s:
        return None
    commas, dots = s.count(","), s.count(".")
    if commas and dots:
        # Oxirgisi — o'nlik belgi
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        if s.count(dec) > 1:
            return None
        other = "." if dec == "," else ","
        s = s.replace(other, "").replace(dec, ".")
    elif commas or dots:
        sep = "," if commas else "."
        head, *groups = s.split(sep)
        if len(groups) > 1:
            if any(len(g) != 3 for g in groups):
                return None  # "12.05.2026" — son emas
            s = "".join([head, *groups])
        elif len(groups[0]) == 3 and head != "0" and len(head) <= 3 and not comma_decimal:
            s = head + groups[0]  # "1,234" — minglik ajratgich
        else:
            s = f"{head}.{groups[0]}"
    try:
        return float(s)
    except ValueError:
        return None


def parse_number(text: str, comma_decimal: bool | None = None) -> float | None:
    """"1 234,50 so'm", "12,5%", "(300)", "1,2 mln" -> son. Aks holda None."""
    m = _NUM_RE.fullmatch(text.strip())
    if not m:
        return None
    num = m["num"].strip()
    # Boshidagi nol ("00123") — kod, son emas
    if re.match(r"0\d", num):
        return None
    # Bo'sh joy faqat minglik ajratgich bo'la oladi ("1 234", "12 345 678,9")
    if " " in num and not re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d+)?", num):
        return None
    rest = norm(m["rest"])
    negative = m["sign"] in ("-", "−")
    if m["open"]:
        if not rest.endswith(")"):
            return None
        rest = rest[:-1].strip()
        negative = True
    elif ")" in rest:
        return None
    scale = 1.0
    if rest != "%":
        for w in rest.replace(".", " ").split():
            if w in _SCALE:
                scale *= _SCALE[w]
            elif w not in _CURRENCY:
                return None
    value = _digits_to_float(num, comma_decimal)
    if value is None:
        return None
    value *= scale
    return -value if negative else value


_MONTHS = [
    ("yanv", "yanvar", "january"), ("fevr", "fev", "february"), ("mart", "march"),
    ("apr", "aprel", "april"), ("may", "may"), ("iyun", "iyn", "june"),
    ("iyul", "iyl", "july"), ("avg", "avgust", "august"),
    ("sent", "sen", "september"), ("okt", "oct", "oktyabr"), ("noy", "nov", "noyabr"),
    ("dek", "dec", "dekabr"),
]
_MONTH_WORD_RE = re.compile(r"[a-z']+")


def _month_no(word: str) -> int | None:
    # "may" — qisqa: boshqa so'zlar ("maydon") oy deb olinmasin
    if word in {"may", "mart", "maya", "marta", "march"}:
        return 3 if word.startswith("mar") else 5
    for i, stems in enumerate(_MONTHS, 1):
        if i in (3, 5):
            continue
        if any(word == s or (len(s) >= 4 and word.startswith(s)) for s in stems):
            return i
    return None


def parse_month(text: str) -> tuple[int | None, int] | None:
    """"Yanvar 2026", "2026 yil yanvar", "январь" -> (yil | None, oy)."""
    words = _MONTH_WORD_RE.findall(norm(text).replace("'", ""))
    years = re.findall(r"\b(?:19|20)\d\d\b", text)
    digits = re.sub(r"\b(?:19|20)\d\d\b", "", text)
    if len(years) > 1 or re.search(r"\d", digits):
        return None
    months = [m for w in words if (m := _month_no(w))]
    extra = [w for w in words if not _month_no(w) and w not in {"yil", "yili", "god", "goda", "g", "oy", "oyi"}]
    if len(months) != 1 or extra:
        return None
    return (int(years[0]) if years else None), months[0]


def parse_date(v: Cell) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if not isinstance(v, str):
        return None
    s = v.strip().split(" ")[0].split("T")[0] if re.search(r"\d[ T]\d\d:", v) else v.strip()
    s = re.sub(r"\s*(?:y|yil|г|г\.)\.?$", "", s)
    for rx, order in (
        (r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", (0, 1, 2)),
        (r"(\d{1,2})[-./](\d{1,2})[-./](\d{4})", (2, 1, 0)),
    ):
        if m := re.fullmatch(rx, s):
            g = [int(x) for x in m.groups()]
            try:
                return date(g[order[0]], g[order[1]], g[order[2]])
            except ValueError:
                return None
    if m := re.fullmatch(r"(\d{1,2})[./](\d{4})", s):
        return date(int(m[2]), int(m[1]), 1) if 1 <= int(m[1]) <= 12 else None
    if (pm := parse_month(s)) and pm[0]:
        return date(pm[0], pm[1], 1)
    return None


# ---------------------------------------------------------------------------
# Ustun turi
# ---------------------------------------------------------------------------
_ID_NAME_RE = re.compile(
    r"№|\bno?\b|\bt\s*/?\s*r\b|\btr\b|\bp\s*/\s*p\b|\binn\b|\bstir\b|\bpinfl\b|\bpnfl\b|"
    r"\bjshshir\b|\bmfo\b|\bid\b|\bkod[ia]?\b|\btel(?:efon)?\b|\bpasport\b|\braqami?\b|"
    r"\bnomer\b|\bschet\b|\bx/r\b|\bh/r\b|"
    r"\bcodes?\b|\baccount\b|\bacc\b|\brn\b|\brow\b|\brownum\b|\bnum(?:ber)?\b|\bphone\b|\bpan\b|"
    r"\bpassport\b|\bbranch\b|\bfilial kodi\b|\bserial\b|\bsn\b|\bkey\b|\buid\b|\bguid\b|\bref\b"
)
# Kod, lekin toifa bo'la oladi (filial kodi bo'yicha sanash mumkin)
_CODE_NAME_RE = re.compile(r"\bcodes?\b|\bkod[ia]?\b|\bmfo\b|\bbranch\b")
_MAX_CODE_GROUPS = 40
# Summa yoki son ekani nomidan aniq — kod deb olinmaydi
_MEASURE_RE = re.compile(
    r"soni\b|summa|\bsum\b|\bamounts?\b|\bcount\b|\bqty\b|\bquantity\b|\bnumber of\b|\btotal\b|"
    r"\bbalance\b|\bsaldo\b|qoldi[gq]|ostat|qiymat|\bto'lov|\bplatej|\bkredit|\bcredit|\bomonat|"
    r"\bdeposit|\breja|\bplan|\bfakt|\bfact|\bdaromad|\bdoxod|\bxarajat|\brasxod|\bfoyda|\bpribil|"
    r"kolichestvo|\baylanma|\boborot|\bjami|\bitogo"
)
_RATE_NAME_RE = re.compile(r"%|\bfoizda\b|\bulushi?\b|\bstavka(?:si)?\b|\bprotsent\b|\bdolya\b|^foizi?$|\brate\b|\bpercent\b|\bpct\b")
# Son, lekin yig'indisi ma'nosiz
_NON_ADDITIVE_RE = re.compile(
    r"\bkursi?\b|\bnarxi?\b|\btsena\b|o'rtacha|\bsredn|\byoshi?\b|\bvozrast\b|\breyting|"
    r"koeffitsi|koeffits|\bball?i?\b|\bmuddati?\b|\bsrok\b|\bindeks|"
    r"\bprice\b|\bage\b|\bavg\b|\baverage\b|\bscore\b|\bterm\b|\bindex\b"
)
_YEAR_NAME_RE = re.compile(r"\byili?\b|\bgod\b|\byear\b")
_TOTAL_WORDS = {"jami", "itogo", "vsego", "total", "hammasi", "ji'mi"}


def _share(hits: int, total: int) -> bool:
    return total > 0 and hits / total >= _KIND_SHARE


def _comma_decimal(texts: list[str]) -> bool:
    """Ustunda "12,5" yoki "0,125" kabi qiymat bor — yagona ajratgich o'nlik
    belgi. Faqat "1,234" turidagilar bo'lsa — minglik."""
    for t in texts:
        if m := re.search(r"\d[.,](\d+)\D*$", t):
            if len(m[1]) != 3 and len(re.findall(r"[.,]", t)) == 1:
                return True
    return False


def _looks_like_id(values: list[Any]) -> bool:
    nums = [v for v in values if v is not None]
    if len(nums) < 5 or any(not float(v).is_integer() for v in nums):
        return False
    if len(set(nums)) != len(nums):
        return False
    lengths = {len(str(int(abs(v)))) for v in nums}
    # INN (9), JSHSHIR (14), hisob raqami (20): hammasi bir xil uzun va takrorsiz.
    # Pul summalari odatda nol bilan tugaydi yoki uzunligi har xil.
    return len(lengths) == 1 and lengths.pop() >= 9 and any(int(v) % 10 for v in nums)


def is_measure_name(key: str) -> bool:
    return bool(_MEASURE_RE.search(key))


def code_kind(values: list[Any]) -> Kind:
    """Kod ustuni: takrorlansa — toifa (sanash mumkin), aks holda identifikator."""
    filled = [v for v in values if v is not None]
    unique = len(set(filled))
    return "text" if 2 <= unique <= _MAX_CODE_GROUPS and unique * 2 <= len(filled) else "id"


def build_column(cid: str, name: str, cells: list[Cell]) -> Column:
    filled = [c for c in cells if c is not None]
    if not filled:
        return Column(cid, name, "empty", [None] * len(cells))
    n = len(filled)
    key = name_key(name)

    dates = [parse_date(c) for c in cells]
    if _share(sum(d is not None for d in dates), n):
        return Column(cid, name, "date", dates, bad=n - sum(d is not None for d in dates))

    months = [parse_month(c) if isinstance(c, str) else None for c in cells]
    if _share(sum(m is not None for m in months), n):
        vals = [m[1] if m else None for m in months]
        return Column(cid, name, "month", vals, bad=n - sum(v is not None for v in vals))

    texts = [c for c in filled if isinstance(c, str)]
    dec = _comma_decimal(texts)
    nums: list[float | None] = [
        float(c) if isinstance(c, int | float)
        else parse_number(c, dec) if isinstance(c, str)
        else None
        for c in cells
    ]
    ok = sum(v is not None for v in nums)
    if not _share(ok, n):
        return Column(cid, name, "text", [None if c is None else _text(c) for c in cells])

    bad = n - ok
    measure = is_measure_name(key)
    got = [v for v in nums if v is not None]
    as_text = [None if c is None else _text(c) for c in cells]
    if _ID_NAME_RE.search(key) and not measure:
        if _CODE_NAME_RE.search(key):
            return Column(cid, name, code_kind(as_text), as_text)
        return Column(cid, name, "id", as_text)
    # Hamma qatorda bir xil son (bank kodi, tartib belgisi) — yig'indisi ma'nosiz
    if n >= 3 and len(set(got)) == 1 and not measure:
        return Column(cid, name, "id", as_text)
    if (
        all(v.is_integer() and 1990 <= v <= 2100 for v in got)
        and (_YEAR_NAME_RE.search(key) or (n >= 3 and max(got) - min(got) <= 15))
        and not measure
    ):
        return Column(cid, name, "year", [None if v is None else int(v) for v in nums], bad=bad)
    # Tartib raqami: 1, 2, 3, ... n
    if cid == "c1" and n >= 3 and got == [float(i) for i in range(1, len(got) + 1)]:
        return Column(cid, name, "id", as_text)
    if _looks_like_id(nums):
        return Column(cid, name, "id", as_text)
    pct = sum(isinstance(c, Pct) or (isinstance(c, str) and c.rstrip().endswith("%")) for c in filled)
    if pct / n >= 0.5 or _RATE_NAME_RE.search(key):
        return Column(cid, name, "percent", nums, bad=bad)
    additive = not _NON_ADDITIVE_RE.search(key)
    return Column(cid, name, "number", nums, additive=additive, bad=bad)


def _text(c: Cell) -> str:
    if isinstance(c, datetime | date):
        return c.isoformat()[:10]
    if isinstance(c, float) and c.is_integer():
        c = int(c)
    return str(c)


# ---------------------------------------------------------------------------
# "Jami" qatorlari
# ---------------------------------------------------------------------------
def _row_label(row: Row) -> str:
    """Qator nomi — boshidagi birinchi matn (raqam emas)."""
    for v in row[:4]:
        if isinstance(v, str) and parse_number(v) is None:
            return v
    return ""


def _total_label(label: str) -> Literal["sure", "maybe", "no"]:
    words = re.findall(r"[a-z']+", norm(label))
    if not words or len(words) > 8:
        return "no"
    if all(w in _TOTAL_WORDS or w in {"umumiy", "summa", "summasi", "bo'yicha", "po", "bank"} for w in words):
        return "sure" if any(w in _TOTAL_WORDS for w in words) else "no"
    # "Toshkent filiali jami", "Filial bo'yicha jami"
    if words[-1] in _TOTAL_WORDS:
        return "sure"
    # "Jami kreditlar" — jami ham, oddiy ko'rsatkich ham bo'lishi mumkin:
    # sonlar bilan tekshiriladi
    return "maybe" if words[0] in _TOTAL_WORDS else "no"


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(abs(a), abs(b)) * _SUM_TOLERANCE + 1e-9


def _numbers(row: Row) -> dict[int, float]:
    out: dict[int, float] = {}
    for i, v in enumerate(row):
        if isinstance(v, Pct):
            continue
        if isinstance(v, int | float):
            out[i] = float(v)
        elif isinstance(v, str) and (x := parse_number(v)) is not None and not v.endswith("%"):
            out[i] = x
    return out


def _is_sum_of(row: Row, group: list[Row]) -> bool:
    """Qatordagi sonlarning yarmidan ko'pi ustidagi qatorlar yig'indisiga teng."""
    if len(group) < 2:
        return False
    own = _numbers(row)
    sums: dict[int, float] = {}
    for g in group:
        for i, v in _numbers(g).items():
            sums[i] = sums.get(i, 0.0) + v
    pairs = [(v, sums[i]) for i, v in own.items() if v and i in sums]
    return bool(pairs) and sum(_close(a, b) for a, b in pairs) * 2 > len(pairs)


def split_totals(rows: list[Row]) -> tuple[list[Row], list[tuple[str, Row]], int]:
    """(ma'lumot qatorlari, [(nom, jami qatori)], bo'lim sarlavhalari soni)."""
    data: list[Row] = []
    totals: list[tuple[str, Row]] = []
    sections = 0
    last_total = -1
    since = 0  # oxirgi oraliq jamidan keyingi ma'lumot boshlanishi
    width = len(rows[0]) if rows else 0
    for i, row in enumerate(rows):
        cells = [v for v in row if v is not None]
        if not cells:
            continue
        label = _row_label(row)
        verdict = _total_label(label)
        has_numbers = bool(_numbers(row))
        if verdict == "sure" and has_numbers:
            is_total = True
        elif verdict == "maybe" or (not label and i == len(rows) - 1):
            is_total = _is_sum_of(row, data[since:]) or _is_sum_of(row, data)
        else:
            is_total = False
        if is_total:
            totals.append((label or "Jami", row))
            last_total = i
            since = len(data)
            continue
        # Jamidan keyingi imzo qatori ("Rahbar  Karimov A.") — ma'lumot emas
        if i == last_total + 1 and totals and not any(_numbers(r) for r in rows[i:]):
            break
        # Jadval ichidagi bo'lim nomi ("Toshkent viloyati") — bitta matnli katak
        if width >= 3 and len(cells) == 1 and isinstance(cells[0], str):
            sections += 1
            continue
        data.append(row)
    return data, totals, sections


def _decimals(v: float) -> int:
    text = f"{v:.4f}".rstrip("0")
    return len(text) - text.index(".") - 1


def _check_totals(table: Table, totals: list[tuple[str, Row]], data: list[Row]) -> None:
    """Fayldagi umumiy "Jami" kod hisoblagan yig'indiga tengmi. Oraliq jamilar
    emas — faqat ustidagi HAMMA ma'lumotni qamragani (oxirgisi) tekshiriladi."""
    if not totals:
        return
    label, row = totals[-1]
    if len(totals) > 1 and not all(
        w in _TOTAL_WORDS | {"umumiy", "bank", "bo'yicha"} for w in re.findall(r"[a-z']+", norm(label))
    ):
        return
    own = _numbers(row)
    for i, col in enumerate(table.columns):
        if col.kind != "number" or not col.additive or i not in own:
            continue
        vals = [v for v in col.values if v is not None]
        total = sum(vals)
        # Yo'l qo'yiladigan farq — faqat qatorlar yaxlitlangani hisobiga: har
        # biri oxirgi xonaning yarmigacha. Foizli chegara katta jadvalda yuzlab
        # millionlik xatoni yashirardi.
        digits = max((_decimals(v) for v in vals), default=0)
        slack = min(len(vals) * 0.5 * 10**-digits, abs(total) * _SUM_TOLERANCE)
        if abs(total - own[i]) > slack + abs(total) * 1e-9 + 1e-9:
            table.mismatches.append((col.name, own[i], total))


def _mark_total_columns(table: Table) -> None:
    """"Jami" ustuni boshqa sonli ustunlar yig'indisi — ular bilan birga
    chizilmasligi kerak."""
    for col in table.columns:
        last = norm(col.name).split("—")[-1].strip()
        if col.kind != "number" or last.split(" ")[0] not in _TOTAL_WORDS:
            continue
        others = [c for c in table.columns if c is not col and c.kind == "number" and c.additive]
        if len(others) < 2:
            continue
        pairs = [
            (v, sum(x for c in others if (x := c.values[r]) is not None))
            for r, v in enumerate(col.values)
            if v is not None
        ]
        col.is_total = bool(pairs) and sum(_close(a, b) for a, b in pairs) >= len(pairs) * 0.8


def _mark_ratios(table: Table) -> None:
    nums = [c for c in table.columns if c.kind == "number" and c.additive]
    for col in table.columns:
        if col.kind != "percent":
            continue
        rows = [i for i, v in enumerate(col.values) if v is not None]
        if len(rows) < 3:
            continue
        for a in nums:
            for b in nums:
                if a is b:
                    continue
                ok = 0
                for i in rows:
                    x, y = a.values[i], b.values[i]
                    if x is None or not y:
                        continue
                    want = x / y * 100
                    got = col.values[i]
                    # Yaxlitlangan foizlar (75, 75.3) ham mos kelsin
                    ok += abs(got - want) <= max(0.51, abs(want) * 0.01)
                if ok >= max(3, len(rows) * _KIND_SHARE):
                    col.ratio = (a.id, b.id)
                    break
            if col.ratio:
                break


def build_table(raw: RawTable) -> Table | None:
    """Hisoblashga tayyor jadval. Ma'lumot qatori qolmasa — None."""
    data, totals, sections = split_totals(raw.rows)
    if not data:
        return None
    columns = [
        build_column(f"c{i + 1}", name, [r[i] for r in data]) for i, name in enumerate(raw.headers)
    ]
    table = Table(
        sheet=raw.sheet,
        title=raw.title,
        columns=columns,
        n_rows=len(data),
        totals=[label for label, _ in totals],
        sections=sections,
    )
    _check_totals(table, totals, data)
    table.columns = [c for c in columns if c.kind != "empty"]
    _mark_total_columns(table)
    _mark_ratios(table)
    return table
