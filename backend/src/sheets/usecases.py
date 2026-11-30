"""Excel hisobot: fayl -> jadval -> reja -> hisob -> xulosa (hodisalar oqimi).

Fayl ham, natija ham saqlanmaydi. Boshqa jadvalni tanlash uchun klient o'sha
faylni `table` bilan qayta yuboradi.
"""

from collections.abc import AsyncIterator
from typing import Any

from anyio import to_thread

from loggers import get_logger
from src.core.ai.interfaces import BaseAIClient
from src.core.errors.exceptions import InstanceProcessingException
from src.sheets.planner import Report, make_report, rank_tables, write_insights
from src.sheets.profile import Table, build_table
from src.sheets.reader import Workbook, load_workbook_tables
from src.sheets.strings import fmt_number, t
from src.tools.pdf_convert import file_ext

logger = get_logger(__name__)

_MAX_LISTED = 5


def _tables(book: Workbook) -> list[Table]:
    return rank_tables([tb for raw in book.tables if (tb := build_table(raw)) is not None])


def table_label(table: Table) -> str:
    name = table.title or ", ".join(c.name for c in table.columns[:3])
    return f"{table.sheet}: {name}"[:120] if table.sheet else name[:120]


def report_notes(table: Table, book: Workbook, lang: str) -> list[dict[str, str]]:
    """Hisob asosi: nima olindi, nima chiqarildi, nimaga e'tibor berish kerak."""
    notes = [("info", t(lang, "note_rows", n=fmt_number(table.n_rows, lang, compact=False)))]
    if table.totals:
        names = list(dict.fromkeys(table.totals))[:_MAX_LISTED]
        notes.append(("info", t(lang, "note_totals", n=len(table.totals), names=", ".join(names))))
    renamed = [c for c in table.columns if c.source]
    if renamed:
        names = ", ".join(f"{c.name} ({c.source})" for c in renamed[:12])
        notes.append(("info", t(lang, "note_labels", names=names)))
    if table.sections:
        notes.append(("info", t(lang, "note_sections", n=table.sections)))
    if not book.truncated:
        for name, in_file, computed in table.mismatches[:_MAX_LISTED]:
            notes.append(
                (
                    "warn",
                    t(
                        lang, "note_mismatch", y=name,
                        a=fmt_number(in_file, lang, compact=False),
                        b=fmt_number(computed, lang, compact=False),
                    ),
                )
            )
    if book.truncated:
        notes.append(("warn", t(lang, "note_truncated")))
    if book.uncomputed:
        notes.append(("warn", t(lang, "note_uncomputed")))
    bad = [c for c in table.columns if c.bad]
    for c in bad[:_MAX_LISTED]:
        notes.append(("warn", t(lang, "note_bad", y=c.name, n=c.bad)))
    return [{"level": level, "text": text} for level, text in notes]


def report_view(
    report: Report, tables: list[Table], book: Workbook, insights: list[str], lang: str
) -> dict[str, Any]:
    """Klientga ketadigan hisobot (src/sheets/schemas.py bilan bir xil)."""
    return {
        "title": report.title,
        "about": report.about,
        "kpis": [{"label": k.label, "value": k.value, "note": k.note} for k in report.kpis],
        "charts": [
            {
                "type": c.type,
                "title": c.title,
                "subtitle": c.subtitle,
                "labels": c.labels,
                "series": [{"name": s.name, "values": s.values} for s in c.series],
                "unit": c.unit,
                "compact": c.compact,
                "rest": c.rest,
            }
            for c in report.charts
        ],
        "insights": insights,
        "notes": report_notes(report.table, book, lang),
        "tables": [table_label(tb) for tb in tables],
        "table": report.table_index,
        "by_model": report.by_model,
    }


class SheetReportUseCase:
    def __init__(self, ai_client: BaseAIClient, convert_timeout: int) -> None:
        self.ai_client = ai_client
        self.convert_timeout = convert_timeout
        # Jurnal uchun (router o'qiydi). Jadval mazmuni jurnalga yozilmaydi.
        self.summary = ""

    async def stream(
        self, *, data: bytes, filename: str, lang: str, table: int | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "status", "step": "sheet_read"}
        book = await load_workbook_tables(
            data, file_ext(filename), convert_timeout=self.convert_timeout
        )
        # Katta faylda ustun turlarini aniqlash CPU'ni band qiladi
        tables = await to_thread.run_sync(_tables, book)
        if not tables:
            raise InstanceProcessingException(t(lang, "err_no_data"))
        if table is not None and not 0 <= table < len(tables):
            table = None

        yield {"type": "status", "step": "sheet_plan"}
        report = await make_report(
            self.ai_client, tables, filename=filename, lang=lang, table_index=table
        )
        if report is None:
            raise InstanceProcessingException(t(lang, "err_no_charts"))
        self.summary = (
            f"{report.table.n_rows} qator, {len(report.table.columns)} ustun, "
            f"{len(report.charts)} diagramma, reja: {'model' if report.by_model else 'standart'}"
        )

        yield {"type": "status", "step": "sheet_write"}
        insights = await write_insights(self.ai_client, report.facts, lang)
        yield {"type": "report", "report": report_view(report, tables, book, insights, lang)}
