"""Excel/CSV fayldan jadvallarni topish (Excel hisobot uchun).

Fayl izohsiz keladi: jadval qayerdan boshlanishi, sarlavha nechta qatorligi
noma'lum. Bu modul faqat CHEGARALARNI topadi (nom, sarlavha, qatorlar);
ustun turlari va "Jami" qatorlari — profile.py da.

Hech narsa saqlanmaydi: fayl faqat xotirada (xls/ods LibreOffice'ning
vaqtinchalik papkasida, darhol o'chiriladi).
"""

import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time
import io
import re
from typing import Any
import zipfile

from anyio import to_thread

from loggers import get_logger
from src.core.errors.exceptions import InstanceProcessingException

logger = get_logger(__name__)

SHEET_EXTS = {"xlsx", "xlsm", "csv", "xls", "ods"}

# Barcha varaqlardan jami shuncha qator o'qiladi
MAX_ROWS = 50_000
MAX_COLS = 60
# Bo'sh, lekin formatlangan qatorlar (Excel 1 048 576 gacha boradi)
_MAX_SCANNED_ROWS = 200_000
# Zip "bomba"dan himoya: ochilgan umumiy hajm
_MAX_UNZIPPED = 200 * 1024 * 1024
_MAX_HEADER_ROWS = 3

_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Katak: None | str | int | float | Pct | date | datetime
Cell = Any
Row = list[Cell]


class Pct(float):
    """Excel'da foiz formatidagi katak: 0.25 -> Pct(25.0)."""


@dataclass(slots=True)
class RawTable:
    sheet: str
    title: str  # jadval ustidagi yozuv ("2026 yil hisoboti, mln so'm")
    headers: list[str]
    rows: list[Row]


@dataclass(slots=True)
class Workbook:
    tables: list[RawTable] = field(default_factory=list)
    truncated: bool = False  # MAX_ROWS dan oshgani o'qilmadi
    # Formulalar hisoblanmagan (fayl dasturda yaratilib, Excel'da ochilmagan)
    uncomputed: bool = False


async def load_workbook_tables(data: bytes, ext: str, *, convert_timeout: int) -> Workbook:
    if not data:
        raise InstanceProcessingException("Fayl bo'sh")
    if ext not in SHEET_EXTS:
        raise InstanceProcessingException(
            "Bu fayl turi qo'llanmaydi. Excel (.xlsx, .xls), .ods yoki .csv yuboring."
        )
    if ext in {"xls", "ods"}:
        from src.tools.pdf_convert import sheet_to_xlsx

        data = await sheet_to_xlsx(data, ext, timeout=convert_timeout)
    parse = read_csv if ext == "csv" else read_xlsx
    book = await to_thread.run_sync(parse, data)
    if not book.tables:
        raise InstanceProcessingException(
            "Faylda formulalar bor, lekin qiymatlari saqlanmagan. Uni Excel'da ochib, "
            "saqlab, qayta yuboring."
            if book.uncomputed
            else "Faylda jadval topilmadi. Ustun nomlari va qatorlari bor jadval yuboring."
        )
    return book


# ---------------------------------------------------------------------------
# Fayl -> katakchalar to'ri
# ---------------------------------------------------------------------------
def _clean(value: object) -> Cell:
    if value is None or isinstance(value, bool):
        return None if value is None else ("Ha" if value else "Yo'q")
    if isinstance(value, datetime):
        return value.date() if value.time() == time(0, 0) else value
    if isinstance(value, date):
        return value
    if isinstance(value, int | float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    text = re.sub(r"[\s   ]+", " ", str(value)).strip()
    # Excel xatolari va "bo'sh" belgilari
    if not text or re.fullmatch(r"#(?:DIV/0!|N/A|REF!|VALUE!|NAME\?|NUM!|NULL!)|[-–—]+", text):
        return None
    return text


def _is_percent_format(fmt: object) -> bool:
    return isinstance(fmt, str) and "%" in re.sub(r'"[^"]*"', "", fmt)


_MERGE_RE = re.compile(rb'<(?:\w+:)?mergeCell\s+ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"')
_CHUNK = 1 << 20


def _vertical_merges(zf: zipfile.ZipFile, path: str) -> list[tuple[int, int, int]]:
    """Bitta ustun ichida vertikal birlashtirilgan kataklar: (ustun, 1-qator,
    oxirgi qator), noldan. openpyxl read_only rejimida ularni bermaydi."""
    from openpyxl.utils import column_index_from_string

    out: list[tuple[int, int, int]] = []
    try:
        with zf.open(path.lstrip("/")) as fh:
            tail = b""
            while chunk := fh.read(_CHUNK):
                buf = tail + chunk
                end = 0
                for m in _MERGE_RE.finditer(buf):
                    end = m.end()
                    if m[1] == m[3]:
                        col = column_index_from_string(m[1].decode()) - 1
                        out.append((col, int(m[2]) - 1, int(m[4]) - 1))
                tail = buf[max(end, len(buf) - 80):]
    except (KeyError, OSError, zipfile.BadZipFile):
        return []
    return out


def _fill_merges(grid: list[Row], merges: list[tuple[int, int, int]]) -> None:
    """Birlashtirilgan filial nomi har qatoriga yoziladi. Son TAKRORLANMAYDI —
    aks holda yig'indida bir necha marta hisoblanadi."""
    for col, first, last in merges:
        if first >= len(grid) or col >= MAX_COLS or last - first > MAX_ROWS:
            continue
        value = grid[first][col] if col < len(grid[first]) else None
        if not isinstance(value, str):
            continue
        for r in range(first + 1, min(last + 1, len(grid))):
            row = grid[r]
            if not any(c is not None for c in row):
                continue
            row.extend([None] * (col + 1 - len(row)))
            if row[col] is None:
                row[col] = value


def read_xlsx(data: bytes) -> Workbook:
    if data.startswith(_OLE_MAGIC):
        raise InstanceProcessingException(
            "Fayl parol bilan himoyalangan yoki eski formatda (.xls). Parolsiz .xlsx qilib saqlang."
        )
    if not data.startswith(_ZIP_MAGIC):
        raise InstanceProcessingException("Fayl .xlsx formatiga mos emas yoki buzilgan")
    from openpyxl import load_workbook

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        if sum(i.file_size for i in zf.infolist()) > _MAX_UNZIPPED:
            raise InstanceProcessingException("Excel fayli juda katta")
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except InstanceProcessingException:
        raise
    except Exception as exc:
        raise InstanceProcessingException("Excel faylini o'qib bo'lmadi — fayl buzilgan") from exc

    book = Workbook()
    left = MAX_ROWS
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            ws.reset_dimensions()  # ba'zi dasturlar o'lchamni noto'g'ri yozadi
            grid: list[Row] = []
            for i, cells in enumerate(ws.iter_rows(max_col=MAX_COLS)):
                if left <= 0 or i >= _MAX_SCANNED_ROWS:
                    book.truncated = True
                    break
                row: Row = []
                for c in cells:
                    v = _clean(c.value)
                    if isinstance(v, int | float) and _is_percent_format(c.number_format):
                        v = Pct(round(v * 100, 8))
                    row.append(v)
                grid.append(row)
                if any(v is not None for v in row):
                    left -= 1
            path = getattr(ws, "_worksheet_path", "")
            if path:
                _fill_merges(grid, _vertical_merges(zf, path))
            book.tables += find_tables(grid, str(ws.title))
    except InstanceProcessingException:
        raise
    except Exception as exc:
        logger.warning("[Sheets] xlsx o'qishda xato: %r", exc)
        raise InstanceProcessingException("Excel faylini o'qib bo'lmadi — fayl buzilgan") from exc
    finally:
        wb.close()
    # Nomi bor, qiymati yo'q ustun (yoki umuman jadval yo'q) — balki formula
    if not book.tables or any(_has_empty_column(t) for t in book.tables):
        book.uncomputed = _has_formulas(data)
    return book


def _has_empty_column(t: RawTable) -> bool:
    return any(all(r[i] is None for r in t.rows) for i in range(len(t.headers)))


def _has_formulas(data: bytes) -> bool:
    """Qiymati saqlanmagan formula bormi (kesh bo'sh, formula bor)."""
    from openpyxl import load_workbook

    values = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    formulas = load_workbook(io.BytesIO(data), read_only=True)
    try:
        for vs, fs in zip(values.worksheets, formulas.worksheets):
            vs.reset_dimensions()
            fs.reset_dimensions()
            rows = zip(
                vs.iter_rows(max_col=MAX_COLS, max_row=2000),
                fs.iter_rows(max_col=MAX_COLS, max_row=2000),
            )
            for vr, fr in rows:
                for v, f in zip(vr, fr):
                    if v.value is None and isinstance(f.value, str) and f.value.startswith("="):
                        return True
    except Exception:  # noqa: BLE001 - faqat qo'shimcha xabar uchun
        return False
    finally:
        values.close()
        formulas.close()
    return False


def read_csv(data: bytes) -> Workbook:
    text = ""
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text or "\x00" in text:
        raise InstanceProcessingException("CSV faylini o'qib bo'lmadi")
    # Ajratuvchi: qatorlarda bir xil sonda uchraydigani. O'nlik vergul ("1,5")
    # bor fayllarda ";" ustun bo'lishi uchun tartib shunday.
    sample = [ln for ln in text.splitlines() if ln.strip()][:50]

    def score(d: str) -> int:
        counts = [ln.count(d) for ln in sample]
        common = max(set(counts), key=counts.count) if counts else 0
        return counts.count(common) if common else 0

    delim = max(";\t|,", key=score)
    book = Workbook()
    grid: list[Row] = []
    try:
        for rec in csv.reader(io.StringIO(text), delimiter=delim):
            if len(grid) >= MAX_ROWS:
                book.truncated = True
                break
            grid.append([_clean(v) for v in rec[:MAX_COLS]])
    except csv.Error as exc:
        raise InstanceProcessingException("CSV faylini o'qib bo'lmadi") from exc
    book.tables = find_tables(grid, "")
    return book


# ---------------------------------------------------------------------------
# To'r -> jadvallar
# ---------------------------------------------------------------------------
def _filled(row: Row) -> list[int]:
    return [i for i, v in enumerate(row) if v is not None]


def _is_number(v: Cell) -> bool:
    if isinstance(v, int | float):
        return True
    from src.sheets.profile import parse_number

    return isinstance(v, str) and parse_number(v) is not None


def _is_data(v: Cell) -> bool:
    return isinstance(v, date) or _is_number(v)


def _is_year(v: Cell) -> bool:
    if isinstance(v, str) and v.isdigit():
        v = int(v)
    return isinstance(v, int | float) and float(v).is_integer() and 1990 <= v <= 2100


def _header_like(row: Row, following: Row | None) -> bool:
    """Ustun nomlari qatori: matnlar. Yil (2025, 2026) va sana ustun nomi ham
    bo'ladi — ostidagi qatorda shu ustunlarda oddiy sonlar tursa."""
    idx = _filled(row)
    if not any(isinstance(row[i], str) and not _is_data(row[i]) for i in idx):
        return False
    for i in idx:
        v = row[i]
        if not _is_data(v):
            continue
        below = following[i] if following and i < len(following) else None
        if not (_is_year(v) or isinstance(v, date)):
            return False
        if not _is_number(below) or _is_year(below):
            return False
    return True


def _is_numbering(row: Row) -> bool:
    """Sarlavha ostidagi "1 2 3 4 ..." ustun raqamlari qatori."""
    vals = [row[i] for i in _filled(row)]
    try:
        nums = [int(str(v)) for v in vals]
    except ValueError:
        return False
    return len(nums) >= 3 and nums == list(range(1, len(nums) + 1))


def _name(v: Cell) -> str:
    if isinstance(v, date):
        return v.strftime("%Y-%m") if v.day == 1 else v.isoformat()[:10]
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "" if v is None else str(v).strip(" :")


def _column_names(tiers: list[Row], width: int) -> list[str]:
    """Ko'p qavatli sarlavha: "2026 yil" / "Kredit" -> "2026 yil — Kredit"."""
    parts: list[list[str]] = [[] for _ in range(width)]
    for depth, tier in enumerate(tiers):
        below = tiers[depth + 1:]
        last = ""
        for i in range(width):
            text = _name(tier[i])
            if text:
                last = text
            elif below and any(b[i] is not None for b in below):
                text = last  # gorizontal birlashtirilgan guruh nomi
            if text and text not in parts[i]:
                parts[i].append(text)
    out: list[str] = []
    for i, p in enumerate(parts):
        base = " — ".join(p) or f"Ustun {i + 1}"
        name, n = base, 2
        while name in out:
            name, n = f"{base} ({n})", n + 1
        out.append(name)
    return out


def _split_rows(grid: list[Row]) -> list[list[Row]]:
    blocks: list[list[Row]] = []
    cur: list[Row] = []
    for row in grid:
        if _filled(row):
            cur.append(row)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    return blocks


def _split_columns(block: list[Row]) -> list[list[Row]]:
    """Yonma-yon turgan jadvallar (orasida bo'sh ustun). Bitta ustunli bo'lak
    (izoh) alohida jadval emas — bo'lak ajratilmaydi."""
    width = max(len(r) for r in block)
    block = [r + [None] * (width - len(r)) for r in block]
    used = [any(r[i] is not None for r in block) for i in range(width)]
    spans: list[tuple[int, int]] = []
    start: int | None = None
    for i, u in enumerate([*used, False]):
        if u and start is None:
            start = i
        elif not u and start is not None:
            spans.append((start, i))
            start = None
    if len(spans) > 1 and all(b - a >= 2 for a, b in spans):
        parts = [[r[a:b] for r in block] for a, b in spans]
        return [[r for r in p if _filled(r)] for p in parts]
    keep = [i for i, u in enumerate(used) if u]
    return [[[r[i] for i in keep] for r in block]]


def _is_caption(block: list[Row]) -> bool:
    """Jadval emas — nom yoki izoh: hech bir qatorda 2 ta katak yo'q."""
    return all(len(_filled(r)) < 2 for r in block)


def _caption_text(rows: list[Row]) -> str:
    return " ".join(_name(r[i]) for r in rows for i in _filled(r))


def _build_table(block: list[Row], sheet: str, title: str) -> RawTable | None:
    width = len(block[0])
    start = 0
    captions: list[Row] = []
    # Jadval ustidagi nom/o'lchov birligi ("mln so'm") — bitta katakli qatorlar
    while width > 1 and start < len(block) - 1 and len(_filled(block[start])) < 2:
        captions.append(block[start])
        start += 1
    body = block[start:]
    tiers: list[Row] = []
    if len(body) > 1 and _header_like(body[0], body[1]):
        tiers.append(body[0])
        while len(tiers) < _MAX_HEADER_ROWS and len(body) > len(tiers) + 1:
            nxt, after = body[len(tiers)], body[len(tiers) + 1]
            gaps = [
                i for i in range(width)
                if nxt[i] is not None and all(t[i] is None for t in tiers)
            ]
            # Ikkinchi qavat: ustidagi bo'shliqni to'ldiradi va ostida sonlar bor
            if not (
                gaps
                and _header_like(nxt, after)
                and any(isinstance(nxt[i], str) and _is_number(after[i]) for i in range(width))
            ):
                break
            tiers.append(nxt)
    rows = body[len(tiers):]
    if tiers and len(rows) > 1 and _is_numbering(rows[0]):
        rows = rows[1:]
    if not rows:
        return None
    headers = _column_names(tiers, width) if tiers else [f"Ustun {i + 1}" for i in range(width)]
    full = " ".join(t for t in (title, _caption_text(captions)) if t)
    return RawTable(sheet=sheet, title=full[:300], headers=headers, rows=rows)


def find_tables(grid: list[Row], sheet: str) -> list[RawTable]:
    tables: list[RawTable] = []
    caption = ""
    prev: RawTable | None = None
    prev_span: tuple[int, ...] = ()
    for block in _split_rows(grid):
        if _is_caption(block):
            # Bitta ustunli haqiqiy ro'yxat ham bo'lishi mumkin, lekin undan
            # diagramma chiqmaydi — nom/izoh deb olinadi
            caption = f"{caption} {_caption_text(block)}".strip()[:300]
            continue
        width = max(len(r) for r in block)
        padded = [r + [None] * (width - len(r)) for r in block]
        # Orasida bo'sh qator qolgan davomi (yoki "Jami" qatori): sarlavhasiz,
        # o'sha ustunlarda va sonli. Sonsizi — imzo ("Rahbar  Karimov A.")
        cols = tuple(i for i in range(width) if any(r[i] is not None for r in padded))
        if (
            prev is not None
            and not caption
            and set(cols) <= set(prev_span)
            and any(_is_number(v) for v in padded[0])
            and not _header_like(padded[0], padded[1] if len(padded) > 1 else None)
        ):
            prev.rows += [
                [r[i] if i < width else None for i in prev_span] for r in padded
            ]
            continue
        parts = _split_columns(block)
        built = [
            t for p in parts if len(p) > 1 and (t := _build_table(p, sheet, caption)) is not None
        ]
        caption = ""
        tables += built
        single = len(parts) == 1 and len(built) == 1
        prev = built[0] if single else None
        prev_span = cols if single else ()
    # Imzo va izohlar ham "jadval"ga o'xshaydi: sonsiz, 1-3 qatorli
    real = [t for t in tables if len(t.rows) > 3 or any(_is_data(v) for r in t.rows for v in r)]
    return real or tables
