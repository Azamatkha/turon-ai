"""Excel hisobot, 2-bosqich: reja tekshiruvi, hisob va xulosalar.

Model rejasiga ishonilmaydi: noto'g'ri reja rad etiladi yoki tuzatiladi,
to'qilgan son sahifaga tushmaydi."""

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from src.sheets.compute import (
    COLUMNS_X,
    ChartSpec,
    Fact,
    KpiSpec,
    build_chart,
    build_charts,
    build_facts,
    build_kpis,
    default_specs,
    unit_of,
)
from src.sheets.planner import (
    apply_meaning,
    insight_ok,
    make_report,
    numbers_in,
    parse_plan,
    profile_text,
    write_insights,
)
from src.sheets.profile import Table, build_table
from src.sheets.reader import Pct, RawTable
from src.sheets.strings import fmt_number, t


def _table(headers: list[str], rows: list[list[Any]], title: str = "") -> Table:
    table = build_table(RawTable(sheet="S", title=title, headers=headers, rows=rows))
    assert table is not None
    return table


def _branches(n: int = 4) -> Table:
    return _table(
        ["№", "Filial", "Hudud", "INN", "Kredit", "Omonat", "Bajarilish"],
        [
            [i, f"F{i}", "A" if i % 2 else "B", 301000000 + i * 7, 100 * i, 50 + i, Pct(50.0 + i)]
            for i in range(1, n + 1)
        ],
        title="Filiallar, mln so'm",
    )


def _spec(type_: str, x: str, y: list[str], agg: str = "sum", top_n: int = 10) -> ChartSpec:
    return ChartSpec(type_, x, y, agg, top_n)


# --- diagrammalar ----------------------------------------------------------
def test_bar_is_sorted_and_summed() -> None:
    c = build_chart(_branches(), _spec("bar", "c3", ["c5"]), "uz")
    assert c is not None
    assert c.labels == ["B", "A"] and c.series[0].values == [600, 400]
    assert c.unit == "mln so'm" and c.compact is False
    assert "jami" in c.subtitle and "Hudud" in c.subtitle


def test_percent_is_averaged_never_summed() -> None:
    c = build_chart(_branches(), _spec("bar", "c3", ["c7"], "sum"), "uz")
    assert c is not None and c.series[0].values == [53, 52] and c.unit == "%"
    assert "o‘rtacha" in c.subtitle


@pytest.mark.parametrize(
    "spec",
    [
        _spec("bar", "c99", ["c5"]),  # yo'q ustun
        _spec("bar", "c2", ["c99"]),
        _spec("bar", "c2", ["c4"]),  # INN
        _spec("bar", "c4", ["c5"]),  # INN bo'yicha
        _spec("bar", "c5", ["c6"]),  # son bo'yicha guruhlash
        _spec("pie3d", "c2", ["c5"]),
        _spec("bar", "c2", []),
    ],
)
def test_bad_specs_are_rejected(spec: ChartSpec) -> None:
    assert build_chart(_branches(), spec, "uz") is None


def test_line_without_time_becomes_bar() -> None:
    c = build_chart(_branches(), _spec("line", "c2", ["c5"]), "uz")
    assert c is not None and c.type == "bar"


def test_donut_groups_the_rest() -> None:
    c = build_chart(_branches(10), _spec("donut", "c2", ["c5"]), "uz")
    assert c is not None and c.type == "donut"
    assert len(c.labels) == 6 and c.labels[-1] == "Boshqalar"
    assert sum(v or 0 for v in c.series[0].values) == 5500


def test_donut_not_for_rates_or_negative() -> None:
    c = build_chart(_branches(), _spec("donut", "c2", ["c7"]), "uz")
    assert c is not None and c.type == "bar"
    neg = _table(["Filial", "Foyda"], [["A", 10], ["B", -5], ["C", 7]])
    c = build_chart(neg, _spec("donut", "c1", ["c2"]), "uz")
    assert c is not None and c.type == "bar"


def test_top_n_is_mentioned() -> None:
    c = build_chart(_branches(40), _spec("bar", "c2", ["c5"], top_n=5), "uz")
    assert c is not None and len(c.labels) == 5 and "5 tasi (40 tadan)" in c.subtitle
    assert c.labels[0] == "F40"


def test_time_is_chronological() -> None:
    tb = _table(
        ["Sana", "Summa"],
        [[date(2026, 3, 1), 3], [date(2026, 1, 1), 1], [date(2026, 2, 1), 2], [date(2026, 1, 1), 10]],
    )
    c = build_chart(tb, _spec("line", "c1", ["c2"]), "uz")
    assert c is not None and c.labels == ["01.2026", "02.2026", "03.2026"]
    assert c.series[0].values == [11, 2, 3]


def test_month_names_by_language() -> None:
    tb = _table(["Oy", "Summa"], [["Fevral", 2], ["Yanvar", 1], ["Mart", 3]])
    for lang, first in (("uz", "Yanvar"), ("ru", "Январь"), ("uz_cyrl", "Январь")):
        c = build_chart(tb, _spec("line", "c1", ["c2"]), lang)
        assert c is not None and c.labels[0] == first


def test_months_as_columns() -> None:
    tb = _table(["Filial", "Yanvar", "Fevral", "Mart"], [["A", 1, 2, 3], ["B", 10, 20, 30]])
    c = build_chart(tb, _spec("line", COLUMNS_X, ["c2", "c3", "c4"]), "uz")
    assert c is not None and c.labels == ["Yanvar", "Fevral", "Mart"]
    assert c.series[0].values == [11, 22, 33]


def test_incomparable_series_are_dropped() -> None:
    tb = _table(
        ["Filial", "Kredit", "Soni", "Ulushi", "Jami"],
        [["A", 1_000_000, 3, 20, 1_000_003], ["B", 2_000_000, 5, 30, 2_000_005]],
    )
    c = build_chart(tb, _spec("bar", "c1", ["c2", "c3", "c4", "c5"]), "uz")
    assert c is not None and [s.name for s in c.series] == ["Kredit"]


def test_count_chart() -> None:
    c = build_chart(_branches(5), _spec("donut", "c3", [], "count"), "uz")
    assert c is not None and c.series[0].values == [3, 2] and c.type == "donut"


def test_duplicate_charts_are_dropped() -> None:
    specs = [_spec("bar", "c3", ["c5"]), _spec("donut", "c3", ["c5"]), _spec("bar", "c2", ["c5"])]
    assert len(build_charts(_branches(), specs, "uz")) == 2


def test_default_specs_always_give_charts() -> None:
    for tb in (
        _branches(),
        _table(["Sana", "Summa"], [[date(2026, m, 1), m] for m in range(1, 7)]),
        _table(["Holat", "Kim"], [["Yangi", "a"], ["Yangi", "b"], ["Tayyor", "c"]]),
        _table(["Filial", "Yanvar", "Fevral", "Mart"], [["A", 1, 2, 3], ["B", 4, 5, 6]]),
    ):
        assert build_charts(tb, default_specs(tb), "uz")


def test_unit_not_for_counts() -> None:
    tb = _table(["Filial", "Kredit", "Mijozlar soni"], [["A", 1, 2], ["B", 3, 4]], "Hisobot, mln so'm")
    assert unit_of(tb.columns[1], tb) == "mln so'm" and unit_of(tb.columns[2], tb) == ""


def test_kpis() -> None:
    kpis = build_kpis(
        _branches(),
        [KpiSpec("c5", "sum"), KpiSpec("c7", "sum"), KpiSpec("c5", "max"), KpiSpec("c4", "sum"), KpiSpec("", "count")],
        "uz",
    )
    assert [(k.label, k.value) for k in kpis] == [
        ("Kredit — jami", "1 000 mln so'm"), ("Bajarilish — oddiy o‘rtacha", "52,5%"),
        ("Kredit — eng katta", "400 mln so'm"), ("Qatorlar soni", "4"),
    ]
    assert kpis[2].note == "F4"


@pytest.mark.parametrize(
    "value,kw,text",
    [
        (1234567.8, {}, "1,23 mln"), (2.5e9, {}, "2,5 mlrd"), (1234.4, {}, "1 234"), (12.34, {}, "12,3"),
        (1.5, {"unit": "%"}, "1,5%"), (1_500_000, {"compact": False}, "1 500 000"), (100, {}, "100"), (-0.001, {}, "0"),
    ],
)
def test_fmt_number(value: float, kw: dict[str, Any], text: str) -> None:
    assert fmt_number(value, "uz", **kw) == text


def test_strings_have_all_languages() -> None:
    assert t("uz_cyrl", "by", x="Filial") == "Filial бўйича"
    assert t("ru", "by", x="Filial") == "по «Filial»"


# --- faktlar va xulosalar ----------------------------------------------------
def test_facts_are_correct() -> None:
    tb = _branches(10)
    facts = build_facts(tb, build_charts(tb, [_spec("bar", "c2", ["c5"])], "uz"), "uz")
    texts = " ".join(f.text for f in facts)
    assert "F10, 1 000 mln so'm (jamining 18,2%)" in texts
    assert "F10, F9, F8" in texts and "49,1%" in texts
    assert "eng kichik qiymat — F1, 100" in texts


def test_smallest_is_not_claimed_from_top_list() -> None:
    tb = _branches(40)
    facts = build_facts(tb, build_charts(tb, [_spec("bar", "c2", ["c5"])], "uz"), "uz")
    assert not any(f.direction == "min" for f in facts)


def test_plan_fact() -> None:
    tb = _table(["Filial", "Reja", "Fakt"], [["A", 100, 90], ["B", 100, 60]])
    facts = build_facts(tb, [], "uz")
    assert len(facts) == 1 and "75%" in facts[0].text


def test_ratio_is_weighted_not_averaged() -> None:
    """Bajarilishi = fakt / reja: 10% + 100% + 100% ning o'rtachasi 70% emas —
    umumiy bajarilish yig'indilar nisbati."""
    tb = _table(
        ["Filial", "Hudud", "Reja", "Fakt", "Bajarilishi, %"],
        [["A", "X", 1000, 100, 10], ["B", "X", 10, 10, 100], ["C", "Y", 10, 10, 100]],
    )
    assert tb.columns[4].ratio == ("c4", "c3")
    kpi = build_kpis(tb, [KpiSpec("c5", "avg")], "uz")[0]
    assert kpi.label == "Bajarilishi, % — umumiy" and kpi.value == "11,8%"
    c = build_chart(tb, _spec("bar", "c2", ["c5"], "avg"), "uz")
    assert c is not None and c.labels == ["Y", "X"]
    assert c.series[0].values[1] == pytest.approx(110 / 1010 * 100, abs=1e-4)


def test_trend_direction() -> None:
    tb = _table(["Oy", "Summa"], [["Yanvar", 100], ["Fevral", 150], ["Mart", 80]])
    facts = build_facts(tb, build_charts(tb, [_spec("line", "c1", ["c2"])], "uz"), "uz")
    assert facts[0].direction == "down" and "20%" in facts[0].text


FACT = Fact("Kredit: eng katta qiymat — Buxoro, 1 200 mln so'm (jamining 35,5%).", ["Buxoro"], "max")


@pytest.mark.parametrize(
    "text,ok",
    [
        ("Kredit bo'yicha Buxoro yetakchi: 1 200 mln so'm, bu 35,5%.", True),
        ("Buxoro kredit bo'yicha birinchi o'rinda.", True),
        ("Buxoro yetakchi: 1 300 mln so'm.", False),  # to'qilgan son
        ("Buxoro yetakchi: 36%.", False),
        ("Toshkent yetakchi: 1 200 mln so'm.", False),  # boshqa nom
        ("Buxoroda eng kichik qiymat: 1 200 mln so'm.", False),  # teskari
        ("", False),
    ],
)
def test_insight_check(text: str, ok: bool) -> None:
    assert insight_ok(text, FACT) is ok


def test_numbers_in() -> None:
    assert numbers_in("1 200 mln, 35,5% va 2026") == {"1200", "35.5", "2026"}


class FakeAI:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def context_window(self) -> int | None:
        return None

    async def generate_json(self, prompt: str, *a: Any, **kw: Any) -> Any:
        self.prompts.append(prompt)
        ans = self.answers.pop(0)
        if isinstance(ans, Exception):
            raise ans
        return SimpleNamespace(data=ans)


def _ai(*answers: Any) -> Any:
    return FakeAI(*answers)


PLAN = {
    "table": 1,
    "title": "Filiallar kredit portfeli",
    "about": "Filiallar bo'yicha kreditlar. Jami 99999 mln so'm berilgan.",
    "kpis": [{"y": "c5", "agg": "sum"}, {"y": "", "agg": "count"}],
    "charts": [
        {"type": "bar", "x": "c2", "y": ["c5"], "agg": "sum", "title": "Kreditlar"},
        {"type": "donut", "x": "c3", "y": ["c6"], "agg": "sum", "title": "Omonatlar ulushi 77%"},
    ],
}


@pytest.mark.asyncio
async def test_report_from_model_plan() -> None:
    r = await make_report(_ai(PLAN), [_branches()], filename="f.xlsx", lang="uz")
    assert r is not None and r.by_model and len(r.charts) == 2
    assert r.about == "Filiallar bo'yicha kreditlar."  # to'qilgan sonli gap tushdi
    assert r.charts[0].title == "Kreditlar" and "77" not in r.charts[1].title


# --- bazadan olingan ro'yxat (BNK_CODE, RN) -----------------------------------
def _cards() -> Table:
    """Haqiqiy fayl namunasi: virtual kartalar ro'yxati, summasi yo'q."""
    return _table(
        ["RN", "BNK_CODE", "CLIENT_NAME", "EMBOSSEDNAME", "FROMDATE", "CARDTYPE"],
        [
            [1, 10725, f"MIJOZ {i}", f"CLIENT {i}", date(2026, 10, 2 if i < 16 else 5), "VISA" if i % 3 else "HUMO"]
            for i in range(18)
        ],
    )


def test_codes_and_row_numbers_are_not_amounts() -> None:
    kinds = {c.name: c.kind for c in _cards().columns}
    assert kinds["BNK_CODE"] == "id" and kinds["RN"] == "id"


@pytest.mark.parametrize("name", ["XYZ", "Belgi", "branchCode", "ACCOUNT_NO", "ROW_NUM"])
def test_constant_or_coded_numbers_are_not_amounts(name: str) -> None:
    tb = _table([name, "Summa"], [[10725, 5], [10725, 6], [10725, 7]])
    assert tb.columns[0].kind == "id" and tb.columns[1].additive


@pytest.mark.parametrize("name", ["CREDIT_AMOUNT", "Summa", "number of clients", "TOTAL_BALANCE", "Kredit soni"])
def test_measures_stay_measures(name: str) -> None:
    tb = _table(["Filial", name], [["A", 100], ["B", 100], ["C", 100]])
    assert tb.columns[1].kind == "number" and tb.columns[1].additive


def test_branch_code_is_a_category() -> None:
    tb = _table(["BRANCH_CODE", "AMOUNT"], [[1000 + i % 3, i * 10] for i in range(12)])
    assert tb.columns[0].kind == "text"
    c = build_chart(tb, _spec("bar", "c1", ["c2"]), "uz")
    assert c is not None and set(c.labels) == {"1000", "1001", "1002"}


@pytest.mark.parametrize("lang", ["uz", "ru"])
@pytest.mark.asyncio
async def test_list_report_without_model_has_no_code_charts(lang: str) -> None:
    r = await make_report(_ai(RuntimeError("off")), [_cards()], filename="f.xlsx", lang=lang)
    assert r is not None
    shown = " ".join([*(c.title for c in r.charts), *(k.label for k in r.kpis), *(f.text for f in r.facts)])
    assert "BNK_CODE" not in shown and "RN" not in shown
    # Har mijozda bittadan — bunday diagramma chizilmaydi; ikki kun — tendensiya emas
    assert not any("MIJOZ 1" in c.labels for c in r.charts)
    assert all(c.type != "line" for c in r.charts) and all(f.direction not in {"up", "down"} for f in r.facts)
    assert any("02.10.2026 – 05.10.2026" in k.value for k in r.kpis)


CARDS_PLAN = {
    "table": 1,
    "title": "Virtual kartalar",
    "about": "Har bir qator bitta karta.",
    "columns": [
        {"id": "c1", "role": "id", "label": "Tartib raqami"},
        {"id": "c2", "role": "code", "label": "Bank kodi"},
        {"id": "c3", "role": "person", "label": "Mijoz"},
        {"id": "c5", "role": "date", "label": "Boshlanish sanasi"},
        {"id": "c6", "role": "category", "label": "Karta turi"},
    ],
    "kpis": [{"y": "c2", "agg": "sum"}, {"y": "", "agg": "count"}],
    "charts": [
        {"type": "line", "x": "c5", "y": [], "agg": "count", "title": "Kunlar bo'yicha"},
        {"type": "bar", "x": "c3", "y": ["c2"], "agg": "sum", "title": "Kodlar"},
        {"type": "donut", "x": "c6", "y": [], "agg": "count", "title": ""},
    ],
}


@pytest.mark.asyncio
async def test_labels_are_understandable() -> None:
    r = await make_report(_ai(CARDS_PLAN), [_cards()], filename="f.xlsx", lang="uz")
    assert r is not None and [c.type for c in r.charts] == ["bar", "donut"]
    assert r.charts[0].subtitle == "soni · Boshlanish sanasi bo‘yicha"
    assert r.charts[1].subtitle == "soni · Karta turi bo‘yicha"
    assert [k.label for k in r.kpis] == ["Qatorlar soni", "Davr"]
    assert r.table.columns[4].source == "FROMDATE"


def test_model_cannot_turn_ids_into_amounts_but_can_restrict() -> None:
    tb = _table(
        ["Mijoz", "INN", "OPER", "Summa"],
        [[f"M{i}", 301000000 + i * 7, 500 + i % 2, i * 10] for i in range(8)],
    )
    plan = parse_plan({"charts": [], "columns": [
        {"id": "c2", "role": "amount", "label": "INN"},
        {"id": "c3", "role": "code", "label": "Amaliyot kodi 77"},
        {"id": "c4", "role": "code", "label": "Mijoz"},
    ]})
    assert plan is not None
    apply_meaning(tb, plan, "uz")
    assert [c.kind for c in tb.columns] == ["text", "id", "text", "number"]
    # To'qilgan sonli yoki takror nom qabul qilinmaydi
    assert [c.name for c in tb.columns] == ["Mijoz", "INN", "OPER", "Summa"]


@pytest.mark.parametrize(
    "answer", [RuntimeError("timeout"), {"raw": "xato"}, {"charts": []}, {"charts": [{"type": "bar", "x": "zz", "y": ["q"]}]}]
)
@pytest.mark.asyncio
async def test_default_plan_when_model_fails(answer: Any) -> None:
    r = await make_report(_ai(answer), [_branches()], filename="Filiallar.xlsx", lang="ru")
    assert r is not None and not r.by_model
    assert len(r.charts) >= 2 and len(r.kpis) >= 2 and r.title


@pytest.mark.asyncio
async def test_no_charts_possible() -> None:
    tb = _table(["Izoh"], [["bir xil"], ["bir xil"]])
    assert await make_report(_ai(RuntimeError("x")), [tb], filename="f.xlsx", lang="uz") is None


@pytest.mark.asyncio
async def test_cyrillic_titles() -> None:
    r = await make_report(_ai(PLAN), [_branches()], filename="f.xlsx", lang="uz_cyrl")
    assert r is not None and r.title == "Филиаллар кредит портфели"


@pytest.mark.asyncio
async def test_insights_mix_model_and_code() -> None:
    other = Fact("Omonat: eng kichik qiymat — Navoiy, 10.", ["Navoiy"], "min")
    ai = _ai({"insights": [
        {"fact": 1, "text": "Buxoro yetakchi: 1 200 mln so'm."},
        {"fact": 2, "text": "Navoiyda 55 ta."},
        {"fact": 9, "text": "yo'q fakt"},
    ]})
    out = await write_insights(ai, [FACT, other], "uz")
    assert out == ["Buxoro yetakchi: 1 200 mln so'm.", other.text]


@pytest.mark.asyncio
async def test_insights_fall_back_to_code() -> None:
    assert await write_insights(_ai(RuntimeError("x")), [FACT], "uz") == [FACT.text]
    assert await write_insights(_ai(), [FACT], "uz_cyrl") == [FACT.text]


def test_profile_hides_ids_and_fits_budget() -> None:
    tb = _branches(200)
    text = profile_text([tb], "f.xlsx", 3000)
    assert "301000007" not in text and "***" in text and len(text) < 3600
    assert "c5 | Kredit | number | additive" in text


def test_parse_plan_tolerates_garbage() -> None:
    assert parse_plan(None) is None and parse_plan({"charts": "x"}) is None
    p = parse_plan({"charts": ["x", {"type": "bar", "x": 1, "y": "c2", "top_n": "ko'p"}], "kpis": ["z"], "table": "1"})
    assert p is not None and len(p.charts) == 1 and p.charts[0].y == ["c2"]
