"""Excel hisobot javobining tuzilishi (SSE `report` hodisasi ichida)."""

from typing import Literal

from src.core.schemas import Base


class SheetKpiView(Base):
    label: str
    value: str  # tayyor matn: "1,2 mlrd so'm"
    note: str = ""


class SheetSeriesView(Base):
    name: str
    values: list[float | None]


class SheetChartView(Base):
    type: Literal["bar", "hbar", "line", "donut"]
    title: str
    subtitle: str
    labels: list[str]
    series: list[SheetSeriesView]
    unit: str
    # False — birlikning o'zida "mln" bor, son qisqartirilmaydi
    compact: bool
    rest: bool = False  # halqaning oxirgi bo'lagi — "Boshqalar"


class SheetNoteView(Base):
    level: Literal["info", "warn"]
    text: str


class SheetReportView(Base):
    title: str
    about: str
    kpis: list[SheetKpiView]
    charts: list[SheetChartView]
    insights: list[str]
    notes: list[SheetNoteView]
    tables: list[str]  # fayldagi jadvallar (tanlash uchun)
    table: int  # shu hisobot qaysi jadval bo'yicha
    by_model: bool  # False — model javob bermadi, standart reja
