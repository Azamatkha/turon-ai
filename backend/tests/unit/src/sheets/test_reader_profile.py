"""Excel hisobot, 1-bosqich: jadvalni topish, ustun turlari, "Jami" qatorlari."""

from datetime import date, datetime
import io
from typing import Any

from openpyxl import Workbook as XlsxBook
import pytest

from src.core.errors.exceptions import InstanceProcessingException
from src.sheets.profile import Table, build_table, parse_date, parse_month, parse_number
from src.sheets.reader import load_workbook_tables, read_csv, read_xlsx


def _xlsx(rows: list[list[Any]], merges: tuple[str, ...] = (), pct: tuple[str, ...] = ()) -> bytes:
    wb = XlsxBook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    for m in merges:
        ws.merge_cells(m)
    for addr in pct:
        ws[addr].number_format = "0.0%"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _table(rows: list[list[Any]], **kw: Any) -> Table:
    book = read_xlsx(_xlsx(rows, **kw))
    assert len(book.tables) == 1
    table = build_table(book.tables[0])
    assert table is not None
    return table


def _col(t: Table, name: str) -> Any:
    return next(c for c in t.columns if c.name == name)


SIMPLE: list[list[Any]] = [
    ["№", "Filial", "Kredit", "Omonat"],
    [1, "Toshkent", 100, 50],
    [2, "Buxoro", 200, 70],
    [3, "Sirdaryo", 300, 90],
]


def test_simple_table() -> None:
    t = _table(SIMPLE)
    assert [c.kind for c in t.columns] == ["id", "text", "number", "number"]
    assert t.n_rows == 3 and not t.totals
    assert _col(t, "Kredit").additive and not _col(t, "№").additive


def test_title_above_table_and_signature_below() -> None:
    t = _table([
        ["2026 yil yakuni"], [None, None, None, "mln so'm"], [], *SIMPLE,
        [None, "Jami", 600, 210], [], [None, "Rahbar", "Karimov A."],
    ])
    assert "2026 yil yakuni" in t.title and "mln so'm" in t.title
    assert t.n_rows == 3 and t.totals == ["Jami"] and not t.mismatches


def test_signature_right_under_total() -> None:
    t = _table([*SIMPLE, [None, "Jami", 600, 210], [None, "Rahbar", "Karimov A."]])
    assert t.n_rows == 3 and _col(t, "Kredit").kind == "number"


@pytest.mark.parametrize(
    "label", ["Jami", "JAMI:", "Жами", "Итого", "Всего", "Umumiy jami", "Filial bo'yicha jami"]
)
def test_total_row_is_not_data(label: str) -> None:
    t = _table([*SIMPLE, [None, label, 600, 210]])
    assert t.n_rows == 3 and len(t.totals) == 1
    assert sum(_col(t, "Kredit").values) == 600


def test_total_after_blank_row() -> None:
    t = _table([*SIMPLE, [], [None, "Jami", 600, 210]])
    assert t.n_rows == 3 and t.totals == ["Jami"]


def test_unlabeled_total_is_found_by_sum() -> None:
    t = _table([*SIMPLE, [None, None, 600, 210]])
    assert t.n_rows == 3 and len(t.totals) == 1


def test_subtotals_are_removed() -> None:
    t = _table([
        ["Filial", "Kredit"], ["Toshkent 1", 100], ["Toshkent 2", 200], ["Toshkent jami", 300],
        ["Buxoro 1", 10], ["Buxoro 2", 20], ["Buxoro jami", 30], ["Jami", 330],
    ])
    assert t.n_rows == 4 and len(t.totals) == 3 and not t.mismatches
    assert sum(_col(t, "Kredit").values) == 330


def test_indicator_named_jami_stays() -> None:
    """"Jami aktivlar" — yig'indi emas, oddiy ko'rsatkich."""
    t = _table([["Ko'rsatkich", "Qiymat"], ["Jami aktivlar", 900], ["Kapital", 100], ["Foyda", 40]])
    assert t.n_rows == 3 and not t.totals


def test_indicator_total_confirmed_by_sum() -> None:
    t = _table([["Tur", "Summa"], ["Ipoteka", 900], ["Avto", 100], ["Jami kreditlar", 1000]])
    assert t.n_rows == 2


def test_wrong_total_in_file_is_reported() -> None:
    t = _table([*SIMPLE, [None, "Jami", 650, 210]])
    assert t.mismatches == [("Kredit", 650.0, 600.0)]


def test_small_share_mismatch_is_still_reported() -> None:
    """500 lik xato 0,5% dan kam bo'lsa ham yashirilmaydi; yaxlitlash — xato emas."""
    rows = [["Filial", "Kredit"], *[[f"F{i}", 25000 + i] for i in range(4)]]
    assert _table([*rows, ["Jami", 100506]]).mismatches
    assert not _table([*rows, ["Jami", 100007]]).mismatches


def test_two_level_header() -> None:
    t = _table(
        [
            ["Filial", "2025 yil", None, "2026 yil", None],
            [None, "Kredit", "Omonat", "Kredit", "Omonat"],
            ["Toshkent", 1.5, 2, 3, 4],
            ["Buxoro", 5, 6, 7, 8],
        ],
        merges=("A1:A2", "B1:C1", "D1:E1"),
    )
    assert [c.name for c in t.columns] == [
        "Filial", "2025 yil — Kredit", "2025 yil — Omonat", "2026 yil — Kredit", "2026 yil — Omonat",
    ]
    assert t.n_rows == 2


def test_year_and_month_columns_are_headers() -> None:
    t = _table([["Filial", 2024, 2025, 2026], ["Toshkent", 10, 20, 30], ["Buxoro", 15, 25, 35]])
    assert [c.name for c in t.columns] == ["Filial", "2024", "2025", "2026"]
    t = _table([["Filial", datetime(2026, 1, 1), datetime(2026, 2, 1)], ["A", 10, 20], ["B", 15, 25]])
    assert [c.name for c in t.columns] == ["Filial", "2026-01", "2026-02"]


def test_numbering_row_under_header() -> None:
    t = _table([["Filial", "Kredit", "Omonat"], [1, 2, 3], ["Toshkent", 10, 20], ["Buxoro", 30, 40]])
    assert t.n_rows == 2


def test_vertical_merge_fills_text_not_numbers() -> None:
    t = _table(
        [
            ["Viloyat", "Filial", "Reja", "Kredit"],
            ["Toshkent", "F1", 50, 10], [None, "F2", None, 20],
            ["Buxoro", "F3", 60, 30], [None, "F4", None, 40],
        ],
        merges=("A2:A3", "A4:A5", "C2:C3", "C4:C5"),
    )
    assert _col(t, "Viloyat").values == ["Toshkent", "Toshkent", "Buxoro", "Buxoro"]
    assert sum(v for v in _col(t, "Reja").values if v is not None) == 110


def test_section_rows_skipped() -> None:
    t = _table([
        ["Filial", "Kredit", "Omonat"], ["Toshkent viloyati"], ["F1", 1, 2], ["F2", 3, 4],
        ["Buxoro viloyati"], ["F3", 5, 6],
    ])
    assert t.n_rows == 3 and t.sections == 2


def test_ids_rates_and_percent_are_not_additive() -> None:
    t = _table(
        [["Mijoz", "INN", "Hisob", "Kurs", "Bajarilishi", "Stavka, %", "Summa"]]
        + [
            [f"M{i}", 301234500 + i * 7, 20208000100000000 + i * 13, 12000 + i, 0.5 + i / 100, 22 + i, 1000 * i + 5]
            for i in range(1, 7)
        ],
        pct=tuple(f"E{r}" for r in range(2, 8)),
    )
    kinds = {c.name: c.kind for c in t.columns}
    assert kinds["INN"] == "id" and kinds["Hisob"] == "id"
    assert kinds["Bajarilishi"] == "percent" and kinds["Stavka, %"] == "percent"
    assert _col(t, "Bajarilishi").values[0] == pytest.approx(51)
    assert not _col(t, "Kurs").additive and _col(t, "Summa").additive


def test_total_column_is_marked() -> None:
    t = _table([["Filial", "Kredit", "Omonat", "Jami"], ["A", 10, 5, 15], ["B", 20, 7, 27]])
    assert _col(t, "Jami").is_total and not _col(t, "Kredit").is_total


def test_dates_months_years() -> None:
    t = _table([
        ["Sana", "Oy", "Yil", "Summa"],
        [datetime(2026, 1, 5), "Yanvar", 2024, 1],
        ["06.02.2026", "Февраль", 2025, 2],
        [datetime(2026, 3, 7), "mart", 2026, 3],
    ])
    assert [c.kind for c in t.columns[:3]] == ["date", "month", "year"]
    assert _col(t, "Sana").values[1] == date(2026, 2, 6)
    assert _col(t, "Oy").values == [1, 2, 3]


def test_several_tables_on_one_sheet() -> None:
    book = read_xlsx(_xlsx([
        ["Filial", "Kredit", None, "Karta", "Soni"],
        ["A", 1, None, "Humo", 5],
        ["B", 2, None, "Visa", 6],
        [], ["Valyuta", "Kurs"], ["USD", 12000], ["EUR", 13000],
    ]))
    assert [t.headers for t in book.tables] == [
        ["Filial", "Kredit"], ["Karta", "Soni"], ["Valyuta", "Kurs"],
    ]


@pytest.mark.parametrize(
    "text,value",
    [
        ("1 234,50", 1234.5), ("1 234 567", 1234567), ("12,5%", 12.5), ("1 000 so'm", 1000),
        ("(300)", -300), ("-15.2", -15.2), ("1,2 mln", 1.2e6), ("1,234,567.8", 1234567.8),
        ("1.234.567", 1234567), ("3 млрд сўм", 3e9), ("$1 200", 1200), ("90 123", 90123),
    ],
)
def test_parse_number(text: str, value: float) -> None:
    assert parse_number(text) == pytest.approx(value)


@pytest.mark.parametrize(
    "text", ["00123", "12.05.2026", "A-15", "2 dona qog'oz", "12 34", "5 oy", "10:30", "Toshkent"]
)
def test_not_a_number(text: str) -> None:
    assert parse_number(text) is None


def test_comma_meaning_is_decided_by_column() -> None:
    rows = [["Nomi", "Qiymat"], ["a", "1,234"], ["b", "2,5"], ["c", "3,75"]]
    assert _col(_table(rows), "Qiymat").values == [1.234, 2.5, 3.75]
    rows = [["Nomi", "Qiymat"], ["a", "1,234"], ["b", "2,500"], ["c", "3,750"]]
    assert _col(_table(rows), "Qiymat").values == [1234, 2500, 3750]


def test_parse_dates() -> None:
    assert parse_date("05.11.2026") == date(2026, 11, 5)
    assert parse_date("2026 yil mart") == date(2026, 3, 1)
    assert parse_date("99.99.2026") is None
    assert parse_month("Сентябрь") == (None, 9)
    assert parse_month("maydon") is None and parse_month("Toshkent") is None


@pytest.mark.parametrize("enc", ["utf-8-sig", "cp1251"])
def test_csv(enc: str) -> None:
    data = "Филиал;Сумма\nТошкент;1 234,5\nБухоро;2 000\n".encode(enc)
    t = build_table(read_csv(data).tables[0])
    assert t is not None and t.columns[1].values == [1234.5, 2000]


@pytest.mark.parametrize(
    "data,ext",
    [
        (b"", "xlsx"), (b"PK\x03\x04xxxx", "xlsx"), (b"hello", "xlsx"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "xlsx"), (b"a", "exe"), (b"faqat matn", "csv"),
    ],
)
@pytest.mark.asyncio
async def test_bad_files(data: bytes, ext: str) -> None:
    with pytest.raises(InstanceProcessingException):
        await load_workbook_tables(data, ext, convert_timeout=5)


@pytest.mark.asyncio
async def test_uncomputed_formulas_are_detected() -> None:
    data = _xlsx([["Filial", "Kredit"], ["A", "=1+1"], ["B", "=2+2"]])
    book = await load_workbook_tables(data, "xlsx", convert_timeout=5)
    assert book.uncomputed


def test_big_table_is_fast_enough() -> None:
    import time

    rows = [["Filial", "Sana", "Summa"]] + [
        [f"F{i % 30}", datetime(2026, 1 + i % 12, 1), i * 1.5] for i in range(20_000)
    ]
    data = _xlsx(rows)
    started = time.monotonic()
    t = build_table(read_xlsx(data).tables[0])
    assert t is not None and t.n_rows == 20_000
    assert time.monotonic() - started < 20
